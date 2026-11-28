"""Per-business in-memory MatchIndex with versioned invalidation."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from uuid import UUID

from app.domain.matching import MatchCandidate


@dataclass(frozen=True)
class BusinessMatchIndex:
    """In-memory candidate lists for fast rapidfuzz matching."""

    version: int
    firms: tuple[MatchCandidate, ...]
    parties: tuple[MatchCandidate, ...]
    products: tuple[MatchCandidate, ...]


class MatchIndexCache:
    """Thread-safe per-business versioned cache of MatchCandidates."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._versions: dict[UUID, int] = {}
        self._cache: dict[UUID, BusinessMatchIndex] = {}

    def bump_version(self, business_id: UUID) -> int:
        """Increment catalogue version for a business and invalidate cached index."""
        with self._lock:
            new_ver = self._versions.get(business_id, 0) + 1
            self._versions[business_id] = new_ver
            self._cache.pop(business_id, None)
            return new_ver

    def get(self, business_id: UUID) -> BusinessMatchIndex | None:
        """Return cached index if its version matches current business version."""
        with self._lock:
            ver = self._versions.get(business_id, 0)
            entry = self._cache.get(business_id)
            if entry is not None and entry.version == ver:
                return entry
            return None

    def put(
        self,
        business_id: UUID,
        firms: tuple[MatchCandidate, ...],
        parties: tuple[MatchCandidate, ...],
        products: tuple[MatchCandidate, ...],
    ) -> BusinessMatchIndex:
        """Store freshly built index at the current business version."""
        with self._lock:
            ver = self._versions.get(business_id, 0)
            entry = BusinessMatchIndex(
                version=ver,
                firms=firms,
                parties=parties,
                products=products,
            )
            self._cache[business_id] = entry
            return entry
