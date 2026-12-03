#!/usr/bin/env python3
"""Write a temporary mode-0600 libpq service file from a PostgreSQL URL."""
from __future__ import annotations

import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import parse_qsl, unquote, urlsplit


def _service_value(value: str) -> str:
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise ValueError("PostgreSQL URL contains a control character")
    return value


def main() -> None:
    if len(sys.argv) != 2 or not re.fullmatch(r"[A-Z][A-Z0-9_]{1,127}", sys.argv[1]):
        raise SystemExit("Usage: create_pg_service_file.py ENVIRONMENT_VARIABLE_NAME")
    raw_url = os.getenv(sys.argv[1], "")
    if not raw_url:
        raise SystemExit(f"Environment variable {sys.argv[1]} is empty")

    parsed = urlsplit(raw_url)
    if parsed.scheme not in {"postgres", "postgresql"} or not parsed.hostname or parsed.fragment:
        raise SystemExit("Expected a PostgreSQL URL with a network host")
    database = unquote(parsed.path.lstrip("/"))
    if not database:
        raise SystemExit("PostgreSQL URL must include a database name")

    parameters = {
        "host": parsed.hostname,
        "dbname": database,
    }
    if parsed.port is not None:
        parameters["port"] = str(parsed.port)
    if parsed.username is not None:
        parameters["user"] = unquote(parsed.username)
    if parsed.password is not None:
        parameters["password"] = unquote(parsed.password)

    for key, value in parse_qsl(parsed.query, keep_blank_values=True, strict_parsing=True):
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", key) or key in parameters:
            raise SystemExit(f"Unsupported or duplicate PostgreSQL URL parameter: {key!r}")
        parameters[key] = value

    file_descriptor, file_path = tempfile.mkstemp(prefix="vcbrain-pg-", suffix=".conf")
    try:
        with os.fdopen(file_descriptor, "w", encoding="utf-8") as service_file:
            service_file.write("[vcbrain]\n")
            for key, value in parameters.items():
                service_file.write(f"{key}={_service_value(value)}\n")
        os.chmod(file_path, 0o600)
    except Exception:
        Path(file_path).unlink(missing_ok=True)
        raise
    print(file_path)


if __name__ == "__main__":
    main()
