from __future__ import annotations

import hashlib
import hmac
import logging
import os
import secrets
import threading
import time

from monitor.config import WebConfig

LOGGER = logging.getLogger("vps-monitor.auth")

COOKIE_NAME = "vps_monitor_session"


def resolve_secret(config: WebConfig) -> bytes:
    """Return the signing secret, generating an ephemeral one if unset.

    A generated secret is fine for a single process but invalidates every session on
    restart and cannot be shared across workers, so we warn when one is missing.
    """
    raw = os.getenv(config.secret_key_env, "")
    if raw:
        return raw.encode("utf-8")
    LOGGER.warning(
        "%s is not set; generating an ephemeral signing key. Sessions will not survive "
        "a restart. Set %s to a long random value in production.",
        config.secret_key_env,
        config.secret_key_env,
    )
    return secrets.token_bytes(32)


def resolve_password(config: WebConfig) -> str:
    """Return the dashboard password, or raise so the app fails closed when unset."""
    password = os.getenv(config.password_env, "")
    if not password:
        raise RuntimeError(
            f"Dashboard password is not set. Set {config.password_env} to enable the web UI."
        )
    return password


def password_matches(provided: str, expected: str) -> bool:
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


def _sign(secret: bytes, message: str) -> str:
    return hmac.new(secret, message.encode("utf-8"), hashlib.sha256).hexdigest()


def make_session(secret: bytes, ttl_seconds: int) -> str:
    expiry = int(time.time()) + ttl_seconds
    message = str(expiry)
    return f"{message}.{_sign(secret, message)}"


def verify_session(secret: bytes, token: str | None) -> bool:
    if not token or "." not in token:
        return False
    message, _, signature = token.partition(".")
    expected = _sign(secret, message)
    if not hmac.compare_digest(expected, signature):
        return False
    try:
        expiry = int(message)
    except ValueError:
        return False
    return expiry > int(time.time())


class LoginRateLimiter:
    """In-memory sliding-window limiter to slow down password brute forcing.

    Keyed by client identity (the connecting address). Behind a reverse proxy that is
    the proxy's address, so this acts as a near-global limit on login attempts, which
    is acceptable for a single shared password.
    """

    def __init__(self, max_attempts: int = 5, window_seconds: int = 60) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._attempts: dict[str, list[float]] = {}

    def _prune(self, key: str, now: float) -> list[float]:
        cutoff = now - self.window_seconds
        kept = [ts for ts in self._attempts.get(key, []) if ts > cutoff]
        if kept:
            self._attempts[key] = kept
        else:
            self._attempts.pop(key, None)
        return kept

    def blocked(self, key: str) -> bool:
        now = time.time()
        with self._lock:
            return len(self._prune(key, now)) >= self.max_attempts

    def record_failure(self, key: str) -> None:
        now = time.time()
        with self._lock:
            self._prune(key, now)
            self._attempts.setdefault(key, []).append(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._attempts.pop(key, None)
