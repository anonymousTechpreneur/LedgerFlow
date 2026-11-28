"""CLI tool to verify hash-chain integrity of audit_log for all businesses."""

from __future__ import annotations

import sys

from sqlalchemy import select

from app.core.config import get_settings
from app.db.engine import create_db_engine, create_session_factory
from app.db.models import Business
from app.modules.observability.audit import verify_business_audit_chain


def main() -> int:
    """Verify audit log hash chains and exit 0 if valid, 1 on tampering."""
    settings = get_settings()
    engine = create_db_engine(settings.DATABASE_URL)
    factory = create_session_factory(engine)
    failed = False
    with factory() as db:
        businesses = db.scalars(select(Business)).all()
        for biz in businesses:
            ok, count, err = verify_business_audit_chain(db, biz.id)
            if ok:
                print(f"OK business={biz.name} ({biz.id}) entries={count}")
            else:
                print(f"FAIL business={biz.name} ({biz.id}) error={err}")
                failed = True
    engine.dispose()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
