#!/usr/bin/env python3
"""Pre-deployment configuration audit and live smoke-test helper.

Validates static deployment files, optional environment variable strength
(never printing secret values), and optional live Render + Vercel endpoints.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent.parent

REQUIRED_REPO_FILES = [
    "vercel.json",
    "render.yaml",
    "docker/api.Dockerfile",
    ".dockerignore",
    "requirements-api.txt",
    "scripts/migrate_postgres.py",
    "scripts/configure_platform_budget.py",
    "frontend/next.config.ts",
    "frontend/app/api/health/route.ts",
]

REQUIRED_API_ENV = [
    "VC_BRAIN_DATABASE_URL",
    "VC_BRAIN_INTERNAL_JWT_SECRET",
    "VC_BRAIN_ALLOWED_ORIGINS",
    "VC_BRAIN_WEB_BASE_URL",
    "VC_BRAIN_SUPABASE_URL",
    "VC_BRAIN_SUPABASE_SERVICE_KEY",
    "VC_BRAIN_WEBHOOK_ENCRYPTION_KEY",
]

REQUIRED_WEB_ENV = [
    "VC_BRAIN_BACKEND_URL",
    "VC_BRAIN_INTERNAL_JWT_SECRET",
    "AUTH_SECRET",
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
]


def check_repo_files() -> list[str]:
    errors: list[str] = []
    for rel in REQUIRED_REPO_FILES:
        if not (ROOT / rel).exists():
            errors.append(f"Missing required deployment file: {rel}")

    migrations = sorted((ROOT / "migrations" / "postgres").glob("*.sql"))
    if len(migrations) < 37:
        errors.append(f"Expected at least 37 PostgreSQL migrations, found {len(migrations)}")

    vercel = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    if vercel.get("framework") != "nextjs" or vercel.get("outputDirectory") != "frontend/.next":
        errors.append("vercel.json framework/outputDirectory mismatch")

    return errors


def check_env(scope: str) -> list[str]:
    errors: list[str] = []
    keys = REQUIRED_API_ENV if scope == "api" else REQUIRED_WEB_ENV if scope == "web" else sorted(set(REQUIRED_API_ENV + REQUIRED_WEB_ENV))
    for key in keys:
        val = os.getenv(key, "").strip()
        if not val:
            errors.append(f"Missing env var: {key}")
            continue
        if key in {"VC_BRAIN_INTERNAL_JWT_SECRET", "AUTH_SECRET"} and len(val.encode("utf-8")) < 32:
            errors.append(f"Weak secret ({key}): must be at least 32 bytes")
        if key in {"VC_BRAIN_BACKEND_URL", "VC_BRAIN_WEB_BASE_URL", "VC_BRAIN_SUPABASE_URL"} and not val.startswith("https://"):
            errors.append(f"Non-HTTPS production URL in {key}")
    return errors


def http_get(url: str, timeout: int = 30) -> tuple[int, str]:
    req = urllib.request.Request(url, headers={"Accept": "application/json, text/html"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(2048).decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(512).decode("utf-8", errors="replace")


def smoke_live(api_url: str | None, web_url: str | None) -> list[str]:
    errors: list[str] = []
    if api_url:
        base = api_url.rstrip("/")
        for path in ("/health", "/ready"):
            code, body = http_get(f"{base}{path}")
            if code != 200:
                errors.append(f"API {path} returned HTTP {code}: {body[:160]}")
            else:
                print(f"[OK] API {path} -> HTTP {code}")
    if web_url:
        base = web_url.rstrip("/")
        for path in ("/api/health", "/", "/login", "/robots.txt", "/sitemap.xml"):
            code, body = http_get(f"{base}{path}")
            if code != 200:
                errors.append(f"Web {path} returned HTTP {code}: {body[:160]}")
            else:
                print(f"[OK] Web {path} -> HTTP {code}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="VC Brain deployment preflight & live smoke check")
    parser.add_argument("--check-env", choices=["api", "web", "all"], help="Validate production env vars in current shell")
    parser.add_argument("--api-url", help="Live Render FastAPI URL (e.g. https://vc-brain-api.onrender.com)")
    parser.add_argument("--web-url", help="Live Vercel Next.js URL (e.g. https://vc-brain.vercel.app)")
    args = parser.parse_args()

    errors = check_repo_files()
    if not errors:
        print("[OK] Static deployment configuration verified (vercel.json, render.yaml, Dockerfile, .dockerignore, 37 migrations)")

    if args.check_env:
        env_errors = check_env(args.check_env)
        if not env_errors:
            print(f"[OK] Environment check passed for scope={args.check_env}")
        errors.extend(env_errors)

    if args.api_url or args.web_url:
        errors.extend(smoke_live(args.api_url, args.web_url))

    if errors:
        for err in errors:
            print(f"[FAIL] {err}", file=sys.stderr)
        return 1

    print("Deployment preflight passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
