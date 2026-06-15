"""Custom Pipecat FrameProcessor subclasses for the Auris voice pipeline."""

from __future__ import annotations

import asyncio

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

from .call_persistence import record_transcript


class MossContextInjector(FrameProcessor):
    """Queries Moss on each user transcription and prepends retrieved snippets
    to the LLM context as a system message before the LLM runs.

    Skips Moss when the bot's last turn was a booking slot-fill question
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

    def __init__(self, moss_service, context: LLMContext, top_k: int = 5) -> None:
        super().__init__()
        self._moss_service = moss_service
        self._context = context
        self._top_k = top_k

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
                logger.info("Moss skipped (booking slot turn) | query={!r}", user_text)
            else:
                try:
                    snippets = await self._moss_service.query(user_text, top_k=self._top_k)
                except Exception as e:  # noqa: BLE001
                    logger.warning("Moss query failed: {}", e)
                    snippets = []
                logger.info("Moss retrieval | query={!r} | hits={}", user_text, len(snippets))
                for i, s in enumerate(snippets, 1):
                    logger.info("  [{}] {}", i, s.replace("\n", " | ")[:300])
                if snippets:
                    ctx = "Retrieved context:\n" + "\n---\n".join(snippets)
                    await self.push_frame(
                        LLMMessagesAppendFrame(messages=[{"role": "system", "content": ctx}]),
                        direction,
                    )

        await self.push_frame(frame, direction)


class STTDebugLogger(FrameProcessor):
    """Logs every TranscriptionFrame the STT emits for debugging empty/missing transcripts."""

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if "Transcription" in type(frame).__name__:
            logger.info(
                "STT frame | type={} | text={!r} | confidence={}",
                type(frame).__name__,
                getattr(frame, "text", None),
                getattr(frame, "confidence", None),
            )
        await self.push_frame(frame, direction)


class TranscriptRecorder(FrameProcessor):
    """Persists user transcripts and assistant turns to the DB.

    Assistant text is buffered between BotStarted/BotStoppedSpeakingFrame and
    flushed as a single row per bot turn. Turns ended by InterruptionFrame get
    an "[interrupted]" suffix so partial utterances are identifiable.
    """

    def __init__(self, call_sid: str, caller_number: str | None) -> None:
        super().__init__()
        self._call_sid = call_sid
        self._caller_number = caller_number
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
            record_transcript(self._call_sid, "assistant", text, self._caller_number)
        )

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame):
            text = (getattr(frame, "text", "") or "").strip()
            if text:
                asyncio.create_task(
                    record_transcript(self._call_sid, "user", text, self._caller_number)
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
            self._context.messages[:] = msgs[: self._pinned] + msgs[-self._keep_recent :]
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
    _GOODBYE = (
        "Thank you so much for calling Auris Finance Limited. "
        "It was great chatting with you — have a wonderful day, goodbye!"
    )

    def __init__(self, idle_timeout: float = 5.0, max_idle_count: int = 3) -> None:
        super().__init__()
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
            await self._task.queue_frames([TTSSpeakFrame(self._GOODBYE)])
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
