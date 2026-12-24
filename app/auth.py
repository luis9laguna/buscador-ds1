"""Autenticación privada por contraseña (activa automáticamente cuando existe APP_PASSWORD)."""

from __future__ import annotations

import hashlib
import hmac
import os
import time

COOKIE_NAME = "bi_session"
SESSION_MAX_AGE = 60 * 60 * 24 * 30  # 30 días


def get_app_password() -> str:
    return (os.environ.get("APP_PASSWORD") or "").strip()


def is_auth_enabled() -> bool:
    return bool(get_app_password())


def _get_signing_key() -> bytes:
    secret = (os.environ.get("APP_SECRET") or "").strip()
    if secret:
        return secret.encode("utf-8")
    # Derivación determinística para que la sesión sobreviva reinicios del contenedor
    return hashlib.sha256(f"buscador-ds1-salt::{get_app_password()}".encode("utf-8")).digest()


def verify_password(candidate: str) -> bool:
    expected = get_app_password()
    if not expected:
        return True
    return hmac.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8"))


def create_session_token() -> str:
    expires = int(time.time()) + SESSION_MAX_AGE
    payload = f"ok:{expires}"
    sig = hmac.new(_get_signing_key(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}:{sig}"


def verify_session_token(token: str | None) -> bool:
    if not is_auth_enabled():
        return True
    if not token:
        return False
    parts = token.split(":")
    if len(parts) != 3 or parts[0] != "ok":
        return False
    try:
        expires = int(parts[1])
    except ValueError:
        return False
    if expires < int(time.time()):
        return False
    payload = f"{parts[0]}:{parts[1]}"
    expected_sig = hmac.new(_get_signing_key(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(parts[2], expected_sig)
