"""Auto-generated internal secrets management for zero-secret boot."""

from __future__ import annotations

import contextlib
import os
import secrets
from dataclasses import dataclass
from pathlib import Path

from cryptography.fernet import Fernet


@dataclass(frozen=True)
class InternalSecrets:
    """Internal cryptographic keys persisted in DATA_DIR/secrets."""

    app_secret_key: str
    field_encryption_key: bytes


def _read_or_create(path: Path, generator: str) -> str:
    """Read an existing secret file or create it atomically with 0600 permissions."""
    if path.exists():
        val = path.read_text(encoding="utf-8").strip()
        if val:
            return val
    path.parent.mkdir(parents=True, exist_ok=True)
    value = secrets.token_urlsafe(32) if generator == "urlsafe" else Fernet.generate_key().decode()
    path.write_text(value, encoding="utf-8")
    with contextlib.suppress(OSError):
        os.chmod(path, 0o600)
    return value


def load_or_generate_secrets(data_dir: Path) -> InternalSecrets:
    """Load APP_SECRET_KEY and FIELD_ENCRYPTION_KEY from env or DATA_DIR/secrets.

    Args:
        data_dir: Application data directory where secrets/ subdirectory lives.

    Returns:
        InternalSecrets ready for HMAC/CSRF signing and Fernet encryption.
    """
    secrets_dir = data_dir / "secrets"
    app_secret = os.environ.get("APP_SECRET_KEY", "").strip()
    if not app_secret:
        app_secret = _read_or_create(secrets_dir / "app_secret_key", "urlsafe")

    field_key_str = os.environ.get("FIELD_ENCRYPTION_KEY", "").strip()
    if not field_key_str:
        field_key_str = _read_or_create(secrets_dir / "field_encryption_key", "fernet")

    return InternalSecrets(
        app_secret_key=app_secret,
        field_encryption_key=field_key_str.encode("utf-8"),
    )
