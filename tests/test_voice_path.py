"""The voice path: who is allowed to start a call, and as which hotel.

The stream URL is not a secret — it appears in TwiML, which is visible in the
provider's console and logs — so these tests are about what an attacker gains by
having it: a forged webhook, a replayed URL, or a token pointed at someone else's
hotel must all fail.
"""

import base64
import hashlib
import hmac
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from backend.app.services import call_tokens

TWILIO_AUTH_TOKEN = "twilio-test-auth-token"
APP_BASE_URL = "https://calls.auris.test"


@pytest.fixture(autouse=True)
def voice_settings(monkeypatch):
    from backend.app.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setenv("SESSION_JWT_SECRET", "v" * 40)
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", TWILIO_AUTH_TOKEN)
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC-test")
    monkeypatch.setenv("TWILIO_WEBSOCKET_URL", "wss://calls.auris.test")
    monkeypatch.setenv("APP_BASE_URL", APP_BASE_URL)
    call_tokens.reset_spent_tokens()
    yield
    get_settings.cache_clear()
    call_tokens.reset_spent_tokens()


@pytest.fixture
async def api(app_sessions):
    from backend.app.main import create_app

    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        yield client


def headers_for(tenant_id: uuid.UUID, property_id: uuid.UUID) -> dict[str, str]:
    from backend.app.services import session_tokens

    return {
        "Authorization": f"Bearer {session_tokens.issue(tenant_id, 'user-1')}",
        "X-Property-Id": str(property_id),
    }


def twilio_signature(url: str, form: dict[str, str]) -> str:
    payload = url + "".join(f"{k}{form[k]}" for k in sorted(form))
    digest = hmac.new(TWILIO_AUTH_TOKEN.encode(), payload.encode(), hashlib.sha1).digest()
    return base64.b64encode(digest).decode()


async def post_webhook(api, form: dict[str, str], *, signature: str | None = None):
    url = f"{APP_BASE_URL}/incoming-call"
    return await api.post(
        "/incoming-call",
        data=form,
        headers={"X-Twilio-Signature": signature or twilio_signature(url, form)},
    )


# ----- webhook authenticity -----


async def test_unsigned_webhook_is_refused(api, make_tenant):
    """Without this, anyone could claim a call arrived at any of our numbers."""
    await make_tenant(phone_number="+15550100001")
    response = await api.post("/incoming-call", data={"To": "+15550100001", "CallSid": "CA1"})
    assert response.status_code == 403


async def test_webhook_with_a_wrong_signature_is_refused(api, make_tenant):
    await make_tenant(phone_number="+15550100002")
    response = await post_webhook(
        api, {"To": "+15550100002", "CallSid": "CA2"}, signature="not-the-right-signature"
    )
    assert response.status_code == 403


async def test_signature_is_checked_against_the_public_url(api, make_tenant):
    """Signed for a different host, so it must fail: the URL is part of the MAC.

    The app sees an internal URL behind ngrok or a load balancer, which is why the
    canonical base comes from configuration and not from the request.
    """
    await make_tenant(phone_number="+15550100003")
    form = {"To": "+15550100003", "CallSid": "CA3"}
    wrong = twilio_signature("https://attacker.example/incoming-call", form)
    response = await post_webhook(api, form, signature=wrong)
    assert response.status_code == 403


# ----- routing by dialed number -----


async def test_a_signed_call_to_a_known_number_gets_a_token(api, make_tenant, owner_engine):
    tenant_id, property_id = await make_tenant(phone_number="+15550100010")
    response = await post_webhook(api, {"To": "+15550100010", "CallSid": "CA10", "From": "+1999"})

    assert response.status_code == 200
    body = response.text
    assert "token=" in body
    # The old attacker-settable parameters must be gone, not merely supplemented.
    assert "personality=" not in body
    assert "cid=" not in body
    assert "peer=" not in body

    token = body.split("token=")[1].split("&")[0].split('"')[0]
    claims = call_tokens.verify(token)
    assert claims.tenant_id == tenant_id
    assert claims.property_id == property_id
    assert claims.call_sid == "CA10"


async def test_a_call_to_an_unassigned_number_is_rejected(api):
    """No default hotel: answering as someone would file a stranger's call there."""
    response = await post_webhook(api, {"To": "+15550199999", "CallSid": "CA11"})
    assert response.status_code == 200
    assert "<Reject" in response.text
    assert "Stream" not in response.text


async def test_a_call_for_a_disconnected_tenant_is_rejected(api, make_tenant, owner_engine):
    tenant_id, _ = await make_tenant(phone_number="+15550100012")
    async with owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE tenants SET status = 'disconnected' WHERE id = :t"), {"t": tenant_id}
        )

    response = await post_webhook(api, {"To": "+15550100012", "CallSid": "CA12"})
    assert "<Reject" in response.text


async def test_two_hotels_get_tokens_for_their_own_property(api, make_tenant):
    alpha_tenant, alpha_property = await make_tenant(phone_number="+15550100020")
    beta_tenant, beta_property = await make_tenant(phone_number="+15550100021")

    alpha = await post_webhook(api, {"To": "+15550100020", "CallSid": "CA20"})
    beta = await post_webhook(api, {"To": "+15550100021", "CallSid": "CA21"})

    alpha_claims = call_tokens.verify(alpha.text.split("token=")[1].split('"')[0])
    beta_claims = call_tokens.verify(beta.text.split("token=")[1].split('"')[0])

    assert (alpha_claims.tenant_id, alpha_claims.property_id) == (alpha_tenant, alpha_property)
    assert (beta_claims.tenant_id, beta_claims.property_id) == (beta_tenant, beta_property)


# ----- call tokens -----


def test_call_token_round_trip():
    tenant_id, property_id = uuid.uuid4(), uuid.uuid4()
    token = call_tokens.issue(
        tenant_id=tenant_id, property_id=property_id, direction="inbound", call_sid="CA-1"
    )
    claims = call_tokens.verify(token)
    assert claims.tenant_id == tenant_id
    assert claims.property_id == property_id
    assert claims.call_sid == "CA-1"


def test_a_call_token_is_single_use():
    """A stream URL that leaks from TwiML or a log must not work a second time."""
    token = call_tokens.issue(tenant_id=uuid.uuid4(), property_id=uuid.uuid4(), direction="inbound")
    call_tokens.verify(token)
    with pytest.raises(call_tokens.CallTokenError, match="already been used"):
        call_tokens.verify(token)


def test_an_expired_call_token_is_refused(monkeypatch):
    from datetime import timedelta

    monkeypatch.setattr(call_tokens, "CALL_TOKEN_TTL", timedelta(seconds=-10))
    token = call_tokens.issue(tenant_id=uuid.uuid4(), property_id=uuid.uuid4(), direction="inbound")
    with pytest.raises(call_tokens.CallTokenError):
        call_tokens.verify(token)


def test_a_session_token_cannot_open_a_call():
    """Audience separation, checked from the other direction."""
    from backend.app.services import session_tokens

    session = session_tokens.issue(uuid.uuid4(), "user-1")
    with pytest.raises(call_tokens.CallTokenError):
        call_tokens.verify(session)


def test_a_call_token_cannot_open_the_panel():
    from backend.app.services import session_tokens

    token = call_tokens.issue(tenant_id=uuid.uuid4(), property_id=uuid.uuid4(), direction="inbound")
    with pytest.raises(session_tokens.SessionTokenError):
        session_tokens.verify(token)


def test_a_token_signed_with_another_secret_is_refused(monkeypatch):
    from backend.app.config import get_settings

    token = call_tokens.issue(tenant_id=uuid.uuid4(), property_id=uuid.uuid4(), direction="inbound")
    monkeypatch.setenv("SESSION_JWT_SECRET", "different" * 5)
    get_settings.cache_clear()
    with pytest.raises(call_tokens.CallTokenError):
        call_tokens.verify(token)


# ----- binding the token to the call the provider actually connected -----


def _context_for(expected_call_sid: str | None):
    from backend.app.pipeline.voice_pipeline import CallContext
    from backend.app.services.call_routing import RoutedProperty

    prop = RoutedProperty(
        tenant_id=uuid.uuid4(),
        property_id=uuid.uuid4(),
        name="Test Hotel",
        timezone="UTC",
        personality_key="grace",
        business_facts=None,
        provider="twilio",
    )
    return CallContext(
        tenant_id=prop.tenant_id,
        property_id=prop.property_id,
        property=prop,
        direction="inbound",
        expected_call_sid=expected_call_sid,
        peer="+1999",
    )


def test_a_token_for_a_different_call_is_rejected():
    """The check that makes a leaked stream URL near-useless on its own."""
    assert _context_for("CA-mine").matches_provider_call("CA-someone-elses") is False


def test_a_token_for_the_connected_call_is_accepted():
    assert _context_for("CA-mine").matches_provider_call("CA-mine") is True


def test_an_outbound_token_has_no_call_to_bind_to():
    """Twilio assigns the id after the call is created, so there is nothing to compare."""
    assert _context_for(None).matches_provider_call("CA-anything") is True


# ----- outbound calls -----


async def test_outbound_dials_from_the_hotels_own_number(api, make_tenant, monkeypatch):
    """A test call must go out on the hotel's own number, carrying a call token.

    This is the whole outbound path: the endpoint has to hand the placer the
    property, not just a voice name, or nothing can resolve which number to dial
    from.
    """
    from backend.app.services import twilio_service

    tenant_id, property_id = await make_tenant(phone_number="+15550100030")
    placed: dict[str, str] = {}

    class _FakeCalls:
        @staticmethod
        def create(*, to: str, from_: str, twiml: str):
            placed.update(to=to, from_=from_, twiml=twiml)
            return type("Call", (), {"sid": "CA-outbound-1"})()

    monkeypatch.setattr(
        twilio_service, "_client", lambda: type("Client", (), {"calls": _FakeCalls()})()
    )

    response = await api.post(
        "/outbound",
        headers=headers_for(tenant_id, property_id),
        json={"to_number": "+15559998888", "provider": "twilio"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["call_sid"] == "CA-outbound-1"
    assert placed["from_"] == "+15550100030"
    assert placed["to"] == "+15559998888"
    assert "token=" in placed["twiml"]

    token = placed["twiml"].split("token=")[1].split('"')[0]
    claims = call_tokens.verify(token)
    assert claims.tenant_id == tenant_id
    assert claims.property_id == property_id
    assert claims.direction == "outbound"


async def test_outbound_is_refused_before_a_number_is_assigned(api, make_tenant):
    tenant_id, property_id = await make_tenant()  # no phone number yet

    response = await api.post(
        "/outbound",
        headers=headers_for(tenant_id, property_id),
        json={"to_number": "+15559998888", "provider": "twilio"},
    )
    assert response.status_code == 409


async def test_outbound_honours_the_chosen_voice(api, make_tenant, monkeypatch):
    """The panel offers a voice per test call, so the request must be able to set it.

    Safe because it travels inside the signed token rather than as a query
    parameter anyone could rewrite.
    """
    from backend.app.services import twilio_service

    tenant_id, property_id = await make_tenant(phone_number="+15550100031")
    placed: dict[str, str] = {}

    class _FakeCalls:
        @staticmethod
        def create(*, to: str, from_: str, twiml: str):
            placed.update(twiml=twiml)
            return type("Call", (), {"sid": "CA-outbound-2"})()

    monkeypatch.setattr(
        twilio_service, "_client", lambda: type("Client", (), {"calls": _FakeCalls()})()
    )

    response = await api.post(
        "/outbound",
        headers=headers_for(tenant_id, property_id),
        json={"to_number": "+15559998888", "provider": "twilio", "personality": "kylee"},
    )
    assert response.status_code == 200, response.text

    token = placed["twiml"].split("token=")[1].split('"')[0]
    assert call_tokens.verify(token).personality == "kylee"


# ----- Telnyx outbound answer URL -----


async def test_telnyx_answer_url_can_pass_our_own_verification(make_tenant, monkeypatch):
    """The answer webhook must accept the URL the outbound placer built.

    TeXML applications aren't signature-signed, so verification falls back to a
    secret in the URL — and an answer URL without it is refused by our own check,
    leaving the call connected to nothing.
    """
    import httpx

    from backend.app.config import get_settings
    from backend.app.models.tenant import Property
    from backend.app.services import telnyx_service, webhook_signatures

    monkeypatch.setenv("TELNYX_API_KEY", "telnyx-test-key")
    monkeypatch.setenv("TELNYX_CONNECTION_ID", "texml-app-1")
    monkeypatch.setenv("TELNYX_WEBSOCKET_URL", "wss://calls.auris.test")
    monkeypatch.setenv("TELNYX_PUBLIC_KEY", "")
    monkeypatch.setenv("TELNYX_WEBHOOK_SECRET", "webhook-shared-secret")
    get_settings.cache_clear()

    tenant_id, property_id = await make_tenant(phone_number="+15550100040")
    prop = Property(
        id=property_id,
        tenant_id=tenant_id,
        apaleo_property_id="BER",
        name="Test Hotel",
        phone_number="+15550100040",
        provider="telnyx",
    )

    sent: dict[str, str] = {}

    class _FakeResponse:
        status_code = 200

        @staticmethod
        def raise_for_status() -> None:
            return None

        @staticmethod
        def json() -> dict:
            return {"data": {"call_sid": "TX-1"}}

    class _FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            return False

        async def post(self, _url, *, headers=None, data=None):
            sent.update(data or {})
            return _FakeResponse()

    monkeypatch.setattr(httpx, "AsyncClient", lambda **_kwargs: _FakeClient())

    await telnyx_service.place_outbound_call("+15559998888", prop)

    answer_url = sent["Url"]
    query = httpx.URL(answer_url).params
    assert query.get("token"), "answer URL carries no call token"
    assert webhook_signatures.verify_telnyx(
        raw_body=b"",
        signature=None,
        timestamp=None,
        secret_param=query.get("wh"),
    ), "our own webhook verification rejects the answer URL we generated"
