"""Keeping guest data out of the logs.

Call transcripts, phone numbers, and the caller-memory notes are guest personal
data. Logs are copied, shipped, and retained far more casually than a database is,
so the rule here is that log lines carry enough to debug a call — its id, how many
results a query returned — and not the contents of what a guest said.
"""


def mask_phone(number: str | None) -> str:
    """Render a phone number as its last two digits only: `+4930…67`.

    Enough to tell two callers apart in a log while reading a call, not enough to
    identify or dial anyone from it.
    """
    if not number:
        return "-"
    digits = number.strip()
    if len(digits) <= 4:
        return "*" * len(digits)
    prefix = digits[:3] if digits.startswith("+") else digits[:2]
    return f"{prefix}…{digits[-2:]}"


def summarize_text(text: str | None) -> str:
    """Describe an utterance by its length instead of quoting it.

    Used where a log line previously interpolated what the guest said — a
    character count is what actually helps when reading a call log back, and it
    isn't a transcript.
    """
    if not text:
        return "empty"
    return f"{len(text)} chars"
