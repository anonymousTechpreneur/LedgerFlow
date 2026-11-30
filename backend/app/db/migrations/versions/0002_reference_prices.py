"""Add optional catalogue reference prices.

Revision ID: 0002_reference_prices
Revises: 0001_initial
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_reference_prices"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("product", sa.Column("reference_purchase_paise", sa.BigInteger(), nullable=True))
    op.add_column("product", sa.Column("reference_sale_paise", sa.BigInteger(), nullable=True))
    op.add_column("product", sa.Column("reference_price_unit", sa.Text(), nullable=True))
    op.add_column("product", sa.Column("reference_price_source", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("product", "reference_price_source")
    op.drop_column("product", "reference_price_unit")
    op.drop_column("product", "reference_sale_paise")
    op.drop_column("product", "reference_purchase_paise")
