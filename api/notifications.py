"""Secret handling and narrowly scoped Slack webhook validation."""
from __future__ import annotations

import os
import re
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken


class NotificationConfigurationError(ValueError):
    pass


def validate_slack_webhook(value: str) -> str:
    candidate = value.strip()
    try:
        parsed = urlsplit(candidate)
        port = parsed.port
    except ValueError as exc:
        raise NotificationConfigurationError("Enter a valid Slack incoming webhook URL") from exc
    if (
        parsed.scheme != "https"
        or parsed.hostname != "hooks.slack.com"
        or port not in (None, 443)
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or not re.fullmatch(r"/services/[A-Z0-9]+/[A-Z0-9]+/[A-Za-z0-9_-]+", parsed.path)
    ):
        raise NotificationConfigurationError("Only Slack incoming webhook URLs are accepted")
    return candidate


def _fernet() -> Fernet:
    key = os.getenv("VC_BRAIN_WEBHOOK_ENCRYPTION_KEY", "").strip()
    if not key:
        raise NotificationConfigurationError("Webhook encryption is not configured on the server")
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise NotificationConfigurationError("Webhook encryption key is invalid") from exc


def encrypt_webhook(value: str) -> str:
    return _fernet().encrypt(validate_slack_webhook(value).encode("utf-8")).decode("ascii")


def decrypt_webhook(ciphertext: str) -> str:
    try:
        return validate_slack_webhook(_fernet().decrypt(ciphertext.encode("ascii")).decode("utf-8"))
    except (InvalidToken, UnicodeEncodeError, UnicodeDecodeError) as exc:
        raise NotificationConfigurationError("Stored Slack webhook could not be decrypted") from exc
