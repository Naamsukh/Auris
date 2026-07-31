"""Custom Pipecat FrameProcessor subclasses for the Auris voice pipeline."""

from __future__ import annotations

import asyncio
import uuid

from loguru import logger
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    EndFrame,
    Frame,
    InterruptionFrame,
    LLMMessagesAppendFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
    TTSTextFrame,
    UserStartedSpeakingFrame,
)
from pipecat.pipeline.task import PipelineTask
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from ..logging_utils import summarize_text
from .call_persistence import record_transcript

# Header prefix that marks an injected "retrieved context" system message.
# Used both to render the block and to identify/prune older blocks so they don't
# accumulate in the LLM context.
RETRIEVED_PREFIX = "Retrieved context:"


class FaqContextInjector(FrameProcessor):
    """Queries the FAQ retrieval service (Postgres + pgvector) on each user
    transcription and prepends retrieved snippets to the LLM context as a system
    message before the LLM runs.

    Skips retrieval when the bot's last turn was a booking slot-fill question
    (name / date / reason), saving ~100-500ms per booking turn.
    """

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

    def __init__(
        self,
        retrieval_service,
        context: LLMContext,
        *,
        tenant_id: uuid.UUID,
        property_id: uuid.UUID,
        top_k: int = 5,
        keep_last: int = 2,
    ) -> None:
        super().__init__()
        self._retrieval_service = retrieval_service
        self._context = context
        # Retrieval is scoped to the hotel the caller actually reached: without
        # this, one hotel's answers would be read out to another's guests.
        self._tenant_id = tenant_id
        self._property_id = property_id
        self._top_k = top_k
        self._keep_last = keep_last

    def _prune_old_retrieved(self) -> None:
        """Drop stale retrieved-context system blocks, leaving room for the new
        one so at most `keep_last` survive.

        Without this, a fresh block is appended every user turn and never
        removed — they crowd out real dialogue in the trim window and confuse
        the model with unrelated context. Matches by the `RETRIEVED_PREFIX`
        header, which never collides with the pinned prompt / CALLER MEMORY
        system messages.
        """
        existing = [
            i
            for i, m in enumerate(self._context.messages)
            if m.get("role") == "system"
            and isinstance(m.get("content"), str)
            and m["content"].startswith(RETRIEVED_PREFIX)
        ]
        # Keep at most (keep_last - 1) so the about-to-be-appended block makes keep_last.
        for i in reversed(existing[: -(self._keep_last - 1) or None]):
            del self._context.messages[i]

    def _last_turn_was_booking_slot(self) -> bool:
        for msg in reversed(self._context.messages):
            if msg.get("role") != "assistant":
                continue
            content = msg.get("content")
            text = content.lower() if isinstance(content, str) else ""
            if "?" not in text:
                return False
            return any(p in text for p in self._BOOKING_SLOT_PHRASES)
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
                logger.info(
                    "FAQ retrieval skipped (booking slot turn) | query={}",
                    summarize_text(user_text),
                )
            else:
                try:
                    snippets = await self._retrieval_service.query(
                        user_text,
                        tenant_id=self._tenant_id,
                        property_id=self._property_id,
                        top_k=self._top_k,
                    )
                except Exception as e:  # noqa: BLE001
                    logger.warning("FAQ retrieval query failed: {}", e)
                    snippets = []
                logger.info(
                    "FAQ retrieval | query={} | hits={}",
                    summarize_text(user_text),
                    len(snippets),
                )
                for i, snippet in enumerate(snippets, 1):
                    # Retrieved answers are the hotel's own content — useful when
                    # debugging retrieval, not something routine logs should retain.
                    logger.debug("  [{}] {}", i, snippet.replace("\n", " | ")[:300])
                if snippets:
                    self._prune_old_retrieved()
                    ctx = RETRIEVED_PREFIX + "\n" + "\n---\n".join(snippets)
                    await self.push_frame(
                        LLMMessagesAppendFrame(messages=[{"role": "system", "content": ctx}]),
                        direction,
                    )

        await self.push_frame(frame, direction)


class STTDebugLogger(FrameProcessor):
    """Logs the shape of every TranscriptionFrame, for debugging empty transcripts.

    Reports length rather than content: the point is to see whether the STT
    produced anything, and quoting a guest's words into the logs to answer that
    would put every conversation in a place logs get shipped and retained.
    """

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if "Transcription" in type(frame).__name__:
            logger.info(
                "STT frame | type={} | text={} | confidence={}",
                type(frame).__name__,
                summarize_text(getattr(frame, "text", None)),
                getattr(frame, "confidence", None),
            )
        await self.push_frame(frame, direction)


class TranscriptRecorder(FrameProcessor):
    """Persists user transcripts and assistant turns to the DB.

    Assistant text is buffered between BotStarted/BotStoppedSpeakingFrame and
    flushed as a single row per bot turn. Turns ended by InterruptionFrame get
    an "[interrupted]" suffix so partial utterances are identifiable.
    """

    def __init__(self, call_sid: str, caller_number: str | None, *, tenant_id: uuid.UUID) -> None:
        super().__init__()
        self._call_sid = call_sid
        self._caller_number = caller_number
        self._tenant_id = tenant_id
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
        asyncio.create_task(
            record_transcript(
                self._call_sid,
                "assistant",
                text,
                self._caller_number,
                tenant_id=self._tenant_id,
            )
        )

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame):
            text = (getattr(frame, "text", "") or "").strip()
            if text:
                asyncio.create_task(
                    record_transcript(
                        self._call_sid,
                        "user",
                        text,
                        self._caller_number,
                        tenant_id=self._tenant_id,
                    )
                )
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


class ContextTrimmer(FrameProcessor):
    """Bounds Groq call size by keeping the two pinned system messages
    (CORE FACTS + CALLER MEMORY) plus the last N turns. Older raw turns are
    dropped — safe because durable facts persist in the pinned memory message.
    """

    def __init__(self, context: LLMContext, keep_recent: int = 12, pinned: int = 2) -> None:
        super().__init__()
        self._context = context
        self._keep_recent = keep_recent
        self._pinned = pinned

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        msgs = self._context.messages
        if len(msgs) > self._pinned + self._keep_recent:
            start = len(msgs) - self._keep_recent
            # Don't cut between an assistant tool_calls message and its tool
            # result(s): that leaves an orphaned `tool` message, which Groq
            # rejects with a 400 → no completion → a silent turn (seen during
            # booking, the only time tool messages exist). Walk the window start
            # back onto the assistant message that owns the tool result.
            while start > self._pinned and msgs[start].get("role") == "tool":
                start -= 1
            self._context.messages[:] = msgs[: self._pinned] + msgs[start:]
        await self.push_frame(frame, direction)


class UserIdleHandler(FrameProcessor):
    """Detects sustained user silence after each bot turn and either re-prompts
    or ends the call.

    Lifecycle per bot turn:
      - BotStoppedSpeakingFrame  → start idle_timeout timer
      - UserStartedSpeakingFrame → reset idle_count, cancel timer
      - BotStartedSpeakingFrame  → cancel timer (bot is filling silence)
      - timer fires (idle 1)     → prompt "I'm still here…"
      - timer fires (idle 2)     → prompt "Are you still there?"
      - timer fires (idle 3)     → goodbye message, then EndFrame on next BotStopped

    Call `set_task(task)` after the PipelineTask is created so the handler can
    inject TTSSpeakFrames back through TTS via the task queue.
    """

    _PROMPTS = (
        "I'm still here — is there anything else I can help you with?",
        "Just checking — are you still there?",
    )
    _GOODBYE_TEMPLATE = (
        "Thank you so much for calling {hotel_name}. "
        "It was great chatting with you — have a wonderful day, goodbye!"
    )

    def __init__(
        self, idle_timeout: float = 5.0, max_idle_count: int = 3, *, hotel_name: str = "us"
    ) -> None:
        super().__init__()
        self._goodbye = self._GOODBYE_TEMPLATE.format(hotel_name=hotel_name)
        self._idle_timeout = idle_timeout
        self._max_idle_count = max_idle_count
        self._idle_count = 0
        self._idle_task: asyncio.Task | None = None
        self._bot_speaking = False
        self._ending = False
        self._task: PipelineTask | None = None

    def set_task(self, task: PipelineTask) -> None:
        self._task = task

    def request_end(self) -> None:
        """Mark the call for termination after the current bot turn finishes.

        Called by the `end_call` tool when the caller asks to hang up. The
        EndFrame is pushed on the next BotStoppedSpeakingFrame so the sign-off
        TTS is heard in full. Cancels any pending idle re-prompt.
        """
        logger.info("End call requested — will hang up after bot finishes speaking")
        self._ending = True
        self._cancel_idle_timer()

    def _cancel_idle_timer(self) -> None:
        if self._idle_task and not self._idle_task.done():
            self._idle_task.cancel()
        self._idle_task = None

    def _schedule_idle_check(self) -> None:
        self._cancel_idle_timer()
        self._idle_task = asyncio.create_task(self._idle_fired())

    async def _idle_fired(self) -> None:
        try:
            await asyncio.sleep(self._idle_timeout)
        except asyncio.CancelledError:
            return
        self._idle_task = None
        self._idle_count += 1
        logger.info(
            "User idle #{} | timeout={}s | ending={}",
            self._idle_count,
            self._idle_timeout,
            self._idle_count >= self._max_idle_count,
        )
        if self._task is None:
            return
        if self._idle_count >= self._max_idle_count:
            self._ending = True
            await self._task.queue_frames([TTSSpeakFrame(self._goodbye)])
        else:
            prompt = self._PROMPTS[self._idle_count - 1]
            await self._task.queue_frames([TTSSpeakFrame(prompt)])
        # Timer restarts on the next BotStoppedSpeakingFrame

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)

        if isinstance(frame, UserStartedSpeakingFrame):
            if self._idle_count > 0:
                logger.info("User spoke — idle counter reset (was {})", self._idle_count)
            self._idle_count = 0
            self._cancel_idle_timer()
        elif isinstance(frame, BotStartedSpeakingFrame):
            self._bot_speaking = True
            self._cancel_idle_timer()
        elif isinstance(frame, BotStoppedSpeakingFrame):
            self._bot_speaking = False
            await self.push_frame(frame, direction)
            if self._ending:
                await self.push_frame(EndFrame())
            else:
                self._schedule_idle_check()
            return  # frame already pushed above

        await self.push_frame(frame, direction)
