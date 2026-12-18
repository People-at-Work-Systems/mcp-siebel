"""Encryption of tokens at rest (PLAN.md section 8.3).

The session store keeps the user's access, refresh and ID tokens so the BFF
can call mcp-siebel and refresh them. They are encrypted with Fernet
(authenticated symmetric encryption from the ``cryptography`` package — no
hand-written cryptography) under a key from the environment, so a copy of the
SQLite file alone is not enough to use a stolen token.

Generate a key with::

    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
"""

from __future__ import annotations

import json
import os
from typing import Any

from cryptography.fernet import Fernet, InvalidToken


class TokenCipherError(ValueError):
    """The encryption key is missing or malformed, or a stored blob cannot be
    decrypted (wrong key, tampering)."""


class TokenCipher:
    def __init__(self, key: str) -> None:
        try:
            self._fernet = Fernet(key.encode("ascii"))
        except (ValueError, UnicodeEncodeError) as exc:
            raise TokenCipherError(
                "the token encryption key is not a valid Fernet key (32 url-safe base64-encoded bytes); "
                'generate one with: python -c "from cryptography.fernet import Fernet; '
                'print(Fernet.generate_key().decode())"'
            ) from exc

    @classmethod
    def from_env(cls, variable: str) -> TokenCipher:
        key = os.environ.get(variable, "").strip()
        if not key:
            raise TokenCipherError(f"environment variable {variable} (the token encryption key) is not set")
        return cls(key)

    def encrypt(self, payload: dict[str, Any]) -> bytes:
        return self._fernet.encrypt(json.dumps(payload).encode("utf-8"))

    def decrypt(self, blob: bytes) -> dict[str, Any]:
        try:
            data = json.loads(self._fernet.decrypt(blob))
        except (InvalidToken, ValueError) as exc:
            raise TokenCipherError("a stored token blob could not be decrypted (wrong key or tampering)") from exc
        if not isinstance(data, dict):
            raise TokenCipherError("a stored token blob has an unexpected shape")
        return data
