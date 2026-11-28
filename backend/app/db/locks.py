"""PostgreSQL transaction-scoped advisory lock helpers."""

from __future__ import annotations

import hashlib
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session


def firm_lock_key(firm_id: UUID) -> int:
    """Derive a signed 64-bit integer advisory lock key from a firm UUID."""
    digest = hashlib.sha256(firm_id.bytes).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=True)


def acquire_firm_stock_lock(db: Session, firm_id: UUID) -> None:
    """Acquire a transaction-scoped pg_advisory_xact_lock for stock serialisation."""
    key = firm_lock_key(firm_id)
    db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": key})
