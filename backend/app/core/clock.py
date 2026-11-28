"""Timezone-aware UTC and business-local clock utilities."""

from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo


class Clock:
    """Application clock returning UTC timestamps and local dates."""

    def __init__(self, tz_name: str = "Asia/Kolkata") -> None:
        self._tz = ZoneInfo(tz_name)

    def now_utc(self) -> datetime:
        """Return current timezone-aware UTC datetime."""
        return datetime.now(UTC)

    def today_local(self) -> date:
        """Return current calendar date in APP_TIMEZONE."""
        return self.now_utc().astimezone(self._tz).date()

    def to_local(self, dt: datetime) -> datetime:
        """Convert a timezone-aware datetime to APP_TIMEZONE."""
        return dt.astimezone(self._tz)
