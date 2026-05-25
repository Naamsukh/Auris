import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

from .api.routes import bookings, calls, chat, faqs, health, outbound, telnyx, twilio
from .config import get_settings
from .database import init_db

# Route loguru writes through a background thread so log I/O can't stall the
# voice pipeline's audio/LLM hot path. Default sink writes stderr synchronously.
logger.remove()
logger.add(sys.stderr, enqueue=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Auris — Finance AI Voice Agent",
        version="0.1.0",
        description=(
            "Inbound Twilio calls flow through a Pipecat voice pipeline; the "
            "LLM self-routes via tool selection (Moss-retrieved FAQs vs the "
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
