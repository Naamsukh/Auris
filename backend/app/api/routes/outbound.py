from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select

from ...models import FAQ, Booking, Call
from ...personalities import PERSONALITIES
from ...schemas import AdminStatsOut, OutboundCallRequest, PersonalityOut
from ...security import CurrentProperty, TenantDb, require_session
from ...services.faq_retrieval import get_faq_retrieval_service
from ...services.telnyx_service import place_outbound_call as place_telnyx_call
from ...services.twilio_service import place_outbound_call as place_twilio_call

# No /admin prefix: these are the signed-in hotelier's own endpoints, and the
# key-verification route they used to sit beside is gone — /auth/me replaced it
# when the shared admin key stopped being a credential.
router = APIRouter(tags=["workspace"], dependencies=[Depends(require_session)])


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
    summary="Dashboard summary counts for the selected hotel",
    description="Counts backing the dashboard's stat cards, plus retrieval health.",
)
async def workspace_stats(db: TenantDb, prop: CurrentProperty) -> AdminStatsOut:
    # These counts were global before multi-tenancy, which would now quietly show
    # a hotel everyone else's totals — a data leak the dashboard would present as
    # its own numbers.
    async def count_for(model) -> int:
        return (
            await db.execute(
                select(func.count())
                .select_from(model)
                .where(model.tenant_id == prop.tenant_id, model.property_id == prop.id)
            )
        ).scalar_one()

    return AdminStatsOut(
        total_calls=await count_for(Call),
        total_bookings=await count_for(Booking),
        total_faqs=await count_for(FAQ),
        # Personalities are a fixed catalogue, and retrieval health is
        # infrastructure — neither is tenant data.
        total_personalities=len(PERSONALITIES),
        orchestrator_online=await get_faq_retrieval_service().ping(),
    )


@router.post(
    "/outbound",
    summary="Place a test outbound call from this hotel's number",
    description="Dials the given number and connects the answered call to this hotel's agent.",
)
async def outbound(payload: OutboundCallRequest, prop: CurrentProperty) -> dict:
    if not prop.phone_number:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "this property has no phone number yet — contact us to activate it",
        )

    placer = place_telnyx_call if payload.provider == "telnyx" else place_twilio_call
    try:
        # The property decides which number to dial from; the requested voice is
        # an override for this one test call, carried inside the signed token.
        call_sid = await placer(payload.to_number, prop, personality=payload.personality)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e)) from e
    return {"call_sid": call_sid, "provider": payload.provider, "personality": payload.personality}
