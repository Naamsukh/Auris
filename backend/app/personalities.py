"""Selectable voice personalities for the agent.

Each personality maps a display name to a TTS provider and voice ID. Voice IDs
live here (not in `.env`) so adding/retuning a voice is a code change reviewed
alongside the prompt. The ElevenLabs tuning fields are ignored for Cartesia
personalities. `get_personality` is the single lookup used by the pipeline and
falls back to the default (Grace) for unknown or missing keys — inbound calls,
which have no UI selector, rely on that fallback.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class TTSProvider(StrEnum):
    ELEVENLABS = "elevenlabs"
    CARTESIA = "cartesia"


@dataclass(frozen=True)
class Personality:
    key: str
    name: str
    provider: TTSProvider
    voice_id: str
    # ElevenLabs-only tuning (ignored for Cartesia). These mirror ElevenLabs'
    # own canonical defaults — style=0.0 avoids per-generation prosody jitter
    # (and has little effect on Flash anyway), stability=0.5 is what the model
    # is tuned for. Don't push stability higher; on Flash it adds artifacts.
    stability: float = 0.5
    similarity_boost: float = 0.75
    style: float = 0.0
    use_speaker_boost: bool = True
    # None -> provider default model (eleven_flash_v2_5 / sonic-3).
    model: str | None = None


PERSONALITIES: dict[str, Personality] = {
    "jeena": Personality(
        key="jeena",
        name="Jeena",
        provider=TTSProvider.ELEVENLABS,
        voice_id="7ceZgj78jCCeAW93ItNk",
    ),
    "kylee": Personality(
        key="kylee",
        name="Kylee",
        provider=TTSProvider.ELEVENLABS,
        voice_id="7R9vnLAE0ZSpY0xWp0mv",
    ),
    "grace": Personality(
        key="grace",
        name="Grace",
        provider=TTSProvider.CARTESIA,
        voice_id="a4a16c5e-5902-4732-b9b6-2a48efd2e11b",
    ),
    "maia": Personality(
        key="maia",
        name="Maia",
        provider=TTSProvider.CARTESIA,
        voice_id="5a033900-2ed6-4fd4-a257-707f2688e713",
    ),
}

DEFAULT_PERSONALITY = "jeena"


def get_personality(key: str | None) -> Personality:
    """Resolve a personality key to its config, falling back to the default."""
    return PERSONALITIES.get((key or "").strip().lower(), PERSONALITIES[DEFAULT_PERSONALITY])
