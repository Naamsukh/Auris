"""Pipecat voice pipeline for Twilio Media Streams.

Wires:
    Twilio (mu-law audio) -> STT (Deepgram) -> MossContextInjector ->
    Groq LLM (with submit_booking tool) -> TTS (ElevenLabs) -> Twilio.

The MossContextInjector is a custom FrameProcessor that intercepts each final
user transcription, queries the Moss SDK, and injects the retrieved snippets
into the LLM context as a system message before the LLM call.

All Pipecat imports live inside `run_voice_pipeline` so the rest of the app
can boot even if a Pipecat sub-package fails to import.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime

from fastapi import WebSocket

from ..agents.booking_agent import _persist as persist_booking
from ..agents.prompts import BOOKING_SYSTEM, FAQ_SYSTEM
from ..config import get_settings
from ..database import AsyncSessionLocal
from ..models import CallTranscript
from ..services.moss_service import get_moss_service

logger = logging.getLogger(__name__)


VOICE_SYSTEM = (
    "You are the AI receptionist for a finance firm. You answer caller "
    "questions using retrieved context AND can book meetings via the "
    "submit_booking tool. Keep replies short (1-2 sentences) — they are "
    "spoken aloud. If you don't know an answer from the retrieved context, "
    "offer to take a message.\n\n"
    + FAQ_SYSTEM.split("Retrieved context:")[0]
    + "\n\n"
    + BOOKING_SYSTEM.format(today=datetime.now(UTC).strftime("%A, %B %d, %Y"))
)


async def _record_transcript(call_sid: str, role: str, text: str, caller: str | None) -> None:
    async with AsyncSessionLocal() as s:
        s.add(CallTranscript(call_sid=call_sid, caller_number=caller, role=role, text=text))
        await s.commit()


async def run_voice_pipeline(websocket: WebSocket) -> None:
    """Build and run the Pipecat pipeline for a single Twilio call."""
    settings = get_settings()

    from pipecat.adapters.schemas.function_schema import FunctionSchema
    from pipecat.adapters.schemas.tools_schema import ToolsSchema
    from pipecat.audio.vad.silero import SileroVADAnalyzer
    from pipecat.frames.frames import (
        Frame,
        LLMMessagesAppendFrame,
        TranscriptionFrame,
        TTSSpeakFrame,
        TTSTextFrame,
    )
    from pipecat.pipeline.pipeline import Pipeline
    from pipecat.pipeline.runner import PipelineRunner
    from pipecat.pipeline.task import PipelineParams, PipelineTask
    from pipecat.processors.aggregators.llm_context import LLMContext
    from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair
    from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
    from pipecat.serializers.twilio import TwilioFrameSerializer
    from pipecat.services.deepgram.flux.stt import DeepgramFluxSTTService
    from pipecat.services.elevenlabs.tts import ElevenLabsTTSService
    from pipecat.services.groq.llm import GroqLLMService
    from pipecat.transports.websocket.fastapi import (
        FastAPIWebsocketParams,
        FastAPIWebsocketTransport,
    )

    moss_service = get_moss_service()

    class MossContextInjector(FrameProcessor):
        """Queries Moss on each user transcription and prepends retrieved
        snippets to the LLM context as a system message before the LLM runs.
        """

        def __init__(self, top_k: int = 5):
            super().__init__()
            self._top_k = top_k

        async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
            await super().process_frame(frame, direction)

            if (
                isinstance(frame, TranscriptionFrame)
                and direction == FrameDirection.DOWNSTREAM
                and getattr(frame, "text", "").strip()
            ):
                try:
                    snippets = await moss_service.query(frame.text, top_k=self._top_k)
                except Exception as e:  # noqa: BLE001
                    logger.warning("Moss query failed: %s", e)
                    snippets = []
                if snippets:
                    ctx = "Retrieved context:\n" + "\n---\n".join(snippets)
                    await self.push_frame(
                        LLMMessagesAppendFrame(messages=[{"role": "system", "content": ctx}]),
                        direction,
                    )

            await self.push_frame(frame, direction)

    # Twilio Media Streams sends "connected" first, then "start" with the
    # stream/call metadata. Skip non-start frames until we have a streamSid —
    # otherwise audio sent back to Twilio gets silently dropped.
    call_sid = "unknown"
    caller_number = None
    stream_sid = ""
    while not stream_sid:
        msg = await websocket.receive_text()
        data = json.loads(msg)
        if data.get("event") == "start":
            start = data.get("start", {})
            call_sid = start.get("callSid", "unknown")
            caller_number = start.get("customParameters", {}).get("From")
            stream_sid = start.get("streamSid", "")

    class TranscriptRecorder(FrameProcessor):
        """Persists final user transcripts and assistant TTS text to the DB."""

        async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
            await super().process_frame(frame, direction)
            if isinstance(frame, TranscriptionFrame):
                text = (getattr(frame, "text", "") or "").strip()
                if text:
                    asyncio.create_task(_record_transcript(call_sid, "user", text, caller_number))
            elif isinstance(frame, TTSTextFrame):
                text = (getattr(frame, "text", "") or "").strip()
                if text:
                    asyncio.create_task(
                        _record_transcript(call_sid, "assistant", text, caller_number)
                    )
            await self.push_frame(frame, direction)

    serializer = TwilioFrameSerializer(
        stream_sid=stream_sid,
        call_sid=call_sid,
        account_sid=settings.twilio_account_sid,
        auth_token=settings.twilio_auth_token,
    )
    transport = FastAPIWebsocketTransport(
        websocket=websocket,
        params=FastAPIWebsocketParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            add_wav_header=False,
            vad_analyzer=SileroVADAnalyzer(),
            serializer=serializer,
        ),
    )

    stt = DeepgramFluxSTTService(api_key=settings.deepgram_api_key)
    tts = ElevenLabsTTSService(
        api_key=settings.elevenlabs_api_key,
        voice_id=settings.elevenlabs_voice_id,
    )
    llm = GroqLLMService(api_key=settings.groq_api_key, model=settings.groq_model)

    moss_injector = MossContextInjector(top_k=5)
    transcript_recorder = TranscriptRecorder()

    submit_booking_schema = FunctionSchema(
        name="submit_booking",
        description="Persist a booking once name, datetime, and reason are collected.",
        properties={
            "name": {"type": "string"},
            "datetime_iso": {"type": "string"},
            "reason": {"type": "string"},
        },
        required=["name", "datetime_iso", "reason"],
    )

    context = LLMContext(
        messages=[{"role": "system", "content": VOICE_SYSTEM}],
        tools=ToolsSchema(standard_tools=[submit_booking_schema]),
    )
    context_aggregator = LLMContextAggregatorPair(context)

    async def _submit_booking_handler(params):  # type: ignore[no-untyped-def]
        args = params.arguments
        try:
            requested_dt = datetime.fromisoformat(args["datetime_iso"])
            if requested_dt.tzinfo is None:
                requested_dt = requested_dt.replace(tzinfo=UTC)
            booking_id = await persist_booking(
                args["name"],
                requested_dt,
                args["reason"],
                caller_phone=caller_number,
                call_sid=call_sid,
            )
            await params.result_callback(
                {
                    "ok": True,
                    "booking_id": booking_id,
                    "speak": (
                        f"Booked. Confirmation number {booking_id}. "
                        "Anything else I can help you with?"
                    ),
                }
            )
        except Exception as e:  # noqa: BLE001
            logger.exception("submit_booking failed")
            await params.result_callback({"ok": False, "error": str(e)})

    llm.register_function("submit_booking", _submit_booking_handler)

    pipeline = Pipeline(
        [
            transport.input(),
            stt,
            context_aggregator.user(),
            moss_injector,
            llm,
            tts,
            transcript_recorder,
            transport.output(),
            context_aggregator.assistant(),
        ]
    )

    task = PipelineTask(pipeline, params=PipelineParams())

    @transport.event_handler("on_client_connected")
    async def _greet(_transport, _client):  # type: ignore[no-untyped-def]
        # Speak first so the caller hears something the moment they pick up.
        # Static greeting avoids an LLM round-trip; subsequent turns use the LLM.
        await task.queue_frames(
            [
                TTSSpeakFrame(
                    "Hi, thanks for calling. I'm the AI receptionist — "
                    "I can answer questions about the firm or help you book a meeting. "
                    "How can I help you today?"
                )
            ]
        )

    runner = PipelineRunner()
    await runner.run(task)
