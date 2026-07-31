"""Proving an inbound telephony webhook really came from the provider.

Without this, anyone who knows the URL can claim a call arrived at any of our
numbers, and get back a stream URL with a valid call token for that hotel.

The subtlety is *which* URL to verify against. Providers sign the URL they
dialled, but behind ngrok or a load balancer the app sees an internal
`http://…` address, so a naive reconstruction never matches — and the usual
"fix" is to switch validation off. Client-supplied `X-Forwarded-*` headers are no
better: an attacker sets those too, and they are an input to the very check meant
to stop them. So the canonical public base comes from configuration
(`APP_BASE_URL`) and nothing else.
"""

import hashlib
import hmac
from datetime import UTC, datetime

from loguru import logger

from ..config import get_settings

# Telnyx timestamps outside this window are refused, so a captured request can't
# be replayed later.
_TELNYX_TOLERANCE_SECONDS = 300


def public_url_for(path: str, query: str = "") -> str:
    """The URL a provider would have dialled to reach `path`."""
    base = get_settings().app_base_url.rstrip("/")
    url = f"{base}{path}"
    return f"{url}?{query}" if query else url


def verify_twilio(*, url: str, form: dict[str, str], signature: str | None) -> bool:
    """Check Twilio's HMAC-SHA1 over the URL plus the sorted form fields.

    Implemented directly rather than via twilio.request_validator so the URL we
    verify against is unambiguous, and compared with compare_digest so a wrong
    signature reveals nothing through timing.
    """
    auth_token = get_settings().twilio_auth_token
    if not auth_token:
        logger.error("TWILIO_AUTH_TOKEN is not set — cannot verify inbound webhooks")
        return False
    if not signature:
        return False

    payload = url + "".join(f"{key}{form[key]}" for key in sorted(form))
    expected = hmac.new(auth_token.encode("utf-8"), payload.encode("utf-8"), hashlib.sha1).digest()

    import base64

    return hmac.compare_digest(base64.b64encode(expected).decode(), signature)


def verify_telnyx(
    *,
    raw_body: bytes,
    signature: str | None,
    timestamp: str | None,
    secret_param: str | None = None,
) -> bool:
    """Verify Telnyx's Ed25519 signature over `{timestamp}|{body}`.

    Falls back to a shared secret carried in the webhook URL when no signature is
    present, which is how TeXML applications have to be handled — Telnyx does not
    sign those the way it signs Call Control webhooks. That fallback is weaker
    (the secret is in a URL rather than a per-request signature) and is only
    accepted when TELNYX_PUBLIC_KEY is unset, so a deployment that can verify
    properly never silently downgrades.
    """
    settings = get_settings()

    if settings.telnyx_public_key:
        if not signature or not timestamp:
            return False
        try:
            age = abs(datetime.now(UTC).timestamp() - float(timestamp))
        except ValueError:
            return False
        if age > _TELNYX_TOLERANCE_SECONDS:
            logger.warning("Telnyx webhook timestamp is {}s out of date — refusing", int(age))
            return False

        import base64

        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

        try:
            public_key = Ed25519PublicKey.from_public_bytes(
                base64.b64decode(settings.telnyx_public_key)
            )
            public_key.verify(base64.b64decode(signature), f"{timestamp}|".encode() + raw_body)
        except (InvalidSignature, ValueError) as exc:
            logger.warning("Telnyx webhook signature rejected: {}", exc)
            return False
        return True

    expected = settings.telnyx_webhook_secret
    if not expected:
        logger.error(
            "neither TELNYX_PUBLIC_KEY nor TELNYX_WEBHOOK_SECRET is set — "
            "cannot verify inbound Telnyx webhooks"
        )
        return False
    return bool(secret_param) and hmac.compare_digest(secret_param, expected)
