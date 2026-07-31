"""Cross-tenant isolation through the HTTP API — the release gate for this work.

Every test here asks the same question from a different angle: can one hotel see
or touch another hotel's data? The answers must all be no, through list
endpoints, through direct ids, and through the property header.

These exercise the API as the app role, with the real dependency chain, so they
cover the scoping the handlers do. `test_rls.py` covers the database backstop for
when a handler forgets.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from backend.app.services import session_tokens


@pytest.fixture(autouse=True)
def session_settings(monkeypatch):
    from backend.app.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setenv("SESSION_JWT_SECRET", "t" * 40)
    monkeypatch.setenv("OPERATOR_API_KEY", "o" * 40)
    yield
    get_settings.cache_clear()


@pytest.fixture
async def api(app_sessions):
    """The real app on its own engines, which conftest pointed at the test database.

    Deliberately not substituting session factories: the app's engines carry the
    transaction hook that stamps the tenant, and an engine without it would leave
    row-level security denying everything.
    """
    from backend.app.main import create_app

    app = create_app()
    # No lifespan: it asserts the app role and production secrets, both of which
    # the fixtures above have already arranged for the test database.
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


def headers_for(tenant_id: uuid.UUID, property_id: uuid.UUID | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {session_tokens.issue(tenant_id, 'user-1')}"}
    if property_id is not None:
        headers["X-Property-Id"] = str(property_id)
    return headers


@pytest.fixture
async def two_hotels(make_tenant, owner_engine):
    """Two unrelated tenants, each with one property and one FAQ."""

    async def seed(name: str):
        tenant_id, property_id = await make_tenant(name=name)
        async with owner_engine.begin() as conn:
            faq_id = (
                await conn.execute(
                    text(
                        "INSERT INTO faqs (tenant_id, property_id, question, answer) "
                        "VALUES (:t, :p, :q, :a) RETURNING id"
                    ),
                    {
                        "t": tenant_id,
                        "p": property_id,
                        "q": f"What time is check-in at {name}?",
                        "a": f"{name} checks in at 3pm.",
                    },
                )
            ).scalar_one()
            await conn.execute(
                text(
                    "INSERT INTO calls "
                    "(tenant_id, property_id, call_sid, provider, direction, phone_number) "
                    "VALUES (:t, :p, :sid, 'twilio', 'inbound', '+15550001111') RETURNING id"
                ),
                {"t": tenant_id, "p": property_id, "sid": f"CA-{name}"},
            )
            await conn.execute(
                text(
                    "INSERT INTO bookings "
                    "(tenant_id, property_id, caller_name, requested_dt, reason) "
                    "VALUES (:t, :p, :n, :dt, 'a room')"
                ),
                {
                    "t": tenant_id,
                    "p": property_id,
                    "n": f"Guest of {name}",
                    "dt": datetime.now(UTC),
                },
            )
            call_id = (
                await conn.execute(
                    text("SELECT id FROM calls WHERE tenant_id = :t"), {"t": tenant_id}
                )
            ).scalar_one()
        return {
            "tenant_id": tenant_id,
            "property_id": property_id,
            "faq_id": faq_id,
            "call_id": call_id,
            "name": name,
        }

    return await seed("Alpha Hotel"), await seed("Beta Hotel")


# ----- authentication is required at all -----


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/faqs"),
        ("get", "/faqs/1"),
        ("post", "/faqs"),
        ("get", "/calls"),
        ("get", "/bookings"),
        ("get", "/stats"),
        ("get", "/personalities"),
        ("get", "/chat/sessions"),
        ("post", "/chat/sessions"),
        ("get", "/auth/me"),
    ],
)
async def test_endpoints_require_a_session(api, method, path):
    """FAQ reads and the whole chat API used to be reachable with no credential."""
    response = await getattr(api, method)(path)
    assert response.status_code == 401, f"{method.upper()} {path} is reachable unauthenticated"


async def test_forged_session_is_rejected(api, two_hotels):
    alpha, _ = two_hotels
    response = await api.get(
        "/faqs",
        headers={
            "Authorization": "Bearer not-a-real-token",
            "X-Property-Id": str(alpha["property_id"]),
        },
    )
    assert response.status_code == 401


async def test_disconnected_tenant_is_locked_out(api, two_hotels, owner_engine):
    """Uninstalling the Apaleo app must end access, not just stop API calls."""
    alpha, _ = two_hotels
    async with owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE tenants SET status = 'disconnected' WHERE id = :t"),
            {"t": alpha["tenant_id"]},
        )

    response = await api.get("/faqs", headers=headers_for(alpha["tenant_id"], alpha["property_id"]))
    assert response.status_code == 401


async def test_session_older_than_the_revocation_watermark_is_rejected(
    api, two_hotels, owner_engine
):
    """The watermark is how a stateless 24h token gets revoked early."""
    alpha, _ = two_hotels
    headers = headers_for(alpha["tenant_id"], alpha["property_id"])

    async with owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE tenants SET session_min_iat = :now WHERE id = :t"),
            {"now": datetime.now(UTC) + timedelta(minutes=1), "t": alpha["tenant_id"]},
        )

    response = await api.get("/faqs", headers=headers)
    assert response.status_code == 401


# ----- cross-tenant reads -----


async def test_faq_lists_are_disjoint(api, two_hotels):
    alpha, beta = two_hotels

    alpha_faqs = await api.get(
        "/faqs", headers=headers_for(alpha["tenant_id"], alpha["property_id"])
    )
    beta_faqs = await api.get("/faqs", headers=headers_for(beta["tenant_id"], beta["property_id"]))

    assert alpha_faqs.status_code == 200
    assert beta_faqs.status_code == 200

    alpha_questions = [item["question"] for item in alpha_faqs.json()["items"]]
    beta_questions = [item["question"] for item in beta_faqs.json()["items"]]

    assert any("Alpha" in q for q in alpha_questions)
    assert not any("Beta" in q for q in alpha_questions)
    assert any("Beta" in q for q in beta_questions)
    assert not any("Alpha" in q for q in beta_questions)


async def test_another_tenants_faq_is_not_readable_by_id(api, two_hotels):
    """Knowing an id must not be enough — ids are small integers."""
    alpha, beta = two_hotels
    response = await api.get(
        f"/faqs/{beta['faq_id']}", headers=headers_for(alpha["tenant_id"], alpha["property_id"])
    )
    assert response.status_code == 404


async def test_another_tenants_call_and_transcript_are_not_readable(api, two_hotels):
    """Transcripts are guest PII; a call id must not expose one."""
    alpha, beta = two_hotels
    headers = headers_for(alpha["tenant_id"], alpha["property_id"])

    assert (await api.get(f"/calls/{beta['call_id']}", headers=headers)).status_code == 404
    assert (
        await api.get(f"/calls/{beta['call_id']}/transcript", headers=headers)
    ).status_code == 404


async def test_call_and_booking_lists_are_disjoint(api, two_hotels):
    alpha, beta = two_hotels

    alpha_calls = await api.get(
        "/calls", headers=headers_for(alpha["tenant_id"], alpha["property_id"])
    )
    alpha_bookings = await api.get(
        "/bookings", headers=headers_for(alpha["tenant_id"], alpha["property_id"])
    )

    assert alpha_calls.json()["total"] == 1
    assert alpha_bookings.json()["total"] == 1
    assert all("Alpha" in b["caller_name"] for b in alpha_bookings.json()["items"])


async def test_stats_count_only_the_selected_hotel(api, two_hotels):
    """These counts were global before tenancy — a leak the dashboard would own."""
    alpha, _ = two_hotels
    response = await api.get(
        "/stats", headers=headers_for(alpha["tenant_id"], alpha["property_id"])
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total_faqs"] == 1
    assert body["total_calls"] == 1
    assert body["total_bookings"] == 1


# ----- the property header grants nothing -----


async def test_cannot_select_another_tenants_property(api, two_hotels):
    """The header comes from a browser-editable cookie, so it must be checked."""
    alpha, beta = two_hotels
    response = await api.get("/faqs", headers=headers_for(alpha["tenant_id"], beta["property_id"]))
    assert response.status_code == 404


async def test_property_header_is_required(api, two_hotels):
    alpha, _ = two_hotels
    response = await api.get("/faqs", headers=headers_for(alpha["tenant_id"]))
    assert response.status_code == 400


async def test_malformed_property_header_is_rejected(api, two_hotels):
    alpha, _ = two_hotels
    response = await api.get(
        "/faqs",
        headers={**headers_for(alpha["tenant_id"]), "X-Property-Id": "not-a-uuid"},
    )
    assert response.status_code == 400


# ----- writes are stamped, and cross-tenant writes are refused -----


async def test_created_faq_belongs_to_the_callers_hotel(api, two_hotels, owner_engine, monkeypatch):
    alpha, _ = two_hotels

    async def fake_embed(_text: str) -> list[float]:
        return [0.05] * 1536

    monkeypatch.setattr("backend.app.api.routes.faqs.embed_text", fake_embed)

    response = await api.post(
        "/faqs",
        headers=headers_for(alpha["tenant_id"], alpha["property_id"]),
        json={"question": "Do you allow dogs?", "answer": "Small dogs, on request."},
    )
    assert response.status_code == 201
    faq_id = response.json()["id"]

    async with owner_engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT tenant_id, property_id FROM faqs WHERE id = :id"), {"id": faq_id}
            )
        ).one()
    assert row.tenant_id == alpha["tenant_id"]
    assert row.property_id == alpha["property_id"]


async def test_cannot_update_or_delete_another_tenants_faq(api, two_hotels, monkeypatch):
    alpha, beta = two_hotels

    async def fake_embed(_text: str) -> list[float]:
        return [0.05] * 1536

    monkeypatch.setattr("backend.app.api.routes.faqs.embed_text", fake_embed)
    headers = headers_for(alpha["tenant_id"], alpha["property_id"])

    updated = await api.put(
        f"/faqs/{beta['faq_id']}",
        headers=headers,
        json={"question": "Hijacked?", "answer": "Should not apply."},
    )
    deleted = await api.delete(f"/faqs/{beta['faq_id']}", headers=headers)

    assert updated.status_code == 404
    assert deleted.status_code == 404


# ----- chat: sessions are private, and a turn survives its own commits -----


async def test_chat_session_of_another_tenant_is_invisible(api, two_hotels):
    alpha, beta = two_hotels

    created = await api.post(
        "/chat/sessions", headers=headers_for(beta["tenant_id"], beta["property_id"])
    )
    assert created.status_code == 200
    beta_session_id = created.json()["id"]

    alpha_headers = headers_for(alpha["tenant_id"], alpha["property_id"])
    assert (
        await api.get(f"/chat/sessions/{beta_session_id}", headers=alpha_headers)
    ).status_code == 404
    assert (
        await api.post(
            f"/chat/sessions/{beta_session_id}/messages",
            headers=alpha_headers,
            json={"content": "who are you?"},
        )
    ).status_code == 404
    assert (
        await api.post(f"/chat/sessions/{beta_session_id}/close", headers=alpha_headers)
    ).status_code == 404

    listed = await api.get("/chat/sessions", headers=alpha_headers)
    assert all(item["id"] != beta_session_id for item in listed.json())


async def test_a_chat_turn_survives_its_mid_turn_commits(api, two_hotels, monkeypatch):
    """Regression guard for the per-transaction tenant stamp.

    A turn commits more than once — the user message, then the assistant reply —
    and SQLAlchemy opens a fresh transaction after each commit. If the tenant were
    stamped once per request instead of once per transaction, the second write
    would land in an unstamped transaction and be refused once RLS is enabled.
    """
    alpha, _ = two_hotels
    headers = headers_for(alpha["tenant_id"], alpha["property_id"])

    async def fake_embed(_text: str) -> list[float]:
        return [0.05] * 1536

    class _Message:
        content = "Check-in is at 3pm."
        tool_calls = None

    class _Choice:
        message = _Message()

    class _Completion:
        choices = [_Choice()]

    async def fake_completion(**_kwargs):
        return _Completion()

    monkeypatch.setattr("backend.app.services.chat_service.embed_text", fake_embed, raising=False)
    monkeypatch.setattr("backend.app.services.faq_retrieval.embed_text", fake_embed, raising=False)
    monkeypatch.setattr("backend.app.services.chat_service.create_chat_completion", fake_completion)

    session_id = (await api.post("/chat/sessions", headers=headers)).json()["id"]
    turn = await api.post(
        f"/chat/sessions/{session_id}/messages",
        headers=headers,
        json={"content": "When can I check in?"},
    )

    assert turn.status_code == 200, turn.text
    body = turn.json()
    assert body["user_message"]["content"] == "When can I check in?"
    assert body["assistant_message"]["content"] == "Check-in is at 3pm."


async def test_the_streaming_chat_turn_persists_its_reply(api, two_hotels, monkeypatch):
    """The SSE path must still be inside the tenant's scope while it streams.

    Its database writes happen while the response body is being produced, which is
    after the endpoint function has returned. If the tenant context were tied to
    the endpoint call rather than the request, those writes would land in an
    unstamped transaction and row-level security would refuse them — the guest
    would see tokens stream by and the conversation would not be saved.
    """
    alpha, _ = two_hotels
    headers = headers_for(alpha["tenant_id"], alpha["property_id"])

    async def fake_embed(_text: str) -> list[float]:
        return [0.05] * 1536

    async def fake_stream(**_kwargs):
        class _Delta:
            content = "Breakfast runs until 10:30."
            tool_calls = None

        class _Choice:
            delta = _Delta()
            finish_reason = "stop"

        class _Chunk:
            choices = [_Choice()]

        async def _gen():
            yield _Chunk()

        return _gen()

    monkeypatch.setattr("backend.app.services.faq_retrieval.embed_text", fake_embed, raising=False)
    monkeypatch.setattr("backend.app.services.chat_service.create_chat_completion", fake_stream)

    session_id = (await api.post("/chat/sessions", headers=headers)).json()["id"]
    async with api.stream(
        "POST",
        f"/chat/sessions/{session_id}/messages/stream",
        headers=headers,
        json={"content": "When does breakfast end?"},
    ) as response:
        assert response.status_code == 200
        body = "".join([chunk async for chunk in response.aiter_text()])

    assert "event: error" not in body, f"stream reported an error: {body}"
    assert "event: done" in body

    # The reply must be readable back, which only happens if the write succeeded.
    detail = await api.get(f"/chat/sessions/{session_id}", headers=headers)
    roles = [m["role"] for m in detail.json()["messages"]]
    assert roles == ["user", "assistant"], f"turn was not persisted: {detail.json()}"
