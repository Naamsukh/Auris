"""Pipecat voice pipeline for Twilio / Telnyx Media Streams.

Wires:
    <provider> (mu-law audio) -> STT (Deepgram) -> FaqContextInjector ->
    Groq LLM (with submit_booking / remember tools) -> TTS -> UserIdleHandler
    -> TranscriptRecorder -> <provider>.

This module is the orchestrator: it handles the WebSocket handshake, constructs
services, assembles the pipeline, and runs it. The heavy lifting lives in:
  - prompts.py          — system prompt + caller-memory LLM logic
  - call_persistence.py — DB ops for calls and transcripts
  - processors.py       — all custom FrameProcessor subclasses
"""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from fastapi import WebSocket
from loguru import logger
from pipecat.adapters.schemas.function_schema import FunctionSchema
from pipecat.adapters.schemas.tools_schema import ToolsSchema
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.frames.frames import TTSSpeakFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from pipecat.serializers.telnyx import TelnyxFrameSerializer
from pipecat.serializers.twilio import TwilioFrameSerializer
from pipecat.services.cartesia.tts import CartesiaTTSService
from pipecat.services.cerebras.llm import CerebrasLLMService
from pipecat.services.deepgram.flux.stt import DeepgramFluxSTTService
from pipecat.services.elevenlabs.tts import ElevenLabsTTSService
from pipecat.services.groq.llm import GroqLLMService
from pipecat.services.llm_service import FunctionCallResultProperties
from pipecat.transports.websocket.fastapi import (
    FastAPIWebsocketParams,
    FastAPIWebsocketTransport,
)
from pipecat.turns.user_turn_strategies import ExternalUserTurnStrategies

from ..agents.booking_agent import persist_booking
from ..agents.llm_client import api_key_for, model_for, voice_provider
from ..config import get_settings
from ..personalities import TTSProvider, get_personality
from ..services.call_routing import RoutedProperty
from ..services.faq_retrieval import get_faq_retrieval_service
from ..tenancy import current_tenant_id
from .call_persistence import finalize_call, record_call_start, serialize_caller_context
from .processors import (
    ContextTrimmer,
    FaqContextInjector,
    STTDebugLogger,
    TranscriptRecorder,
    UserIdleHandler,
)
from .prompts import build_voice_system, render_memory, update_caller_memory


@dataclass(frozen=True)
class CallContext:
    """Everything the pipeline knows about a call before a word is spoken.

    Assembled by the webhook from a verified call token plus the property row, so
    nothing here came from a query parameter a caller could set. `property` holds
    the hotel's voice, name, and facts; `expected_call_sid` is checked against the
    id the provider announces, which is what makes a leaked stream URL useless on
    its own.
    """

    tenant_id: uuid.UUID
    property_id: uuid.UUID
    property: RoutedProperty
    direction: str
    expected_call_sid: str | None
    peer: str | None
    # Set only for test calls placed from the panel, where the operator picked a
    # voice for this call. Inbound calls always use the hotel's configured one.
    personality: str | None = None

    def matches_provider_call(self, provider_call_sid: str) -> bool:
        """Does the connected call match the one this token was minted for?

        An outbound token carries no id — the provider assigns it after the call
        is created — so those pass on their five-minute life and single use alone.
        """
        if not self.expected_call_sid:
            return True
        if not provider_call_sid or provider_call_sid == "unknown":
            # The provider didn't name the call (Telnyx sometimes doesn't). The
            # token still had to be signed by us and unspent, so allow it.
            return True
        return self.expected_call_sid == provider_call_sid


async def run_voice_pipeline(
    websocket: WebSocket,
    provider: Literal["twilio", "telnyx"] = "twilio",
    *,
    ctx: CallContext,
) -> None:
    """Tag the whole call with a short unique id, then build and run it.

    A short `call_id` is generated and bound via `logger.contextualize`, which
    sets a contextvar that propagates to every child task and FrameProcessor in
    the pipeline. As a result every log line for this call — across all modules,
    with no per-log changes — carries `call:<id>`, so a single grep surfaces the
    entire call. The bind is a one-time contextvar set; it adds no per-frame or
    audio-path overhead.
    """
    call_id = uuid.uuid4().hex[:8]
    with logger.contextualize(call_id=call_id):
        # Every database write for this call belongs to one tenant; setting it here
        # covers the pipeline's own sessions and every task it spawns.
        token = current_tenant_id.set(ctx.tenant_id)
        try:
            await _run_voice_pipeline(websocket, provider, ctx, call_id)
        finally:
            current_tenant_id.reset(token)


async def _run_voice_pipeline(
    websocket: WebSocket,
    provider: Literal["twilio", "telnyx"],
    ctx: CallContext,
    call_id: str,
) -> None:
    """Build and run the Pipecat pipeline for a single call.

    `provider` selects how the WS handshake is parsed and which Pipecat
    serializer is used. The voice comes from the hotel's own configuration.
    """
    settings = get_settings()
    persona = get_personality(ctx.personality or ctx.property.personality_key)

    # -------------------------------------------------------------------------
    # WebSocket handshake — wait for provider "start" event to get call ids
    # -------------------------------------------------------------------------
    # Both Twilio and Telnyx send "connected" first, then "start" with the
    # stream/call metadata. The field names differ between providers, so we
    # branch on `provider` to extract the right ids.

    # Nothing is read from the query string: it carried a token, which the route
    # already verified, and its claims are in `ctx`.
    direction = ctx.direction

    call_sid = ctx.expected_call_sid or "unknown"
    caller_number: str | None = ctx.peer
    stream_sid = ""
    call_control_id = ""  # telnyx-only
    # What the provider itself reports in its `start` event, kept separate from the
    # token's claims so the two can be compared rather than conflated.
    provider_call_sid = ""
    provider_caller_number: str | None = None
    inbound_encoding = "PCMU"
    outbound_encoding = "PCMU"

    while not stream_sid:
        msg = await websocket.receive_text()
        data = json.loads(msg)
        if data.get("event") != "start":
            continue
        start = data.get("start", {})
        if provider == "twilio":
            provider_call_sid = start.get("callSid", "unknown")
            provider_caller_number = start.get("customParameters", {}).get("From")
            stream_sid = start.get("streamSid", "")
        else:  # telnyx
            call_control_id = start.get("call_control_id", "")
            provider_call_sid = call_control_id or "unknown"
            provider_caller_number = start.get("from") or start.get("From")
            stream_sid = data.get("stream_id") or start.get("stream_id", "")
            media_format = start.get("media_format", {}) or {}
            outbound_encoding = media_format.get("encoding", "PCMU")  # decode what Telnyx sends us
            inbound_encoding = (
                "PCMU"  # always send PCMU to Telnyx (matches pipecat official example)
            )
            logger.info(
                "Telnyx start | stream_id={!r} | call_control_id={!r} | encoding={!r}",
                stream_sid,
                call_control_id,
                inbound_encoding,
            )

    # The token names the call it was minted for; the provider announces the call
    # it actually connected. They must agree, or this is a replay of a stream URL
    # that leaked from TwiML, a provider console, or a log.
    if not ctx.matches_provider_call(provider_call_sid):
        logger.warning("closing a stream whose token was minted for a different call")
        raise PermissionError("call token does not match the connected call")

    # Prefer the provider's own id once it has announced one; the token's copy is
    # what the webhook saw, which for Telnyx is sometimes absent.
    if provider_call_sid and provider_call_sid != "unknown":
        call_sid = provider_call_sid
    if provider_caller_number:
        caller_number = provider_caller_number

    if not call_sid or call_sid == "unknown":
        logger.warning(
            "No provider call id captured | provider={} | direction={} — "
            "recording call_sid='unknown'.",
            provider,
            direction,
        )
    logger.info(
        "Call identified | provider={} | direction={} | call_sid={} | property={}",
        provider,
        direction,
        call_sid,
        ctx.property_id,
    )
    await record_call_start(
        call_sid,
        call_id,
        provider,
        direction,
        caller_number,
        tenant_id=ctx.tenant_id,
        property_id=ctx.property_id,
    )

    # -------------------------------------------------------------------------
    # Transport
    # -------------------------------------------------------------------------
    if provider == "twilio":
        serializer = TwilioFrameSerializer(
            stream_sid=stream_sid,
            call_sid=call_sid,
            account_sid=settings.twilio_account_sid,
            auth_token=settings.twilio_auth_token,
        )
    else:
        serializer = TelnyxFrameSerializer(
            stream_id=stream_sid,
            outbound_encoding=outbound_encoding,
            inbound_encoding=inbound_encoding,
            call_control_id=call_control_id,
            api_key=settings.telnyx_api_key,
        )

    transport = FastAPIWebsocketTransport(
        websocket=websocket,
        params=FastAPIWebsocketParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            add_wav_header=False,
            # Telnyx RTP mode requires strict 20ms packet boundaries; the default of
            # 4 × 10ms = 40ms causes audio artifacts on Telnyx (Twilio is lenient).
            audio_out_10ms_chunks=2 if provider == "telnyx" else 4,
            vad_analyzer=SileroVADAnalyzer(
                params=VADParams(confidence=0.9, start_secs=0.2, stop_secs=0.2, min_volume=0.7),
            ),
            serializer=serializer,
        ),
    )

    # -------------------------------------------------------------------------
    # STT / LLM / TTS services
    # -------------------------------------------------------------------------
    stt = DeepgramFluxSTTService(
        api_key=settings.deepgram_api_key,
        settings=DeepgramFluxSTTService.Settings(
            eager_eot_threshold=0.5,
            min_confidence=0.6,
        ),
    )

    logger.info(
        "TTS | personality={} | provider={} | voice={}",
        persona.key,
        persona.provider.value,
        persona.voice_id,
    )
    if persona.provider == TTSProvider.CARTESIA:
        tts = CartesiaTTSService(
            api_key=settings.cartesia_api_key,
            settings=CartesiaTTSService.Settings(
                model=persona.model or "sonic-3",
                voice=persona.voice_id,
            ),
        )
    else:
        tts = ElevenLabsTTSService(
            api_key=settings.elevenlabs_api_key,
            settings=ElevenLabsTTSService.Settings(
                # Flash v2.5: ~75ms TTFB vs ~300ms on Multilingual v2.
                model=persona.model or "eleven_flash_v2_5",
                voice=persona.voice_id,
                stability=persona.stability,
                similarity_boost=persona.similarity_boost,
                style=persona.style,
                use_speaker_boost=persona.use_speaker_boost,
            ),
        )

    # Retry behavior: underlying OpenAI SDK retries up to 2x on connection
    # errors / 429 / 5xx. retry_on_timeout adds one more path for stalled streams.
    #
    # reasoning_effort is only valid for gpt-oss / reasoning models; other
    # models (llama-*, gemma-*) reject it, so only pass it through `extra`
    # when the active model supports it.
    # Groq and Cerebras share the OpenAI-compatible interface. The voice pipeline
    # builds a single LLM service at startup, so there's no per-request failover
    # like the chat path; voice_provider() picks the primary (or fallback) that
    # actually has an API key configured.
    provider = voice_provider()
    llm_model = model_for(provider)
    llm_extra: dict = {}
    if "gpt-oss" in llm_model:
        llm_extra["reasoning_effort"] = settings.groq_reasoning_effort
    llm_service_cls = CerebrasLLMService if provider == "cerebras" else GroqLLMService
    llm = llm_service_cls(
        api_key=api_key_for(provider),
        settings=llm_service_cls.Settings(
            model=llm_model,
            extra=llm_extra,
        ),
        retry_on_timeout=True,
        retry_timeout_secs=8.0,
    )

    # -------------------------------------------------------------------------
    # LLM context + tools
    # -------------------------------------------------------------------------
    submit_booking_schema = FunctionSchema(
        name="submit_booking",
        description=(
            "Persist a booking. ONLY call this after the caller has explicitly "
            "given their real full name AND a specific date and time. NEVER "
            "invent, guess, or use placeholder values for any field — if a slot "
            "is missing, ask the caller for it instead of calling this tool."
        ),
        properties={
            "name": {
                "type": "string",
                "description": "The caller's full name, exactly as they gave it. Never a placeholder.",
            },
            "datetime_iso": {
                "type": "string",
                "description": "Meeting time in ISO 8601, from the date/time the caller actually stated.",
            },
            "reason": {
                "type": "string",
                "description": "What the meeting is about, taken from the conversation.",
            },
        },
        required=["name", "datetime_iso", "reason"],
    )
    end_call_schema = FunctionSchema(
        name="end_call",
        description=(
            "Hang up the call. Call this when the caller clearly wants to end the "
            "conversation — they say goodbye, 'bye', 'that's all', 'cut the call', "
            "'you can hang up', 'no thanks, that's everything', or otherwise signal "
            "they're done. A short spoken sign-off is played automatically, so do "
            "NOT also produce your own goodbye text — just call this tool."
        ),
        properties={},
        required=[],
    )
    remember_schema = FunctionSchema(
        name="remember",
        description=(
            "Save a durable fact about THIS caller so you don't forget or re-ask it "
            "later in the call: their name (and spelling), phone, email, business "
            "name/type, location, what they want, or a decision they made. Call this "
            "the moment such a fact comes up, IN ADDITION to your spoken reply — "
            "never instead of replying. Do NOT call it for small talk or for general "
            "questions that reveal nothing personal."
        ),
        properties={
            "note": {
                "type": "string",
                "description": "The new fact in a short phrase, e.g. 'Name is Jamie (J-A-M-I-E)' "
                "or 'Runs a cafe in Wellington' or 'Booked Thu 2pm, confirmation 41'.",
            }
        },
        required=["note"],
    )

    # Memory: a running CALLER MEMORY pinned as a system message at index 1.
    # The agent signals via the `remember` tool; merges run in the background
    # so they add no latency. Both messages[0] and messages[1] are preserved
    # by ContextTrimmer so durable facts survive transcript compaction.
    memory_state = {"text": ""}
    memory_lock = asyncio.Lock()
    memory_msg = {"role": "system", "content": render_memory("")}
    context = LLMContext(
        messages=[
            {"role": "system", "content": build_voice_system(persona.name, ctx.property)},
            memory_msg,
        ],
        tools=ToolsSchema(standard_tools=[submit_booking_schema, remember_schema, end_call_schema]),
    )

    # Deepgram Flux broadcasts UserStartedSpeakingFrame / UserStoppedSpeakingFrame
    # at start- and end-of-turn, so ExternalUserTurnStrategies drives the aggregator
    # off those frames instead of the VAD-based default (which drops very short
    # utterances when end-of-turn fires before/with the transcription).
    context_aggregator = LLMContextAggregatorPair(
        context,
        user_params=LLMUserAggregatorParams(
            user_turn_strategies=ExternalUserTurnStrategies(),
        ),
    )

    # -------------------------------------------------------------------------
    # Tool handlers
    # -------------------------------------------------------------------------
    async def _merge_memory(note: str) -> None:
        async with memory_lock:
            new_mem = await update_caller_memory(memory_state["text"], note)
        if new_mem and new_mem != memory_state["text"]:
            memory_state["text"] = new_mem
            memory_msg["content"] = render_memory(new_mem)
            logger.info("Caller memory updated | {} chars", len(new_mem))

    async def _remember_handler(params):  # type: ignore[no-untyped-def]
        note = (params.arguments or {}).get("note", "")
        if note.strip():
            asyncio.create_task(_merge_memory(note))
        # Re-run the LLM so it produces a spoken reply: the model often emits
        # ONLY the remember tool call with no accompanying text, which would
        # otherwise leave the TTS with nothing to say. The merge above runs in
        # the background, so this adds no memory-merge latency.
        await params.result_callback({"ok": True})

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
                tenant_id=ctx.tenant_id,
                property_id=ctx.property_id,
                caller_phone=caller_number,
                call_sid=call_sid,
            )
            # Speak the confirmation deterministically and suppress the LLM
            # re-run. Re-running the model here to verbalize the result is what
            # let gpt-oss degenerate into garbled token bursts (ellipsis/dots
            # streamed straight to TTS); a fixed string can't glitch.
            speak = f"Booked. Confirmation number {booking_id}. Anything else I can help you with?"
            await params.llm.push_frame(TTSSpeakFrame(speak))
            await params.result_callback(
                {"ok": True, "booking_id": booking_id},
                properties=FunctionCallResultProperties(run_llm=False),
            )
        except Exception as e:  # noqa: BLE001
            logger.exception("submit_booking failed")
            await params.result_callback({"ok": False, "error": str(e)})

    llm.register_function("submit_booking", _submit_booking_handler)
    llm.register_function("remember", _remember_handler)

    # -------------------------------------------------------------------------
    # Processors + pipeline assembly
    # -------------------------------------------------------------------------
    faq_injector = FaqContextInjector(
        get_faq_retrieval_service(),
        context,
        tenant_id=ctx.tenant_id,
        property_id=ctx.property_id,
        top_k=5,
    )
    context_trimmer = ContextTrimmer(context, keep_recent=12)
    transcript_recorder = TranscriptRecorder(call_sid, caller_number, tenant_id=ctx.tenant_id)
    idle_handler = UserIdleHandler(idle_timeout=5.0, max_idle_count=3, hotel_name=ctx.property.name)

    async def _end_call_handler(params):  # type: ignore[no-untyped-def]
        # Speak a short sign-off, then flag the call for termination. The idle
        # handler pushes EndFrame on the next BotStoppedSpeakingFrame, so the
        # goodbye is heard in full. run_llm=False keeps the model from emitting
        # a competing goodbye (same rationale as submit_booking).
        await params.llm.push_frame(
            TTSSpeakFrame(f"Thanks for calling {ctx.property.name}. Take care — goodbye!")
        )
        idle_handler.request_end()
        await params.result_callback(
            {"ok": True}, properties=FunctionCallResultProperties(run_llm=False)
        )

    llm.register_function("end_call", _end_call_handler)

    pipeline = Pipeline(
        [
            transport.input(),
            stt,
            STTDebugLogger(),
            # Inject retrieved FAQ context BEFORE the user aggregator so the
            # LLMMessagesAppendFrame lands in the context before the LLM call.
            faq_injector,
            context_aggregator.user(),
            context_trimmer,
            llm,
            tts,
            # Placed after TTS to observe BotStarted/StoppedSpeakingFrame from TTS
            # and UserStartedSpeakingFrame flowing downstream from transport.input().
            idle_handler,
            transcript_recorder,
            transport.output(),
            context_aggregator.assistant(),
        ]
    )

    task = PipelineTask(
        pipeline,
        params=PipelineParams(
            audio_in_sample_rate=8000,
            audio_out_sample_rate=8000,
        ),
    )
    idle_handler.set_task(task)

    # -------------------------------------------------------------------------
    # Event handlers + run
    # -------------------------------------------------------------------------
    @transport.event_handler("on_client_connected")
    async def _greet(_transport, _client):  # type: ignore[no-untyped-def]
        await task.queue_frames(
            [
                TTSSpeakFrame(
                    f"Hi there, thanks so much for calling {ctx.property.name}! "
                    f"This is {persona.name} — I'd be happy to answer any questions "
                    "about the hotel, or help with your stay. How can I help you today?"
                )
            ]
        )

    @transport.event_handler("on_client_disconnected")
    async def _on_disconnect(_transport, _client):  # type: ignore[no-untyped-def]
        try:
            snapshot = memory_state["text"].strip() or serialize_caller_context(context.messages)
            await finalize_call(call_sid, snapshot, tenant_id=ctx.tenant_id)
        except Exception:  # noqa: BLE001
            logger.exception("Failed to finalize call on disconnect")

    runner = PipelineRunner()
    await runner.run(task)
