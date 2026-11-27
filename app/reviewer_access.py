"""Exchange a private demo link for a short-lived reviewer session."""

from datetime import datetime
import hmac
import os
import re
import time


COOKIE_NAME = "__Host-demo-review"
SESSION_SECONDS = 8 * 60 * 60


def access_settings():
    token = os.environ.get("REVIEWER_LINK_TOKEN", "")
    expires = os.environ.get("REVIEWER_LINK_EXPIRES_AT", "")
    if not re.fullmatch(r"[0-9a-f]{64}", token) or not re.fullmatch(r"[0-9]{1,12}", expires):
        return None
    deadline = int(expires)
    if deadline <= int(time.time()):
        return None
    return token.encode(), deadline


def reviewer_session(token):
    settings = access_settings()
    if not settings or not hmac.compare_digest(settings[0], token.encode()):
        return None
    now = int(time.time())
    expires = min(settings[1], now + SESSION_SECONDS)
    signature = hmac.digest(settings[0], f"demo-review:{expires}".encode(), "sha256").hex()
    return f"{expires}.{signature}", expires - now


def valid_reviewer_session(cookie):
    settings = access_settings()
    if not settings or not cookie:
        return False
    match = re.fullmatch(r"([0-9]{1,12})\.([0-9a-f]{64})", cookie)
    if not match:
        return False
    expires = int(match[1])
    if not int(time.time()) < expires <= settings[1]:
        return False
    signature = hmac.digest(settings[0], f"demo-review:{expires}".encode(), "sha256").hex()
    return hmac.compare_digest(signature, match[2])


def reviewer_visibility_start(role):
    value = os.environ.get("REVIEWER_VISIBLE_FROM", "")
    if role != "reviewer" or not value:
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("Reviewer cutoff requires a time zone")
    return parsed
