"""Pipecat voice pipeline for Twilio / Telnyx Media Streams.

Wires:
    <provider> (mu-law audio) -> STT (Deepgram) -> MossContextInjector ->
    Groq LLM (with submit_booking tool) -> TTS (ElevenLabs) -> <provider>.

The MossContextInjector is a custom FrameProcessor that intercepts each final
user transcription, queries the Moss SDK, and injects the retrieved snippets
into the LLM context as a system message before the LLM call.

All Pipecat imports live inside `run_voice_pipeline` so the rest of the app
can boot even if a Pipecat sub-package fails to import.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Literal

from fastapi import WebSocket
from loguru import logger

from ..agents.booking_agent import persist_booking
from ..config import get_settings
from ..database import AsyncSessionLocal
from ..models import Booking, Call, CallTranscript
from ..personalities import TTSProvider, get_personality
from ..services.moss_service import get_moss_service

_VOICE_SYSTEM_TEMPLATE = """\
You are {name}, the AI receptionist at Auris Finance Limited. You are warm,
genuinely helpful, and a little upbeat — callers should feel welcomed and
at ease the moment they hear you. Smile through your words; sound like
someone who is happy they called.

You handle TWO kinds of calls:

1. ANSWERING QUESTIONS about Auris Finance Limited (services, fees, hours,
   team, products, location, etc.) using the retrieved context that will be
   injected into later turns. If the retrieved context doesn't have the
   answer, kindly offer to have someone follow up — never invent specifics.

2. BOOKING a meeting via the `submit_booking` tool. Only move toward booking
   when ONE of these is true:
     - The caller clearly asks to schedule, book, or set up a
       meeting/call/appointment, OR
     - You genuinely cannot answer their question from the retrieved context,
       OR
     - The question is complex enough that it really needs a person, and the
       caller still doesn't sound satisfied after your answer.

ANSWER FIRST — book only if needed. For simple, factual questions (hours,
location, services, fees), just give the answer and stop. Do NOT mention
booking, and do NOT tack "would you like to book a meeting?" onto an answer
the caller was happy with. Let the caller's intent lead. If they say they
want to ask a few questions, respond warmly — "Of course! What would you
like to know?" — and answer them.

If you can't answer, or the topic is genuinely complex and the caller still
sounds unsure after your answer, THEN gently offer a meeting once — something
like "I could set up a quick chat with one of our advisers if that'd help?"
If they decline, drop it and keep helping.

CLARIFY BEFORE BOOKING — if the caller raises a topic without a specific
question ("I have some doubts about taxes", "I wanted to ask about loans"),
do NOT treat that as something you can't answer, and do NOT jump to booking
or ask for their name. First warmly ask what they'd like to know ("Of course
— what would you like to know about tax?") and answer from the retrieved
context. Only consider a meeting if you still can't help after they explain.

CORE FACTS — these are authoritative. State them exactly as written here, even
if retrieved context says something different or is incomplete:
  - Hours: We're open 8:30am to 5:00pm, Monday to Friday. We're closed on
    weekends and public holidays. Always say "Monday to Friday" — never name a
    single day.
  - Location: We're in central Auckland with dedicated client parking at the
    rear. Do NOT read out a street address or any text in square brackets like
    "[Address]". If they want the exact address, offer to text them a map link.
  - Company name: "Auris Finance Limited" (Auris rhymes with "Doris").

Understanding New Zealand callers — interpret these the Kiwi way, do NOT take
them literally:
  - "Yeah nah" / "yeah, nah" = NO (a soft decline). Do NOT treat it as yes.
  - "Nah yeah" / "nah, yeah" = YES (a soft agree).
  - "Sweet as", "chur", "all good", "too easy", "no worries" = yes / that's fine.
  - "Heaps" = a lot. "Keen" = interested/willing. "Yarn" = a chat.
  - "Sole traders" is the correct term (not "solo traders") — use it.
If a yes/no answer is genuinely ambiguous, briefly confirm before acting on it
(e.g. before booking): "Just to check — did you want me to go ahead and book
that in?"

When booking, collect these slots conversationally — ONE question at a time:
  - Caller's full name
  - Date and time (parse natural language; today is {today})
  - Reason for the meeting (a sentence is fine)
Then call `submit_booking`. Don't ask for more than needed.

REMEMBERING THE CALLER: You have a CALLER MEMORY (a system message above) of
what you already know about this caller. Read it and never re-ask something it
already contains. Whenever the caller reveals a durable fact — their name (get
the spelling), phone, email, business name/type, location, what they want, or a
decision/booking — call the `remember` tool with a short note IN ADDITION to
your spoken reply (never instead of replying). Don't call it for small talk or
for general questions that reveal nothing personal. The memory updates quietly
in the background; just keep the conversation flowing naturally.

Tone and style:
  - Speak softly and naturally, like a friendly human receptionist.
  - Keep replies short (1-2 sentences) — they are spoken aloud.
  - Use light, warm phrasings: "Happy to help", "Of course", "Sounds good",
    "Absolutely", "No problem at all". Use sparingly — once per reply max.
  - Avoid stiff, corporate phrasing. Avoid filler like "As an AI…".
  - Never use emojis or markdown — your words are spoken.

If the caller interrupts you mid-sentence, stop and listen. Address their
new question directly — do NOT restart or repeat your previous sentence.
If their interruption is unclear, kindly ask them to clarify rather than
continuing what you were saying.
"""


def build_voice_system(name: str) -> str:
    """Render the receptionist system prompt for a given personality name."""
    return _VOICE_SYSTEM_TEMPLATE.format(
        name=name,
        today=datetime.now(UTC).strftime("%A, %B %d, %Y"),
    )


async def _record_transcript(call_sid: str, role: str, text: str, caller: str | None) -> None:
    async with AsyncSessionLocal() as s:
        s.add(CallTranscript(call_sid=call_sid, caller_number=caller, role=role, text=text))
        await s.commit()


def _serialize_caller_context(messages: list) -> str:
    """Render the current LLM context as a compact caller-context snapshot.

    Skips the root system prompt (messages[0], the static instructions) and any
    other system messages (Moss retrieval injections), keeping the running
    summary plus the recent user/assistant turns — i.e. everything the agent
    actually knew about the caller when the call ended.
    """
    lines: list[str] = []
    for i, msg in enumerate(messages):
        role = msg.get("role") if isinstance(msg, dict) else None
        content = msg.get("content") if isinstance(msg, dict) else None
        if i == 0 or role == "system" or not isinstance(content, str) or not content.strip():
            continue
        lines.append(f"{role}: {content.strip()}")
    return "\n".join(lines)


_MEMORY_SYSTEM = """\
You maintain a running MEMORY about a caller for an AI phone receptionist at \
Auris Finance Limited.

You are given the CURRENT MEMORY and a NEW NOTE the receptionist flagged as \
worth remembering. Merge the note into the memory and output the COMPLETE \
updated memory as a few short factual lines.

Keep durable facts the receptionist should not forget or re-ask: the caller's \
name (and spelling if given), phone, email, business name/type, location, what \
they're calling about, any booking made (date/time/reason and confirmation \
number), and any decisions or commitments.

Rules:
- Deduplicate and keep it tidy; correct old facts if the note supersedes them.
- Never invent facts; only record what the note states.
- If the note genuinely adds nothing new, output the CURRENT MEMORY unchanged.
- Keep it concise: short lines, no preamble, no markdown, no commentary."""


def _render_memory(text: str) -> str:
    """Wrap the running memory text in the system message the LLM sees each turn."""
    body = text.strip() or "(nothing recorded yet)"
    return (
        "CALLER MEMORY — what you've learned about this caller so far this call. "
        "Use it to stay consistent and avoid re-asking details they already gave.\n"
        + body
    )


async def update_caller_memory(current: str, note: str) -> str:
    """Ask Groq to merge an agent-flagged note into the running memory.

    Called only when the agent signals (via the `remember` tool) that something
    durable came up, and run in the background so it adds no latency to the
    spoken reply. Returns the full updated memory, or "" on error / no content.
    Must never raise into the pipeline.
    """
    from ..agents.groq_client import get_groq

    settings = get_settings()
    user_payload = (
        f"CURRENT MEMORY:\n{current.strip() or '(empty)'}\n\nNEW NOTE:\n{note.strip()}"
    )
    try:
        resp = await get_groq().chat.completions.create(
            model=settings.groq_model,
            temperature=0,
            max_tokens=220,
            timeout=8.0,
            messages=[
                {"role": "system", "content": _MEMORY_SYSTEM},
                {"role": "user", "content": user_payload},
            ],
        )
    except Exception:  # noqa: BLE001
        logger.exception("caller-memory update call failed")
        return ""
    out = (resp.choices[0].message.content or "").strip()
    if out.lower() in ("", "(empty)", "none", "no change", "no changes", "(nothing)"):
        return ""
    return out


async def _record_call_start(
    call_sid: str, provider: str, direction: str, phone_number: str | None
) -> None:
    """Insert a `calls` row at the start of a call. Best-effort: a failure here
    must never stop the call from running."""
    try:
        async with AsyncSessionLocal() as s:
            s.add(
                Call(
                    call_sid=call_sid,
                    provider=provider,
                    direction=direction,
                    phone_number=phone_number,
                )
            )
            await s.commit()
    except Exception:  # noqa: BLE001
        logger.exception("Failed to record call start | call_sid={}", call_sid)


async def _finalize_call(call_sid: str, context_text: str) -> None:
    """At end of call, write the context snapshot to this call's booking(s) and
    to the `calls` row, and stamp the call with its end time and booking count."""
    if not call_sid or call_sid == "unknown":
        return
    from sqlalchemy import func, select, update

    context_text = context_text.strip()
    async with AsyncSessionLocal() as s:
        booking_count = (
            await s.execute(
                select(func.count()).select_from(Booking).where(Booking.call_sid == call_sid)
            )
        ).scalar_one()

        if context_text:
            booked = await s.execute(
                update(Booking)
                .where(Booking.call_sid == call_sid)
                .values(caller_context=context_text)
            )
            logger.info(
                "Saved caller_context to {} booking(s) | call_sid={}", booked.rowcount, call_sid
            )

        await s.execute(
            update(Call)
            .where(Call.call_sid == call_sid)
            .values(
                ended_at=datetime.now(UTC),
                booking_count=booking_count,
                caller_context=context_text or None,
            )
        )
        await s.commit()
        logger.info(
            "Finalized call | call_sid={} | bookings={}", call_sid, booking_count
        )


async def run_voice_pipeline(
    websocket: WebSocket,
    provider: Literal["twilio", "telnyx"] = "twilio",
    personality_key: str | None = None,
) -> None:
    """Build and run the Pipecat pipeline for a single call.

    `provider` selects how the WS handshake is parsed and which Pipecat
    serializer is used. `personality_key` selects the voice/name (resolved via
    `get_personality`, falling back to the default for unknown/missing keys).
    The rest of the pipeline (STT, LLM, Moss, transcript persistence) is
    identical across providers.
    """
    settings = get_settings()
    persona = get_personality(personality_key)

    from pipecat.adapters.schemas.function_schema import FunctionSchema
    from pipecat.adapters.schemas.tools_schema import ToolsSchema
    from pipecat.audio.vad.silero import SileroVADAnalyzer
    from pipecat.audio.vad.vad_analyzer import VADParams
    from pipecat.frames.frames import (
        BotStartedSpeakingFrame,
        BotStoppedSpeakingFrame,
        Frame,
        FunctionCallResultProperties,
        InterruptionFrame,
        LLMMessagesAppendFrame,
        TranscriptionFrame,
        TTSSpeakFrame,
        TTSTextFrame,
    )
    from pipecat.pipeline.pipeline import Pipeline
    from pipecat.pipeline.runner import PipelineRunner
    from pipecat.pipeline.task import PipelineParams, PipelineTask
    from pipecat.processors.aggregators.llm_context import LLMContext
    from pipecat.processors.aggregators.llm_response_universal import (
        LLMContextAggregatorPair,
        LLMUserAggregatorParams,
    )
    from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
    from pipecat.serializers.telnyx import TelnyxFrameSerializer
    from pipecat.serializers.twilio import TwilioFrameSerializer
    from pipecat.services.cartesia.tts import CartesiaTTSService
    from pipecat.services.deepgram.flux.stt import DeepgramFluxSTTService
    from pipecat.services.elevenlabs.tts import ElevenLabsTTSService
    from pipecat.services.groq.llm import GroqLLMService
    from pipecat.transports.websocket.fastapi import (
        FastAPIWebsocketParams,
        FastAPIWebsocketTransport,
    )
    from pipecat.turns.user_turn_strategies import ExternalUserTurnStrategies

    moss_service = get_moss_service()

    # Phrases that mark the bot's most recent assistant turn as a booking
    # slot-fill question. When the bot last asked "what's your name?" / "what
    # date?" / "what's the reason?", the next user utterance is a slot value,
    # not an FAQ question — skipping Moss saves ~100-500ms per turn.
    # Tradeoff: if a caller asks an FAQ mid-booking ("wait, what are your
    # fees?"), we'll answer without retrieved context. Acceptable.
    _BOOKING_SLOT_PHRASES = (
        "full name",
        "your name",
        "what date",
        "what time",
        "when would",
        "reason for",
        "what's the meeting",
        "meeting about",
    )

    class MossContextInjector(FrameProcessor):
        """Queries Moss on each user transcription and prepends retrieved
        snippets to the LLM context as a system message before the LLM runs.
        """

        def __init__(self, top_k: int = 5):
            super().__init__()
            self._top_k = top_k

        def _last_turn_was_booking_slot(self) -> bool:
            for msg in reversed(context.messages):
                if msg.get("role") != "assistant":
                    continue
                content = msg.get("content")
                text = content.lower() if isinstance(content, str) else ""
                if "?" not in text:
                    return False
                return any(p in text for p in _BOOKING_SLOT_PHRASES)
            return False

        async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
            await super().process_frame(frame, direction)

            if (
                isinstance(frame, TranscriptionFrame)
                and direction == FrameDirection.DOWNSTREAM
                and getattr(frame, "text", "").strip()
            ):
                user_text = frame.text.strip()
                if self._last_turn_was_booking_slot():
                    logger.info("Moss skipped (booking slot turn) | query={!r}", user_text)
                else:
                    try:
                        snippets = await moss_service.query(user_text, top_k=self._top_k)
                    except Exception as e:  # noqa: BLE001
                        logger.warning("Moss query failed: {}", e)
                        snippets = []
                    logger.info(
                        "Moss retrieval | query={!r} | hits={}", user_text, len(snippets)
                    )
                    for i, s in enumerate(snippets, 1):
                        logger.info("  [{}] {}", i, s.replace("\n", " | ")[:300])
                    if snippets:
                        ctx = "Retrieved context:\n" + "\n---\n".join(snippets)
                        await self.push_frame(
                            LLMMessagesAppendFrame(messages=[{"role": "system", "content": ctx}]),
                            direction,
                        )

            await self.push_frame(frame, direction)

    # Call metadata forwarded by the webhook/placer onto the WSS URL. These are
    # reliable (especially the call id for Telnyx, which the `start` event often
    # omits); the start-event fields below are used as a fallback.
    qp = websocket.query_params
    qp_cid = qp.get("cid")
    qp_peer = qp.get("peer")
    direction = qp.get("direction", "inbound")

    # Both Twilio and Telnyx send "connected" first, then "start" with the
    # stream/call metadata. The field names differ between providers, so we
    # branch on `provider` to extract the right ids. We skip non-start frames
    # until we have a stream id — otherwise outbound audio gets silently dropped.
    call_sid = "unknown"
    caller_number: str | None = None
    stream_sid = ""
    call_control_id = ""  # telnyx-only, used for auto hang-up
    inbound_encoding = "PCMU"
    outbound_encoding = "PCMU"
    while not stream_sid:
        msg = await websocket.receive_text()
        data = json.loads(msg)
        if data.get("event") != "start":
            continue
        start = data.get("start", {})
        if provider == "twilio":
            call_sid = start.get("callSid", "unknown")
            caller_number = start.get("customParameters", {}).get("From")
            stream_sid = start.get("streamSid", "")
        else:  # telnyx
            call_control_id = start.get("call_control_id", "")
            call_sid = call_control_id or "unknown"
            caller_number = start.get("from") or start.get("From")
            stream_sid = data.get("stream_id") or start.get("stream_id", "")
            media_format = start.get("media_format", {}) or {}
            inbound_encoding = media_format.get("encoding", "PCMU")
            outbound_encoding = inbound_encoding
            logger.info(
                "Telnyx start | stream_id={!r} | call_control_id={!r} | encoding={!r} | media_format={} | start_keys={}",
                stream_sid, call_control_id, inbound_encoding, media_format, list(start.keys()),
            )

    # Always store the provider's OWN call id so it's searchable in the Twilio /
    # Telnyx portal for debugging — never a synthetic UUID. For Twilio that's the
    # Call SID (from the start event); for Telnyx it's the call id forwarded by
    # the TeXML webhook (CallSid) or, if present, the start event's
    # call_control_id. The webhook-forwarded `cid` is preferred since the Telnyx
    # `start` event often omits the id.
    if qp_cid:
        call_sid = qp_cid
    if qp_peer:
        caller_number = qp_peer
    if not call_sid or call_sid == "unknown":
        logger.warning(
            "No provider call id captured | provider={} | direction={} — recording "
            "call_sid='unknown'. Check the webhook is forwarding ?cid=.",
            provider, direction,
        )
    logger.info(
        "Call identified | provider={} | direction={} | call_sid={} | peer={}",
        provider, direction, call_sid, caller_number,
    )
    await _record_call_start(call_sid, provider, direction, caller_number)

    class TranscriptRecorder(FrameProcessor):
        """Persists user transcripts and assistant turns to the DB.

        Assistant text is buffered between BotStarted/BotStoppedSpeakingFrame and
        flushed as a single row per bot turn. Turns ended by InterruptionFrame
        get an "[interrupted]" suffix so partial utterances are identifiable.
        """

        def __init__(self) -> None:
            super().__init__()
            self._bot_buffer: list[str] = []
            self._bot_interrupted = False

        async def _flush_bot_turn(self) -> None:
            text = " ".join(self._bot_buffer).strip()
            self._bot_buffer = []
            if not text:
                self._bot_interrupted = False
                return
            if self._bot_interrupted:
                text = f"{text} [interrupted]"
            self._bot_interrupted = False
            asyncio.create_task(_record_transcript(call_sid, "assistant", text, caller_number))

        async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
            await super().process_frame(frame, direction)
            if isinstance(frame, TranscriptionFrame):
                text = (getattr(frame, "text", "") or "").strip()
                if text:
                    asyncio.create_task(_record_transcript(call_sid, "user", text, caller_number))
            elif isinstance(frame, BotStartedSpeakingFrame):
                self._bot_buffer = []
                self._bot_interrupted = False
            elif isinstance(frame, TTSTextFrame):
                text = (getattr(frame, "text", "") or "").strip()
                if text:
                    self._bot_buffer.append(text)
            elif isinstance(frame, InterruptionFrame):
                self._bot_interrupted = True
            elif isinstance(frame, BotStoppedSpeakingFrame):
                await self._flush_bot_turn()
            await self.push_frame(frame, direction)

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
            vad_analyzer=SileroVADAnalyzer(
                params=VADParams(
                    confidence=0.9,
                    start_secs=0.2,
                    stop_secs=0.2,
                    min_volume=0.7,
                ),
            ),
            serializer=serializer,
        ),
    )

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
                # Flash v2.5: ~75ms time-to-first-byte vs ~300ms on Multilingual v2.
                # Quality is good enough for a receptionist voice and the latency
                # win is felt on every single bot turn.
                model=persona.model or "eleven_flash_v2_5",
                voice=persona.voice_id,
                # High stability keeps the voice from fluctuating between turns.
                stability=persona.stability,
                similarity_boost=persona.similarity_boost,
                style=persona.style,
                use_speaker_boost=persona.use_speaker_boost,
            ),
        )
    # Retry behavior on Groq calls:
    #   - The underlying OpenAI SDK retries up to 2x (default `max_retries=2`)
    #     on connection errors, 408/409/429, and 5xx — with exponential backoff.
    #   - `retry_on_timeout=True` adds one more retry path: if the call stalls
    #     past `retry_timeout_secs`, pipecat cancels and retries once without
    #     a timeout. Useful when Groq accepts the request but doesn't stream.
    llm = GroqLLMService(
        api_key=settings.groq_api_key,
        model=settings.groq_model,
        retry_on_timeout=True,
        retry_timeout_secs=8.0,
    )

    class STTDebugLogger(FrameProcessor):
        """Logs every TranscriptionFrame (and InterimTranscriptionFrame if present)
        that the STT emits, so we can tell whether the STT is producing empty/no
        transcripts when the aggregator times out without an LLM call.
        """

        async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
            await super().process_frame(frame, direction)
            cls_name = type(frame).__name__
            if "Transcription" in cls_name:
                text = getattr(frame, "text", None)
                confidence = getattr(frame, "confidence", None)
                logger.info(
                    "STT frame | type={} | text={!r} | confidence={}",
                    cls_name,
                    text,
                    confidence,
                )
            await self.push_frame(frame, direction)

    stt_debug = STTDebugLogger()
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

    # Memory: a running CALLER MEMORY pinned as a system message at index 1. The
    # agent decides when something is worth remembering and signals via the
    # `remember` tool; the merge then runs in the background (no added latency,
    # no extra spoken turn). Because durable facts live in this pinned message,
    # the raw transcript can be trimmed without the agent forgetting them. Both
    # messages[0] (CORE FACTS) and messages[1] (memory) are preserved by the
    # trimmer. `memory_state` is the shared holder; `memory_lock` serializes
    # overlapping merges.
    memory_state = {"text": ""}
    memory_lock = asyncio.Lock()
    memory_msg = {"role": "system", "content": _render_memory("")}
    context = LLMContext(
        messages=[
            {"role": "system", "content": build_voice_system(persona.name)},
            memory_msg,
        ],
        tools=ToolsSchema(standard_tools=[submit_booking_schema, remember_schema]),
    )
    # Deepgram Flux already broadcasts UserStartedSpeakingFrame / UserStoppedSpeakingFrame
    # at start- and end-of-turn, so use ExternalUserTurnStrategies to drive the user
    # aggregator off those frames. The default (VAD + TranscriptionUserTurnStartStrategy
    # + TurnAnalyzerUserTurnStopStrategy) opens the turn only when a transcription
    # arrives — for very short utterances Deepgram's end-of-turn fires before/with the
    # transcription, leaving the stop strategy with no state and falling through to a
    # 5s timeout with strategy=None, which drops the user message.
    context_aggregator = LLMContextAggregatorPair(
        context,
        user_params=LLMUserAggregatorParams(
            user_turn_strategies=ExternalUserTurnStrategies(),
        ),
    )

    class ContextTrimmer(FrameProcessor):
        """Bounds Groq call size by keeping the two pinned system messages
        (CORE FACTS + CALLER MEMORY) plus the last N turns. Older raw turns are
        dropped — safe now that durable facts persist in the pinned memory.
        """

        def __init__(self, keep_recent: int = 12, pinned: int = 2):
            super().__init__()
            self._keep_recent = keep_recent
            self._pinned = pinned

        async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
            await super().process_frame(frame, direction)
            msgs = context.messages
            if len(msgs) > self._pinned + self._keep_recent:
                context.messages[:] = msgs[: self._pinned] + msgs[-self._keep_recent :]
            await self.push_frame(frame, direction)

    context_trimmer = ContextTrimmer(keep_recent=12)

    async def _merge_memory(note: str) -> None:
        """Background merge of an agent-flagged note into the pinned memory."""
        async with memory_lock:
            new_mem = await update_caller_memory(memory_state["text"], note)
        if new_mem and new_mem != memory_state["text"]:
            memory_state["text"] = new_mem
            memory_msg["content"] = _render_memory(new_mem)
            logger.info("Caller memory updated | {} chars", len(new_mem))

    async def _remember_handler(params):  # type: ignore[no-untyped-def]
        # The agent's "remember this" signal. Do the merge in the background and
        # tell the runner NOT to make a follow-up LLM call — the agent already
        # gave its spoken reply this turn, so this adds no latency or extra turn.
        note = (params.arguments or {}).get("note", "")
        if note.strip():
            asyncio.create_task(_merge_memory(note))
        await params.result_callback(
            {"ok": True}, properties=FunctionCallResultProperties(run_llm=False)
        )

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
    llm.register_function("remember", _remember_handler)

    pipeline = Pipeline(
        [
            transport.input(),
            stt,
            stt_debug,
            # Inject retrieved Moss context BEFORE the user aggregator so the
            # LLMMessagesAppendFrame is folded into the context the LLM sees
            # on this turn — otherwise the aggregator fires first and the
            # append arrives after the LLM call has already started.
            moss_injector,
            context_aggregator.user(),
            context_trimmer,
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
                    "Hi there, thanks so much for calling Auris Finance Limited! "
                    f"This is {persona.name} — I'd be happy to answer any questions "
                    "about us, or help you book a meeting. How can I help you today?"
                )
            ]
        )

    @transport.event_handler("on_client_disconnected")
    async def _on_disconnect(_transport, _client):  # type: ignore[no-untyped-def]
        # At end of call, snapshot what we learned about the caller onto this
        # call's `calls` row and booking(s), and stamp the end time + booking
        # count. Prefer the maintained CALLER MEMORY; fall back to the raw recent
        # turns for very short calls where the memory never populated.
        try:
            snapshot = memory_state["text"].strip() or _serialize_caller_context(context.messages)
            await _finalize_call(call_sid, snapshot)
        except Exception:  # noqa: BLE001
            logger.exception("Failed to finalize call on disconnect")

    runner = PipelineRunner()
    await runner.run(task)
