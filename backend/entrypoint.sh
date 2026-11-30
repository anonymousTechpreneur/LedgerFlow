#!/bin/sh
set -eu

echo "Waiting for database..."
uv run --no-sync python -c "
import time, sys
from sqlalchemy import create_engine, text
from app.core.config import get_settings

settings = get_settings()
for i in range(30):
    try:
        engine = create_engine(settings.DATABASE_URL)
        with engine.connect() as conn:
            conn.execute(text('SELECT 1'))
        engine.dispose()
        print('Database ready.')
        sys.exit(0)
    except Exception as exc:
        time.sleep(1)
print('Database connection timed out.')
sys.exit(1)
"

echo "Running migrations..."
uv run --no-sync alembic upgrade head || true

echo "Running seed check..."
uv run --no-sync python -m app.db.seed.loader || true

echo "Starting API server..."
exec uv run --no-sync uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips="${TRUSTED_PROXIES:-*}"
