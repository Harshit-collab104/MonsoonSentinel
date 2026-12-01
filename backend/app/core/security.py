import hmac
import os
from typing import Optional

from fastapi import Header, HTTPException, status

from app.core.config import settings


def verify_supervisor_api_key(
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    authorization: Optional[str] = Header(default=None),
) -> str:
    """Validate supervisor credentials from X-API-Key or Authorization: Bearer headers."""
    provided_key = x_api_key
    if not provided_key and authorization:
        parts = authorization.split(" ", 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            provided_key = parts[1].strip()

    if not provided_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing supervisor authentication credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    configured_key = os.getenv("SUPERVISOR_API_KEY") or settings.SUPERVISOR_API_KEY
    if not configured_key:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Supervisor authentication is not configured",
        )

    if not hmac.compare_digest(
        provided_key.encode("utf-8"), configured_key.encode("utf-8")
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid supervisor authentication credentials",
        )

    return "supervisor"
