# Auris — Finance AI Voice Agent

A voice agent for finance firms. Inbound Twilio calls flow through a Pipecat voice pipeline; an LLM router decides whether the caller wants to ask an FAQ (answered via Moss retrieval) or book a meeting. A WebSocket chat endpoint exposes the same agent over text for quick testing without STT/TTS, and a Next.js admin panel manages FAQs, places test calls, and lets you chat with the agent.

## Architecture

```
        ┌───────────────┐                ┌──────────────────────────────┐
PSTN ───▶│   Twilio      │── audio ws ──▶│  FastAPI /ws/twilio          │
        └───────────────┘                │     │                        │
                                         │     ▼  Pipecat Pipeline      │
        ┌───────────────┐                │  Deepgram STT                │
        │  Admin Panel  │── HTTP/WS ────▶│   ↓                          │
        │  (Next.js)    │                │  MossContextInjector (custom)│
        └───────────────┘                │   ↓                          │
                                         │  Groq LLM (+ submit_booking) │
                                         │   ↓                          │
                                         │  ElevenLabs TTS              │
                                         └──────────────────────────────┘
                                              │
                                              ▼
                                          Postgres + pgvector (FAQs, Bookings, Transcripts)
```

The text path (`/ws/chat`) routes through `router_agent → faq_agent | booking_agent`, retrieves FAQs from Postgres + pgvector (OpenAI embeddings), and writes the same `Booking` rows. No STT/TTS, no Pipecat — useful for testing agent logic in isolation. Both paths use Groq for LLM inference (default model `llama-3.3-70b-versatile`, configurable via `GROQ_MODEL`).

## Prerequisites

- Python 3.12
- [`uv`](https://docs.astral.sh/uv/) (`brew install uv` or `curl -LsSf https://astral.sh/uv/install.sh | sh`)
- A Twilio account, phone number, and an [`ngrok`](https://ngrok.com/) tunnel for inbound calls
- Accounts/keys for: Groq, Deepgram, ElevenLabs, OpenAI (FAQ embeddings)
- A Postgres database with the `pgvector` extension (see `docker-compose.yml`)

## Local development with `uv`

```bash
cp .env.example .env
# fill in keys; at minimum: ADMIN_API_KEY, GROQ_*, MOSS_*

uv sync                  # creates .venv and installs deps from pyproject.toml
uv run uvicorn backend.app.main:app --reload --port 8000
```

In another terminal:

```bash
cd admin-panel
cp .env.example .env.local   # set BACKEND_URL if not the default localhost:8000
npm install
npm run dev
```

- Backend Swagger UI: <http://localhost:8000/docs>
- Admin panel: <http://localhost:3000>

## Local development with Docker

```bash
cp .env.example .env
docker compose -f docker/docker-compose.yml up --build
```

The backend service mounts `./backend` into the container so any `.py` change triggers `uvicorn --reload` without rebuilding the image.

## Exposing locally for Twilio Media Streams (outbound only)

Outbound is the only path for now. Twilio still needs a publicly reachable
WSS URL for the audio stream — but **no HTTP webhook is required**, because
the call is created with inline TwiML via `calls.create(twiml=...)`.

```bash
ngrok http 8000
# copy the forwarding URL — e.g. https://abc-12-34.ngrok-free.dev
```

In `.env` set the **base** URL (no path — the code appends `/ws/twilio`):

```
TWILIO_WEBSOCKET_URL=wss://abc-12-34.ngrok-free.dev
```

Place a call (admin panel's Outbound Call page, or curl):

```bash
curl -X POST http://localhost:8000/admin/outbound \
  -H "X-Admin-Key: $ADMIN_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"to_number": "+1XXXXXXXXXX"}'
```

Flow: backend asks Twilio to dial `to_number` and passes inline TwiML
`<Connect><Stream url="wss://.../ws/twilio"/></Connect>`. When the callee
answers, Twilio opens that WSS, audio flows through the Pipecat pipeline,
and the agent greets them immediately.

> Trial Twilio accounts only call **verified** numbers. Add yours at
> Twilio console → Phone Numbers → Verified Caller IDs.

## Smoke-testing the WebSocket chat

The fastest way to verify the agent without setting up Twilio:

1. Sign in to the admin panel with `ADMIN_API_KEY`.
2. **FAQ Manager** → add a few FAQs (they'll be indexed in Moss).
3. **Chat** → ask one of the FAQ questions; you should see the answer come back.
4. **Chat** → say "I want to book a meeting Friday at 3pm with John about portfolio rebalancing"; the booking agent slot-fills and writes a `Booking` row.

Or hit the WebSocket directly with `websocat`:

```bash
websocat ws://localhost:8000/ws/chat
> What are your fees?
< Our typical advisory fee is...
```

## Environment variables

See [.env.example](.env.example). All values are read by [backend/app/config.py](backend/app/config.py) via `pydantic-settings`. A few notes:

| Variable | Notes |
|---|---|
| `APP_ENV` | When `local`, Twilio signature validation is skipped on `/twilio/inbound`. Set to `dev` or `prod` once a public URL is in place. |
| `ADMIN_API_KEY` | Shared key for FAQ CRUD endpoints and the admin panel login gate. |
| `TWILIO_WEBSOCKET_URL` | Public `wss://` URL Twilio streams audio to. Derived `https://` form is used for the inbound webhook. |
| `MOSS_INDEX_NAME` | Single index name; FAQs are upserted as documents in this index. |
| `GROQ_MODEL` | Default `llama-3.3-70b-versatile` — supports JSON mode and tool calling. For lower latency at the cost of quality, try `llama-3.1-8b-instant`. |

## Project layout

```
backend/app/
  main.py            FastAPI factory + lifespan
  config.py          pydantic-settings
  database.py        async SQLAlchemy engine, Base, get_db, init_db
  security.py        require_admin_key dependency
  models/            FAQ, Booking, CallTranscript (SQLAlchemy 2.0 Mapped style)
  schemas/           pydantic v2 request/response schemas
  api/routes/        health, faqs, twilio, chat, outbound
  agents/            prompts, router_agent, faq_agent, booking_agent
  pipeline/          voice_pipeline.py (Pipecat + Twilio media streams)
  services/          moss_service, twilio_service
admin-panel/         Next.js admin panel (FAQs, calls, bookings, chat, agents)
docker/
  Dockerfile.backend
  Dockerfile.admin-panel
  docker-compose.yml
```

## Known caveats

- **Moss retrieval is via the official `moss` SDK only** — no `pipecat-moss`. Both code paths (the WebSocket-chat `faq_agent` and the voice `MossContextInjector` processor) call the same `MossService` wrapper in [moss_service.py](backend/app/services/moss_service.py), which uses `MossClient.{create_index, add_docs, delete_docs, load_index, query}` per the [usemoss/moss Python examples](https://github.com/usemoss/moss/tree/main/examples/python).
- **`MossContextInjector` is a custom Pipecat `FrameProcessor`** — it sits between STT and the LLM in [voice_pipeline.py](backend/app/pipeline/voice_pipeline.py), intercepts `TranscriptionFrame`s, queries Moss, and injects the snippets as a system message via `LLMMessagesAppendFrame`. Verify the exact frame names against the Pipecat version you install — they're imported lazily inside `run_voice_pipeline` so the rest of the app boots even if names drift.
- **No call audio recording**: per the design decisions, only text transcripts are persisted. Add Twilio Recording API calls in [twilio.py](backend/app/api/routes/twilio.py) if compliance later requires audio.
- **No booking conflict checks**: the booking agent records what the caller asked for; double-booking is resolved manually via the admin UI in this MVP.
