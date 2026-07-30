from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...database import get_db
from ...models import FAQ, Booking, Call
from ...personalities import PERSONALITIES
from ...schemas import AdminStatsOut, OutboundCallRequest, PersonalityOut
from ...security import require_operator_key
from ...services.faq_retrieval import get_faq_retrieval_service
from ...services.telnyx_service import place_outbound_call as place_telnyx_call
from ...services.twilio_service import place_outbound_call as place_twilio_call

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_operator_key)])


@router.get(
    "/auth/verify",
    summary="Verify the admin key",
    description="Returns 200 when the X-Admin-Key header matches the configured admin key.",
)
async def verify_admin_key() -> dict:
    return {"ok": True}


@router.get(
    "/personalities",
    response_model=list[PersonalityOut],
    summary="List available voice personalities",
    description="Read-only list of the hardcoded voice personalities (name, TTS provider, voice id).",
)
async def list_personalities() -> list[PersonalityOut]:
    return [
        PersonalityOut(key=p.key, name=p.name, provider=p.provider.value, voice_id=p.voice_id)
        for p in PERSONALITIES.values()
    ]


@router.get(
    "/stats",
    response_model=AdminStatsOut,
    summary="Dashboard summary counts",
    description="Counts backing the admin dashboard's stat cards, plus orchestrator health.",
)
async def admin_stats(db: AsyncSession = Depends(get_db)) -> AdminStatsOut:
    total_calls = (await db.execute(select(func.count()).select_from(Call))).scalar_one()
    total_bookings = (await db.execute(select(func.count()).select_from(Booking))).scalar_one()
    total_faqs = (await db.execute(select(func.count()).select_from(FAQ))).scalar_one()
    retrieval_ok = await get_faq_retrieval_service().ping()
    return AdminStatsOut(
        total_calls=total_calls,
        total_bookings=total_bookings,
        total_faqs=total_faqs,
        total_personalities=len(PERSONALITIES),
        orchestrator_online=retrieval_ok,
    )


@router.post(
    "/outbound",
    summary="Place a test outbound call",
    description="Dials the given number and connects the answered call to the inbound webhook.",
)
async def outbound(payload: OutboundCallRequest) -> dict:
    placer = place_telnyx_call if payload.provider == "telnyx" else place_twilio_call
    try:
        call_sid = await placer(payload.to_number, payload.personality)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e)) from e
    return {"call_sid": call_sid, "provider": payload.provider, "personality": payload.personality}
