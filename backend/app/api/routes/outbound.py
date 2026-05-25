from fastapi import APIRouter, Depends, HTTPException, status

from ...schemas import OutboundCallRequest
from ...security import require_admin_key
from ...services.telnyx_service import place_outbound_call as place_telnyx_call
from ...services.twilio_service import place_outbound_call as place_twilio_call

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin_key)])


@router.get(
    "/auth/verify",
    summary="Verify the admin key",
    description="Returns 200 when the X-Admin-Key header matches the configured admin key.",
)
async def verify_admin_key() -> dict:
    return {"ok": True}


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
