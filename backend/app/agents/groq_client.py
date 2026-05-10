from functools import lru_cache

from groq import AsyncGroq

from ..config import get_settings


@lru_cache
def get_groq() -> AsyncGroq:
    s = get_settings()
    return AsyncGroq(api_key=s.groq_api_key)
