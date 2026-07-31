# Auris — AI voice receptionist for hotels

A multi-tenant AI receptionist distributed through the [Apaleo Store](https://apaleo.dev/guides/apaleo-store/listing-your-app.html). A hotelier connects their Apaleo account, we assign their hotel a phone number, and the agent answers guest calls: questions from that hotel's own FAQs, and booking requests. A text chat endpoint exercises the same agent without STT/TTS, and a Next.js panel manages FAQs, calls, bookings, and test calls.

## Tenancy model

```
Apaleo account  ──►  tenant          one OAuth connection, one refresh token
                       │
                       ├─► property  one hotel: phone number, FAQs, voice, facts
                       └─► property
```

A **tenant** is one Apaleo account, keyed by the `account_code` claim in the tokens Apaleo issues — consent is granted per account, so that claim is the tenant identity we get at install time. A **property** is one hotel inside it, because a group running three hotels needs three phone numbers, three FAQ sets, and three sets of facts under a single login.

Every table holding tenant data carries `tenant_id NOT NULL`; FAQs, calls, bookings, and chat sessions also carry `property_id`.

### How isolation is enforced

Three layers, because the first two are code and code gets forgotten:

1. **Identity.** Requests authenticate with a session token issued after Apaleo signs the user in. `require_session` verifies it, confirms the tenant is still connected, and checks the revocation watermark — all in one dependency, so no route can be written that skips part of it.
2. **Scoping.** Every query filters by tenant, and by property where relevant. `X-Property-Id` is validated against the session's tenant, so the browser-readable cookie behind it grants nothing.
3. **Row-level security.** Postgres policies compare `tenant_id` against `app.tenant_id`, stamped onto every transaction. An unset value reads *zero* rows, so a forgotten filter returns nothing instead of everything, and `WITH CHECK` turns a mis-stamped write into an error.

The app connects as `auris_app`, which owns nothing — owners bypass their own tables' policies, so `assert_app_role()` refuses to boot outside local development if the app's role could ignore RLS. Genuinely cross-tenant work (OAuth install, mapping a dialed number to a hotel, refreshing tokens) runs as `auris_operator`: a *separate role* rather than a session flag, so switching into it needs different credentials rather than one stray `SET`.

[tests/test_isolation.py](tests/test_isolation.py) (through the API) and [tests/test_rls.py](tests/test_rls.py) (against the database, with deliberately unscoped queries) are the release gates for all of this.

### How a call finds its hotel

The dialed number is the only signal an inbound call carries about the tenant:

1. The provider webhook's signature is verified against `APP_BASE_URL` — not a reconstructed request URL, because behind ngrok the app sees an internal address and `X-Forwarded-*` is attacker-controlled.
2. The dialed number resolves to a property, or the call is rejected. There is no default hotel: answering as one would greet a stranger as its customer and file the transcript in their account.
3. A five-minute, single-use call token is minted and put on the media-stream URL — the only parameter there. That URL appears in TwiML, which is visible in the provider's console, so the token also carries the `call_sid` and is checked against the call the provider actually connected.

## Prerequisites

- Python 3.12 and [`uv`](https://docs.astral.sh/uv/)
- Docker (Postgres with pgvector)
- An [Apaleo developer account](https://apaleo.dev) with a registered Connect client
- A Twilio or Telnyx number per hotel, and an [`ngrok`](https://ngrok.com/) tunnel for local audio
- Keys for: Groq or Cerebras (LLM), Deepgram (STT), ElevenLabs or Cartesia (TTS), OpenAI (FAQ embeddings)

## Local development

```bash
cp .env.example .env      # fill in the Apaleo client, the secrets, and provider keys

docker compose up -d db   # Postgres + pgvector; initdb creates the runtime roles
make migrate              # alembic upgrade head — schema, extension, RLS policies
make backend              # uvicorn on :8000

cd admin-panel && npm install && npm run dev   # panel on :3000
```

- Backend Swagger UI: <http://localhost:8000/docs>
- Admin panel: <http://localhost:3000>

`make db-reset` destroys the Postgres volume, which is also how the initdb role script gets re-applied.

## Onboarding a hotel

1. The hotelier clicks **Sign in with Apaleo** (or installs from the Apaleo Store — the same flow). The callback creates their tenant, stores an encrypted refresh token, and syncs their properties.
2. An operator assigns that property a phone number. Until then the agent is unreachable, and the dashboard says so.

   ```bash
   curl -X PUT http://localhost:8000/operator/properties/$PROPERTY_ID/phone-number \
     -H "X-Operator-Key: $OPERATOR_API_KEY" -H "Content-Type: application/json" \
     -d '{"phone_number": "+4930123456", "provider": "twilio"}'
   ```

   `GET /operator/tenants` lists tenants and their property counts.
3. The hotel adds FAQs and its facts, then tries the agent from **Chat** or a real call.

## Migrations

Schema changes are Alembic revisions; nothing is created at application startup.

```bash
make migrate                        # upgrade head
make migration m="add widgets"      # autogenerate a revision
```

Migrations connect as the owner (`MIGRATIONS_DATABASE_URL`); the app never does. A new table holding tenant data needs `tenant_id`, a grant to both runtime roles, and its own RLS policies — see [0003_rls.py](backend/alembic/versions/0003_rls.py).

## Tests

```bash
docker compose up -d db
make test
```

Each run creates a scratch database, migrates it, and drops it afterwards.

## Project layout

```
backend/app/
  main.py            FastAPI factory + lifespan (config and role checks)
  config.py          pydantic-settings, incl. the production secret checks
  database.py        engines for the app and operator roles, tenant stamping
  tenancy.py         current_tenant_id, tenant_session, operator_session
  security.py        session auth, tenant context, property resolution
  models/            tenant, property, FAQ, booking, call, transcript, chat
  api/routes/        auth, operator, faqs, chat, calls, bookings, twilio, telnyx
  agents/            prompts, LLM client, booking persistence
  pipeline/          voice_pipeline (Pipecat), processors, prompts, persistence
  services/          apaleo, token_store, session_tokens, call_tokens,
                     call_routing, webhook_signatures, faq_retrieval, chat, telephony
backend/alembic/     migrations (0001 schema, 0002 tenancy, 0003 RLS)
admin-panel/         Next.js panel (Apaleo sign-in, property switcher)
tests/               isolation and RLS gates, OAuth, voice path, migrations
```

## Environment variables

See [.env.example](.env.example). Everything is read by [backend/app/config.py](backend/app/config.py) via `pydantic-settings`. Outside `APP_ENV=local` the app refuses to start when a secret is unset, defaulted, or too short — a signing key of `""` should stop a deployment, not serve traffic.

| Variable | Notes |
|---|---|
| `APP_BASE_URL` | Public HTTPS origin. Telephony signatures are verified against this, not the request. |
| `APALEO_CLIENT_ID` / `_SECRET` | Connect client. Register `${PANEL_BASE_URL}/api/oauth/callback` as a redirect URI. |
| `TOKEN_ENCRYPTION_KEY` | Fernet key(s) for stored refresh tokens. Comma-separated to rotate: first encrypts, all decrypt. |
| `SESSION_JWT_SECRET` | Signs panel sessions and call tokens. |
| `INTERNAL_API_KEY` | Panel server ↔ backend, so only the panel can drive the OAuth flow. |
| `OPERATOR_API_KEY` | Our own cross-tenant tooling. Not a tenant credential. |
| `DATABASE_URL` | Must be the non-owner app role, or row-level security is inert. |

## Known caveats

- **No Apaleo webhooks or reservation push yet.** Bookings are recorded locally for the hotel to action; nothing is written back to Apaleo. Both are the next phase.
- **Uninstalls are detected lazily.** Apaleo sends no uninstall notification, so a tenant is marked disconnected when a token refresh returns `invalid_grant`. A transient Apaleo outage is deliberately *not* treated that way.
- **Single-use call tokens are tracked per process.** Behind more than one worker a leaked stream URL could be replayed once per worker; the `call_sid` binding is what holds in that case. Move the set to Postgres or Redis when scaling out.
- **Telnyx TeXML webhooks aren't signed** the way Call Control webhooks are, so a URL secret is the fallback. It is weaker, and only used when `TELNYX_PUBLIC_KEY` is unset.
- **Guest data retention is undecided.** `calls.full_transcript` and `caller_context` hold guest PII indefinitely. Logs mask phone numbers and never quote transcripts, but the database keeps them until someone sets a policy.
- **No per-user roles inside a tenant.** Anyone who can complete Apaleo's consent for an account administers that workspace.
