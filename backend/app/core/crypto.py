"""Field-level Fernet encryption and SHA-256 token hashing helpers."""

from __future__ import annotations

import hashlib
import hmac

from cryptography.fernet import Fernet, InvalidToken


class FieldCipher:
    """Encrypt and decrypt sensitive string columns (e.g. phone numbers, notes)."""

    def __init__(self, fernet_key: bytes) -> None:
        self._fernet = Fernet(fernet_key)

    def encrypt(self, plaintext: str | None) -> str | None:
        """Encrypt plaintext string to a UTF-8 Fernet token."""
        if plaintext is None or plaintext == "":
            return None
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt(self, ciphertext: str | None) -> str | None:
        """Decrypt a Fernet token back to plaintext."""
        if ciphertext is None or ciphertext == "":
            return None
        try:
            return self._fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
        except InvalidToken:
            return None


def hash_token(raw_token: str) -> str:
    """Return hex SHA-256 digest of a bearer/session token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def sign_csrf(session_token_hash: str, secret_key: str) -> str:
    """Derive a deterministic CSRF token bound to a session token hash."""
    return hmac.new(
        secret_key.encode("utf-8"),
        session_token_hash.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
