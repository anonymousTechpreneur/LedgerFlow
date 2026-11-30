"""SQLAlchemy ORM models for all LedgerFlow tables (BUILD_PLAN §6.3)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDTimestampMixin


class Business(UUIDTimestampMixin, Base):
    """Top-level tenant business."""

    __tablename__ = "business"

    name: Mapped[str] = mapped_column(Text, nullable=False)


class AppUser(UUIDTimestampMixin, Base):
    """Business owner account (role column reserved for future staff roles)."""

    __tablename__ = "app_user"

    business_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("business.id"), nullable=False, index=True
    )
    username: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'OWNER'"))


class AuthSession(UUIDTimestampMixin, Base):
    """Server-side login session per device."""

    __tablename__ = "auth_session"

    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("app_user.id"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    device_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    user_agent: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Firm(UUIDTimestampMixin, Base):
    """A business firm owned by a Business."""

    __tablename__ = "firm"
    __table_args__ = (UniqueConstraint("business_id", "short_code", name="uq_firm_business_code"),)

    business_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("business.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    short_code: Mapped[str] = mapped_column(Text, nullable=False)
    aliases: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class FirmCounter(Base):
    """Row-locked transaction number sequence per firm."""

    __tablename__ = "firm_counter"

    firm_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("firm.id"), primary_key=True
    )
    last_txn_no: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Party(UUIDTimestampMixin, Base):
    """Shared customer/supplier party across firms of a business."""

    __tablename__ = "party"
    __table_args__ = (Index("ix_party_business_active", "business_id", "is_active"),)

    business_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("business.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    aliases: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    locality: Mapped[str | None] = mapped_column(Text, nullable=True)
    phone_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    phone_last4: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Product(UUIDTimestampMixin, Base):
    """Shared product catalogue across firms of a business."""

    __tablename__ = "product"

    business_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("business.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    aliases: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    category: Mapped[str | None] = mapped_column(Text, nullable=True)
    dimension: Mapped[str] = mapped_column(Text, nullable=False)
    display_unit: Mapped[str] = mapped_column(Text, nullable=False)
    is_loose: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reorder_level_base: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    reference_purchase_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    reference_sale_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    reference_price_unit: Mapped[str | None] = mapped_column(Text, nullable=True)
    reference_price_source: Mapped[str | None] = mapped_column(Text, nullable=True)


class ProductPack(UUIDTimestampMixin, Base):
    """Per-product pack size in base units."""

    __tablename__ = "product_pack"
    __table_args__ = (UniqueConstraint("product_id", "pack_code", name="uq_product_pack_code"),)

    product_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("product.id"), nullable=False, index=True
    )
    pack_code: Mapped[str] = mapped_column(Text, nullable=False)
    size_base: Mapped[int] = mapped_column(BigInteger, nullable=False)


class DraftSession(UUIDTimestampMixin, Base):
    """Interruptible draft transaction session with optimistic concurrency."""

    __tablename__ = "draft_session"
    __table_args__ = (Index("ix_draft_session_firm_status", "firm_id", "status"),)

    business_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("business.id"), nullable=False, index=True
    )
    firm_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("firm.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    draft: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    party_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("party.id"), nullable=True
    )
    committed_txn_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    created_by_auth_session: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class DraftEvent(UUIDTimestampMixin, Base):
    """Append-only event log of operations applied to a draft session."""

    __tablename__ = "draft_event"
    __table_args__ = (UniqueConstraint("session_id", "seq", name="uq_draft_event_session_seq"),)

    session_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("draft_session.id"), nullable=False, index=True
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    ops: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    utterance_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    run_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)


class ClarificationRow(UUIDTimestampMixin, Base):
    """Persisted clarification waiting for owner tap or voice answer."""

    __tablename__ = "clarification"
    __table_args__ = (
        Index("ix_clarification_session_status", "session_id", "status"),
        Index("ix_clarification_auth_status", "auth_session_id", "status"),
    )

    business_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("business.id"), nullable=False, index=True
    )
    firm_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("firm.id"), nullable=False
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("draft_session.id"), nullable=True
    )
    auth_session_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="OPEN")
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Utterance(UUIDTimestampMixin, Base):
    """Recorded spoken or typed utterance with deduplication key."""

    __tablename__ = "utterance"
    __table_args__ = (
        UniqueConstraint("business_id", "client_request_id", name="uq_utterance_client_req"),
    )

    business_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("business.id"), nullable=False, index=True
    )
    firm_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("firm.id"), nullable=False
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    speech_source: Mapped[str] = mapped_column(Text, nullable=False)
    stt_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    client_request_id: Mapped[str] = mapped_column(Text, nullable=False)


class Transaction(UUIDTimestampMixin, Base):
    """Append-only confirmed financial transaction."""

    __tablename__ = "transaction"
    __table_args__ = (
        UniqueConstraint("firm_id", "idempotency_key", name="uq_txn_firm_idemp"),
        UniqueConstraint("firm_id", "txn_no", name="uq_txn_firm_no"),
        Index("ix_txn_firm_confirmed", "firm_id", "confirmed_at"),
    )

    business_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("business.id"), nullable=False, index=True
    )
    firm_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("firm.id"), nullable=False
    )
    party_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("party.id"), nullable=True
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    txn_no: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="POSTED")
    total_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reverses_txn_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("transaction.id"), nullable=True
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by_user: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)


class TransactionLine(UUIDTimestampMixin, Base):
    """Line item belonging to a confirmed transaction."""

    __tablename__ = "transaction_line"

    transaction_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("transaction.id"), nullable=False, index=True
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("product.id"), nullable=False
    )
    entered_qty: Mapped[Any] = mapped_column(Numeric(14, 4), nullable=False)
    entered_unit: Mapped[str] = mapped_column(Text, nullable=False)
    qty_base: Mapped[int] = mapped_column(BigInteger, nullable=False)
    rate_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    rate_unit: Mapped[str] = mapped_column(Text, nullable=False)
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)


class PaymentPartRow(UUIDTimestampMixin, Base):
    """Payment split belonging to a confirmed transaction."""

    __tablename__ = "payment_part"

    transaction_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("transaction.id"), nullable=False, index=True
    )
    mode: Mapped[str] = mapped_column(Text, nullable=False)
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)


class LedgerEntry(UUIDTimestampMixin, Base):
    """Append-only signed ledger entry per (firm, party)."""

    __tablename__ = "ledger_entry"
    __table_args__ = (Index("ix_ledger_firm_party", "firm_id", "party_id"),)

    business_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("business.id"), nullable=False, index=True
    )
    firm_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("firm.id"), nullable=False
    )
    party_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("party.id"), nullable=False
    )
    transaction_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("transaction.id"), nullable=False
    )
    entry_type: Mapped[str] = mapped_column(Text, nullable=False)
    amount_signed: Mapped[int] = mapped_column(BigInteger, nullable=False)


class StockMovement(UUIDTimestampMixin, Base):
    """Append-only signed stock movement per (firm, product)."""

    __tablename__ = "stock_movement"
    __table_args__ = (Index("ix_stock_firm_product", "firm_id", "product_id"),)

    business_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("business.id"), nullable=False, index=True
    )
    firm_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("firm.id"), nullable=False
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("product.id"), nullable=False
    )
    transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("transaction.id"), nullable=True
    )
    qty_base_signed: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)


class AuditLog(UUIDTimestampMixin, Base):
    """Hash-chained business audit log."""

    __tablename__ = "audit_log"
    __table_args__ = (UniqueConstraint("business_id", "seq", name="uq_audit_business_seq"),)

    business_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("business.id"), nullable=False, index=True
    )
    seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    trace_id: Mapped[str] = mapped_column(Text, nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    entity_type: Mapped[str] = mapped_column(Text, nullable=False)
    entity_id: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    prev_hash: Mapped[str] = mapped_column(Text, nullable=False)
    hash: Mapped[str] = mapped_column(Text, nullable=False)


class PipelineRun(UUIDTimestampMixin, Base):
    """Recorded utterance pipeline execution trace."""

    __tablename__ = "pipeline_run"
    __table_args__ = (Index("ix_pipeline_run_business_created", "business_id", "created_at"),)

    business_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("business.id"), nullable=False, index=True
    )
    firm_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("firm.id"), nullable=False
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    utterance_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    trace_id: Mapped[str] = mapped_column(Text, nullable=False)
    outcome: Mapped[str] = mapped_column(Text, nullable=False)
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    llm_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_estimate: Mapped[Any] = mapped_column(Numeric(12, 6), nullable=False, default=0)


class LlmCall(UUIDTimestampMixin, Base):
    """Individual LLM call log linked to a pipeline_run."""

    __tablename__ = "llm_call"

    run_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("pipeline_run.id"), nullable=True, index=True
    )
    business_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("business.id"), nullable=False, index=True
    )
    agent: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    system_prompt_sha: Mapped[str] = mapped_column(Text, nullable=False)
    user_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    response: Mapped[str] = mapped_column(Text, nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_estimate: Mapped[Any] = mapped_column(Numeric(12, 6), nullable=False, default=0)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class SyncOp(UUIDTimestampMixin, Base):
    """Idempotent offline outbox replay record."""

    __tablename__ = "sync_op"
    __table_args__ = (UniqueConstraint("business_id", "client_op_id", name="uq_sync_op_client"),)

    business_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("business.id"), nullable=False, index=True
    )
    client_op_id: Mapped[str] = mapped_column(Text, nullable=False)
    device_id: Mapped[str] = mapped_column(Text, nullable=False)
    result: Mapped[str] = mapped_column(Text, nullable=False)
    response: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
