from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ...config import get_settings
from ...database import get_db
from ...schemas import HealthOut
from ...services.faq_retrieval import get_faq_retrieval_service

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    response_model=HealthOut,
    summary="Service health check",
    description=(
        "Reports liveness and the status of dependent services (database, FAQ "
        "retrieval). Used by orchestrators and the Streamlit admin UI to verify "
        "connectivity."
    ),
)
async def health(db: AsyncSession = Depends(get_db)) -> HealthOut:
    settings = get_settings()
    try:
        await db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:  # noqa: BLE001
        db_ok = False

    retrieval_ok = await get_faq_retrieval_service().ping()

    return HealthOut(
        status="ok" if db_ok else "degraded",
        app_env=settings.app_env,
        db_ok=db_ok,
        retrieval_ok=retrieval_ok,
    )
