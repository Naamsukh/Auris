import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

from .api.routes import (
    auth,
    bookings,
    calls,
    chat,
    faqs,
    health,
    operator,
    outbound,
    telnyx,
    twilio,
)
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
    # Fail fast on a configuration that would serve tenants insecurely, before any
    # request is accepted.
    get_settings().require_production_secrets()
    # Schema is Alembic's job (`alembic upgrade head`), not the app's. All the app
    # checks at boot is that it connects as a role row-level security applies to.
    await assert_app_role()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Auris — AI voice receptionist for hotels",
        version="0.1.0",
        description=(
            "Multi-tenant AI receptionist distributed through the Apaleo Store. "
            "Hoteliers sign in with Apaleo; each hotel gets its own phone number, "
            "FAQs, voice, and facts. Inbound calls are routed by the dialed number "
            "through a Pipecat voice pipeline, and /chat exposes the same agent "
            "over text for testing."
        ),
        lifespan=lifespan,
    )

    # The only browser origin is the admin panel. The previous allowlist named this
    # backend's own URL, which is not an origin any browser sends, and fell back to
    # "*" locally — a wildcard that a credentialed request must never be granted now
    # that authentication rides in a cookie.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.panel_base_url],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Property-Id"],
    )

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(operator.router)
    app.include_router(faqs.router)
    app.include_router(twilio.router)
    app.include_router(telnyx.router)
    app.include_router(chat.router)
    app.include_router(outbound.router)
    app.include_router(bookings.router)
    app.include_router(calls.router)
    return app


app = create_app()
