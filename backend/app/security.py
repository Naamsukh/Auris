import secrets
from typing import Annotated

from fastapi import Header, HTTPException, status

from .config import get_settings


async def require_operator_key(
    x_operator_key: Annotated[str | None, Header(alias="X-Operator-Key")] = None,
) -> None:
    """Guard the operator endpoints — our own tooling, not a tenant-facing API.

    Tenants authenticate with an Apaleo-derived session; this key is only for the
    cross-tenant administration we do ourselves, such as assigning a phone number
    to a property. Compared in constant time so a wrong key leaks nothing about
    how much of it was right.
    """
    settings = get_settings()
    if (
        not settings.operator_api_key
        or not x_operator_key
        or not secrets.compare_digest(x_operator_key, settings.operator_api_key)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid or missing operator key",
        )
