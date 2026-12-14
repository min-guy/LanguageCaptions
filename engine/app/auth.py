"""Pairing + bearer-token auth (PRODUCTION_PLAN §A2, §A12.1 E6).

A one-time 6-digit pairing code is stored in `<data>/pairing_code` (0600) and printed at start.
`POST /pair` exchanges it for a token; tokens persist (sha256 hashes) in `<data>/tokens.json`.
The code rotates after every successful pairing and after too many failed attempts. The native
messaging host (same OS user) reads the code file, so extension pairing needs no manual step.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
import time
from pathlib import Path
from typing import Any

from starlette.requests import HTTPConnection

from app.store.paths import private_dir, write_private

MAX_FAILURES = 5
LOCKOUT_SECONDS = 30.0


class PairingError(Exception):
    """Pairing failed (wrong/expired code, too many attempts)."""
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class AuthManager:
    """Issues and checks the bearer tokens clients use; handles pairing codes."""
    def __init__(self, data_directory: Path, dev_token: str | None = None) -> None:
        self.dir = private_dir(data_directory)
        self.code_path = self.dir / "pairing_code"
        self.tokens_path = self.dir / "tokens.json"
        self._lock = threading.Lock()
        self._dev_hash = _hash(dev_token) if dev_token else None
        self._failures = 0
        self._locked_until = 0.0
        self._tokens: dict[str, dict[str, Any]] = self._load()
        self._code = self._read_code() or self._new_code()

    # -- storage -------------------------------------------------------------------
    def _load(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self.tokens_path.read_text(encoding="utf-8"))
            tokens = data.get("tokens", {})
            return tokens if isinstance(tokens, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        write_private(self.tokens_path, json.dumps({"tokens": self._tokens}))

    def _read_code(self) -> str | None:
        try:
            code = self.code_path.read_text(encoding="utf-8").strip()
        except OSError:
            return None
        return code if len(code) == 6 and code.isdigit() else None

    def _new_code(self) -> str:
        self._code = f"{secrets.randbelow(1_000_000):06d}"
        write_private(self.code_path, self._code + "\n")
        return self._code

    # -- API -----------------------------------------------------------------------
    @property
    def code(self) -> str:
        return self._code


    def pair(self, code: str, client_name: str | None = None, client_kind: str | None = None) -> str:
        with self._lock:
            now = time.monotonic()
            if now < self._locked_until:
                raise PairingError("pairing_locked", "Too many failed attempts; try again shortly")
            if not hmac.compare_digest(code.strip(), self._code):
                self._failures += 1
                if self._failures >= MAX_FAILURES:  # burn the code, force a fresh one
                    self._failures = 0
                    self._locked_until = now + LOCKOUT_SECONDS
                    self._new_code()
                raise PairingError("invalid_pairing_code", "Invalid pairing code")
            self._failures = 0
            token = secrets.token_urlsafe(32)
            self._tokens[_hash(token)] = {
                "clientName": client_name,
                "clientKind": client_kind,
                "createdAt": time.time(),
            }
            self._save()
            self._new_code()  # one-time: rotate
            return token

    def verify(self, token: str | None) -> bool:
        if not token:
            return False
        h = _hash(token)
        if self._dev_hash and hmac.compare_digest(h, self._dev_hash):
            return True
        return h in self._tokens


MEDIA_SUFFIXES = ("/stream", "/audio", "/image", "/thumb")


def extract_token(conn: HTTPConnection) -> str | None:
    """Bearer token from the Authorization header; for WebSockets also `?token=` and the
    `bearer.<token>` subprotocol (browsers cannot set headers on WebSocket)."""
    auth = conn.headers.get("authorization", "")
    if auth[:7].lower() == "bearer " and auth[7:].strip():
        return auth[7:].strip()
    if conn.scope["type"] == "http" and conn.scope.get("method") == "GET" and str(
        conn.url.path
    ).endswith(MEDIA_SUFFIXES):
        # <video>/<audio>/<img> cannot send headers: media GETs may carry ?token=.
        q = conn.query_params.get("token")
        if q:
            return q
    if conn.scope["type"] == "websocket":
        q = conn.query_params.get("token")
        if q:
            return q
        for proto in conn.headers.get("sec-websocket-protocol", "").split(","):
            proto = proto.strip()
            if proto.startswith("bearer.") and len(proto) > 7:
                return proto[7:]
    return None


def ws_subprotocol(conn: HTTPConnection) -> str | None:
    """The `bearer.*` subprotocol to echo on accept, if the client offered one."""
    for proto in conn.headers.get("sec-websocket-protocol", "").split(","):
        if proto.strip().startswith("bearer."):
            return proto.strip()
    return None
