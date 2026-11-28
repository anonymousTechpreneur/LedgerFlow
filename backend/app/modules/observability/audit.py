"""Hash-chained business audit log writer and verifier."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tracing import get_trace_id
from app.db.models import AuditLog

GENESIS_HASH = "0" * 64


def compute_audit_hash(
    prev_hash: str,
    seq: int,
    action: str,
    entity_type: str,
    entity_id: str,
    data: dict[str, Any],
    created_at_iso: str,
) -> str:
    """Compute SHA-256 hash chaining prev_hash with canonical JSON payload."""
    payload = json.dumps(
        {
            "seq": seq,
            "action": action,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "data": data,
            "created_at": created_at_iso,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(f"{prev_hash}{payload}".encode("utf-8")).hexdigest()


class AuditService:
    """Append-only hash-chained audit log service."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def append(
        self,
        business_id: UUID,
        actor_user_id: UUID | None,
        action: str,
        entity_type: str,
        entity_id: str,
        data: dict[str, Any],
        now: datetime,
    ) -> AuditLog:
        """Append an audit entry inside the caller's transaction."""
        last = self._db.scalar(
            select(AuditLog)
            .where(AuditLog.business_id == business_id)
            .order_by(AuditLog.seq.desc())
            .limit(1)
        )
        seq = (last.seq + 1) if last is not None else 1
        prev_hash = last.hash if last is not None else GENESIS_HASH
        entry_hash = compute_audit_hash(
            prev_hash=prev_hash,
            seq=seq,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            data=data,
            created_at_iso=now.isoformat(),
        )
        row = AuditLog(
            id=uuid.uuid4(),
            created_at=now,
            business_id=business_id,
            seq=seq,
            trace_id=get_trace_id(),
            actor_user_id=actor_user_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            data=data,
            prev_hash=prev_hash,
            hash=entry_hash,
        )
        self._db.add(row)
        self._db.flush()
        return row


def verify_business_audit_chain(db: Session, business_id: UUID) -> tuple[bool, int, str | None]:
    """Verify hash-chain integrity for a business.

    Returns:
        Tuple (ok, count, error_message).
    """
    rows = db.scalars(
        select(AuditLog)
        .where(AuditLog.business_id == business_id)
        .order_by(AuditLog.seq.asc())
    ).all()
    expected_prev = GENESIS_HASH
    for idx, row in enumerate(rows, start=1):
        if row.seq != idx:
            return False, idx - 1, f"Sequence gap at seq={row.seq}, expected {idx}"
        if row.prev_hash != expected_prev:
            return False, idx - 1, f"prev_hash mismatch at seq={row.seq}"
        recomputed = compute_audit_hash(
            prev_hash=row.prev_hash,
            seq=row.seq,
            action=row.action,
            entity_type=row.entity_type,
            entity_id=row.entity_id,
            data=row.data,
            created_at_iso=row.created_at.isoformat(),
        )
        if recomputed != row.hash:
            return False, idx - 1, f"Hash mismatch at seq={row.seq}"
        expected_prev = row.hash
    return True, len(rows), None
