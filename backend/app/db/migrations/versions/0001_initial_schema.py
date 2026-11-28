"""Initial schema, analytics schema, views, and lf_analytics role.

Revision ID: 0001_initial
Revises:
Create Date: 2026-11-28
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "business",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("name", sa.Text(), nullable=False),
    )

    op.create_table(
        "app_user",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "business_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("business.id"),
            nullable=False,
        ),
        sa.Column("username", sa.Text(), nullable=False, unique=True),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False, server_default=sa.text("'OWNER'")),
    )
    op.create_index("ix_app_user_business_id", "app_user", ["business_id"])

    op.create_table(
        "auth_session",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("app_user.id"), nullable=False
        ),
        sa.Column("token_hash", sa.Text(), nullable=False, unique=True),
        sa.Column("device_label", sa.Text(), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_auth_session_user_id", "auth_session", ["user_id"])

    op.create_table(
        "firm",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "business_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("business.id"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("short_code", sa.Text(), nullable=False),
        sa.Column("aliases", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.UniqueConstraint("business_id", "short_code", name="uq_firm_business_code"),
    )
    op.create_index("ix_firm_business_id", "firm", ["business_id"])

    op.create_table(
        "firm_counter",
        sa.Column(
            "firm_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("firm.id"), primary_key=True
        ),
        sa.Column("last_txn_no", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )

    op.create_table(
        "party",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "business_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("business.id"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("aliases", sa.JSON(), nullable=False),
        sa.Column("locality", sa.Text(), nullable=True),
        sa.Column("phone_enc", sa.Text(), nullable=True),
        sa.Column("phone_last4", sa.Text(), nullable=True),
        sa.Column("notes_enc", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )
    op.create_index("ix_party_business_id", "party", ["business_id"])
    op.create_index("ix_party_business_active", "party", ["business_id", "is_active"])

    op.create_table(
        "product",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "business_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("business.id"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("aliases", sa.JSON(), nullable=False),
        sa.Column("category", sa.Text(), nullable=True),
        sa.Column("dimension", sa.Text(), nullable=False),
        sa.Column("display_unit", sa.Text(), nullable=False),
        sa.Column("is_loose", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "reorder_level_base", sa.BigInteger(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )
    op.create_index("ix_product_business_id", "product", ["business_id"])

    op.create_table(
        "product_pack",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "product_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("product.id"), nullable=False
        ),
        sa.Column("pack_code", sa.Text(), nullable=False),
        sa.Column("size_base", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("product_id", "pack_code", name="uq_product_pack_code"),
    )
    op.create_index("ix_product_pack_product_id", "product_pack", ["product_id"])

    op.create_table(
        "draft_session",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "business_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("business.id"),
            nullable=False,
        ),
        sa.Column(
            "firm_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("firm.id"), nullable=False
        ),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("draft", sa.JSON(), nullable=False),
        sa.Column(
            "party_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("party.id"), nullable=True
        ),
        sa.Column("committed_txn_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_by_auth_session", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_draft_session_business_id", "draft_session", ["business_id"])
    op.create_index("ix_draft_session_firm_status", "draft_session", ["firm_id", "status"])

    op.create_table(
        "draft_event",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "session_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("draft_session.id"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("ops", sa.JSON(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("utterance_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.UniqueConstraint("session_id", "seq", name="uq_draft_event_session_seq"),
    )
    op.create_index("ix_draft_event_session_id", "draft_event", ["session_id"])

    op.create_table(
        "clarification",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "business_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("business.id"),
            nullable=False,
        ),
        sa.Column(
            "firm_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("firm.id"), nullable=False
        ),
        sa.Column(
            "session_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("draft_session.id"),
            nullable=True,
        ),
        sa.Column("auth_session_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'OPEN'")),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_clarification_business_id", "clarification", ["business_id"])
    op.create_index("ix_clarification_session_status", "clarification", ["session_id", "status"])
    op.create_index("ix_clarification_auth_status", "clarification", ["auth_session_id", "status"])

    op.create_table(
        "utterance",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "business_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("business.id"),
            nullable=False,
        ),
        sa.Column(
            "firm_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("firm.id"), nullable=False
        ),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("speech_source", sa.Text(), nullable=False),
        sa.Column("stt_confidence", sa.Float(), nullable=True),
        sa.Column("client_request_id", sa.Text(), nullable=False),
        sa.UniqueConstraint("business_id", "client_request_id", name="uq_utterance_client_req"),
    )
    op.create_index("ix_utterance_business_id", "utterance", ["business_id"])

    op.create_table(
        "transaction",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "business_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("business.id"),
            nullable=False,
        ),
        sa.Column(
            "firm_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("firm.id"), nullable=False
        ),
        sa.Column(
            "party_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("party.id"), nullable=True
        ),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("txn_no", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'POSTED'")),
        sa.Column("total_paise", sa.BigInteger(), nullable=False),
        sa.Column(
            "reverses_txn_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("transaction.id"),
            nullable=True,
        ),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_user", postgresql.UUID(as_uuid=True), nullable=True),
        sa.UniqueConstraint("firm_id", "idempotency_key", name="uq_txn_firm_idemp"),
        sa.UniqueConstraint("firm_id", "txn_no", name="uq_txn_firm_no"),
    )
    op.create_index("ix_transaction_business_id", "transaction", ["business_id"])
    op.create_index("ix_txn_firm_confirmed", "transaction", ["firm_id", "confirmed_at"])

    op.create_table(
        "transaction_line",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "transaction_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("transaction.id"),
            nullable=False,
        ),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column(
            "product_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("product.id"), nullable=False
        ),
        sa.Column("entered_qty", sa.Numeric(14, 4), nullable=False),
        sa.Column("entered_unit", sa.Text(), nullable=False),
        sa.Column("qty_base", sa.BigInteger(), nullable=False),
        sa.Column("rate_paise", sa.BigInteger(), nullable=False),
        sa.Column("rate_unit", sa.Text(), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
    )
    op.create_index("ix_transaction_line_transaction_id", "transaction_line", ["transaction_id"])

    op.create_table(
        "payment_part",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "transaction_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("transaction.id"),
            nullable=False,
        ),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
    )
    op.create_index("ix_payment_part_transaction_id", "payment_part", ["transaction_id"])

    op.create_table(
        "ledger_entry",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "business_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("business.id"),
            nullable=False,
        ),
        sa.Column(
            "firm_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("firm.id"), nullable=False
        ),
        sa.Column(
            "party_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("party.id"), nullable=False
        ),
        sa.Column(
            "transaction_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("transaction.id"),
            nullable=False,
        ),
        sa.Column("entry_type", sa.Text(), nullable=False),
        sa.Column("amount_signed", sa.BigInteger(), nullable=False),
    )
    op.create_index("ix_ledger_entry_business_id", "ledger_entry", ["business_id"])
    op.create_index("ix_ledger_firm_party", "ledger_entry", ["firm_id", "party_id"])

    op.create_table(
        "stock_movement",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "business_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("business.id"),
            nullable=False,
        ),
        sa.Column(
            "firm_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("firm.id"), nullable=False
        ),
        sa.Column(
            "product_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("product.id"), nullable=False
        ),
        sa.Column(
            "transaction_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("transaction.id"),
            nullable=True,
        ),
        sa.Column("qty_base_signed", sa.BigInteger(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
    )
    op.create_index("ix_stock_movement_business_id", "stock_movement", ["business_id"])
    op.create_index("ix_stock_firm_product", "stock_movement", ["firm_id", "product_id"])

    op.create_table(
        "audit_log",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "business_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("business.id"),
            nullable=False,
        ),
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column("trace_id", sa.Text(), nullable=False),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("entity_type", sa.Text(), nullable=False),
        sa.Column("entity_id", sa.Text(), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("prev_hash", sa.Text(), nullable=False),
        sa.Column("hash", sa.Text(), nullable=False),
        sa.UniqueConstraint("business_id", "seq", name="uq_audit_business_seq"),
    )
    op.create_index("ix_audit_log_business_id", "audit_log", ["business_id"])

    op.create_table(
        "pipeline_run",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "business_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("business.id"),
            nullable=False,
        ),
        sa.Column(
            "firm_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("firm.id"), nullable=False
        ),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("utterance_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("trace_id", sa.Text(), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("steps", sa.JSON(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("llm_calls", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("cost_estimate", sa.Numeric(12, 6), nullable=False, server_default=sa.text("0")),
    )
    op.create_index("ix_pipeline_run_business_id", "pipeline_run", ["business_id"])
    op.create_index(
        "ix_pipeline_run_business_created", "pipeline_run", ["business_id", "created_at"]
    )

    op.create_table(
        "llm_call",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "run_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("pipeline_run.id"), nullable=True
        ),
        sa.Column(
            "business_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("business.id"),
            nullable=False,
        ),
        sa.Column("agent", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("system_prompt_sha", sa.Text(), nullable=False),
        sa.Column("user_prompt", sa.Text(), nullable=False),
        sa.Column("response", sa.Text(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("cost_estimate", sa.Numeric(12, 6), nullable=False, server_default=sa.text("0")),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
    )
    op.create_index("ix_llm_call_run_id", "llm_call", ["run_id"])
    op.create_index("ix_llm_call_business_id", "llm_call", ["business_id"])

    op.create_table(
        "sync_op",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "business_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("business.id"),
            nullable=False,
        ),
        sa.Column("client_op_id", sa.Text(), nullable=False),
        sa.Column("device_id", sa.Text(), nullable=False),
        sa.Column("result", sa.Text(), nullable=False),
        sa.Column("response", sa.JSON(), nullable=False),
        sa.UniqueConstraint("business_id", "client_op_id", name="uq_sync_op_client"),
    )
    op.create_index("ix_sync_op_business_id", "sync_op", ["business_id"])

    # Analytics schema + security_barrier views
    op.execute("CREATE SCHEMA IF NOT EXISTS analytics;")

    op.execute("""
        CREATE OR REPLACE VIEW analytics.v_firms WITH (security_barrier) AS
        SELECT id AS firm_id, name AS firm_name
        FROM firm
        WHERE is_active = true
          AND business_id = NULLIF(current_setting('app.business_id', true), '')::uuid;
    """)

    op.execute("""
        CREATE OR REPLACE VIEW analytics.v_parties WITH (security_barrier) AS
        SELECT id AS party_id, name AS party_name, locality, kind AS party_kind
        FROM party
        WHERE is_active = true
          AND business_id = NULLIF(current_setting('app.business_id', true), '')::uuid;
    """)

    op.execute("""
        CREATE OR REPLACE VIEW analytics.v_products WITH (security_barrier) AS
        SELECT id AS product_id, name AS product_name, category, dimension, display_unit
        FROM product
        WHERE is_active = true
          AND business_id = NULLIF(current_setting('app.business_id', true), '')::uuid;
    """)

    op.execute("""
        CREATE OR REPLACE VIEW analytics.v_transactions WITH (security_barrier) AS
        SELECT
            t.id AS txn_id,
            t.txn_no,
            t.firm_id,
            f.name AS firm_name,
            t.kind,
            t.status,
            (t.status = 'POSTED' AND t.kind <> 'REVERSAL') AS is_effective,
            t.confirmed_at,
            (t.confirmed_at AT TIME ZONE 'Asia/Kolkata')::date AS confirmed_date,
            t.party_id,
            p.name AS party_name,
            ROUND(t.total_paise / 100.0, 2) AS total_rupees
        FROM transaction t
        JOIN firm f ON f.id = t.firm_id
        LEFT JOIN party p ON p.id = t.party_id
        WHERE t.business_id = NULLIF(current_setting('app.business_id', true), '')::uuid;
    """)

    op.execute("""
        CREATE OR REPLACE VIEW analytics.v_transaction_lines WITH (security_barrier) AS
        SELECT
            tl.transaction_id AS txn_id,
            t.firm_id,
            f.name AS firm_name,
            t.kind,
            (t.status = 'POSTED' AND t.kind <> 'REVERSAL') AS is_effective,
            (t.confirmed_at AT TIME ZONE 'Asia/Kolkata')::date AS confirmed_date,
            t.party_id,
            p.name AS party_name,
            tl.product_id,
            pr.name AS product_name,
            pr.category,
            CASE
                WHEN pr.display_unit IN ('kg', 'l') THEN ROUND(tl.qty_base / 1000.0, 4)
                ELSE tl.qty_base::numeric
            END AS qty_in_display_unit,
            pr.display_unit,
            ROUND(tl.rate_paise / 100.0, 2) AS rate_rupees,
            tl.rate_unit,
            ROUND(tl.amount_paise / 100.0, 2) AS amount_rupees
        FROM transaction_line tl
        JOIN transaction t ON t.id = tl.transaction_id
        JOIN firm f ON f.id = t.firm_id
        JOIN product pr ON pr.id = tl.product_id
        LEFT JOIN party p ON p.id = t.party_id
        WHERE t.business_id = NULLIF(current_setting('app.business_id', true), '')::uuid;
    """)

    op.execute("""
        CREATE OR REPLACE VIEW analytics.v_payments WITH (security_barrier) AS
        SELECT
            pp.transaction_id AS txn_id,
            t.firm_id,
            f.name AS firm_name,
            t.kind,
            (t.status = 'POSTED' AND t.kind <> 'REVERSAL') AS is_effective,
            pp.mode,
            ROUND(pp.amount_paise / 100.0, 2) AS amount_rupees,
            (t.confirmed_at AT TIME ZONE 'Asia/Kolkata')::date AS confirmed_date
        FROM payment_part pp
        JOIN transaction t ON t.id = pp.transaction_id
        JOIN firm f ON f.id = t.firm_id
        WHERE t.business_id = NULLIF(current_setting('app.business_id', true), '')::uuid;
    """)

    op.execute("""
        CREATE OR REPLACE VIEW analytics.v_party_balances WITH (security_barrier) AS
        SELECT
            le.firm_id,
            f.name AS firm_name,
            le.party_id,
            p.name AS party_name,
            p.kind AS party_kind,
            ROUND(SUM(le.amount_signed) / 100.0, 2) AS balance_rupees,
            MAX(le.created_at) AS last_activity_at
        FROM ledger_entry le
        JOIN firm f ON f.id = le.firm_id
        JOIN party p ON p.id = le.party_id
        WHERE le.business_id = NULLIF(current_setting('app.business_id', true), '')::uuid
        GROUP BY le.firm_id, f.name, le.party_id, p.name, p.kind;
    """)

    op.execute("""
        CREATE OR REPLACE VIEW analytics.v_stock WITH (security_barrier) AS
        SELECT
            sm.firm_id,
            f.name AS firm_name,
            sm.product_id,
            pr.name AS product_name,
            pr.category,
            CASE
                WHEN pr.display_unit IN ('kg', 'l') THEN ROUND(SUM(sm.qty_base_signed) / 1000.0, 4)
                ELSE SUM(sm.qty_base_signed)::numeric
            END AS qty_in_display_unit,
            pr.display_unit
        FROM stock_movement sm
        JOIN firm f ON f.id = sm.firm_id
        JOIN product pr ON pr.id = sm.product_id
        WHERE sm.business_id = NULLIF(current_setting('app.business_id', true), '')::uuid
        GROUP BY sm.firm_id, f.name, sm.product_id, pr.name, pr.category, pr.display_unit;
    """)

    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lf_analytics') THEN
                CREATE ROLE lf_analytics NOLOGIN;
            END IF;
            EXECUTE format('GRANT lf_analytics TO %I', current_user);
            GRANT USAGE ON SCHEMA analytics TO lf_analytics;
            GRANT SELECT ON ALL TABLES IN SCHEMA analytics TO lf_analytics;
        EXCEPTION WHEN insufficient_privilege THEN
            RAISE NOTICE 'analytics.role_unavailable';
        END $$;
    """)


def downgrade() -> None:
    op.execute("DROP SCHEMA IF EXISTS analytics CASCADE;")
    for table in [
        "sync_op",
        "llm_call",
        "pipeline_run",
        "audit_log",
        "stock_movement",
        "ledger_entry",
        "payment_part",
        "transaction_line",
        "transaction",
        "utterance",
        "clarification",
        "draft_event",
        "draft_session",
        "product_pack",
        "product",
        "party",
        "firm_counter",
        "firm",
        "auth_session",
        "app_user",
        "business",
    ]:
        op.drop_table(table)
