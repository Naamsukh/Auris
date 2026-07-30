import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

from .api.routes import bookings, calls, chat, faqs, health, outbound, telnyx, twilio
from .config import get_settings
from .database import assert_app_role

# Route loguru writes through a background thread so log I/O can't stall the
# voice pipeline's audio/LLM hot path. Default sink writes stderr synchronously.
#
# Every record carries a `call_id` (defaulted to "-" so non-call logs don't
# break the format). The voice pipeline binds a per-call id via
# logger.contextualize, so grepping e.g. `call:ab12cd34` surfaces a whole call.
logger.remove()
logger.configure(extra={"call_id": "-"})
logger.add(
    sys.stderr,
    enqueue=True,
    format=(
        "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
        "<level>{level: <8}</level> | "
        "<magenta>call:{extra[call_id]}</magenta> | "
        "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
        "<level>{message}</level>"
    ),
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Schema is Alembic's job (`alembic upgrade head`), not the app's. All the app
    # checks at boot is that it connects as a role row-level security applies to.
    await assert_app_role()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Auris — Finance AI Voice Agent",
        version="0.1.0",
        description=(
            "Inbound Twilio calls flow through a Pipecat voice pipeline; the "
            "LLM self-routes via tool selection (pgvector-retrieved FAQs vs the "
            "submit_booking tool). The /chat HTTP API exposes the same agent "
            "over text with persistent sessions for testing and admin use."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"] if settings.app_env == "local" else [settings.backend_url],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(health.router)
    app.include_router(faqs.router)
    app.include_router(twilio.router)
    app.include_router(telnyx.router)
    app.include_router(chat.router)
    app.include_router(outbound.router)
    app.include_router(bookings.router)
    app.include_router(calls.router)
    return app


app = create_app()
