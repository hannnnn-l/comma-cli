"""The comma JWT: stored in the system keyring, valid for about 90 days.

COMMA_JWT in the environment overrides the keyring (handy for CI and tests).
"""

import base64
import json
import os
from datetime import datetime, timezone

import keyring

SERVICE = "comma-cli"
USERNAME = "jwt"


def get() -> str:
    return os.environ.get("COMMA_JWT", "").strip() or keyring.get_password(SERVICE, USERNAME) or ""


def save(token: str) -> None:
    keyring.set_password(SERVICE, USERNAME, token.strip())


def expiry(token: str) -> datetime | None:
    """The exp claim, decoded without verification — only the date is needed."""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        exp = json.loads(base64.urlsafe_b64decode(payload))["exp"]
        return datetime.fromtimestamp(exp, tz=timezone.utc)
    except Exception:
        return None


def days_left(token: str) -> int | None:
    exp = expiry(token)
    return (exp - datetime.now(timezone.utc)).days if exp else None
