"""In-memory deterministic fuzzy matching using rapidfuzz and phonetic match keys."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from rapidfuzz import fuzz

from app.domain.text import match_key


@dataclass(frozen=True)
class MatchCandidate:
    """Indexable entity candidate with canonical label and searchable keys."""

    id: UUID
    label: str
    keys: tuple[str, ...]
    disambiguator: str | None = None


@dataclass(frozen=True)
class Scored:
    """Candidate paired with its best rapidfuzz score."""

    candidate: MatchCandidate
    score: float
    matched_key: str


class MatchStatus(StrEnum):
    """Outcome of deterministic candidate decision."""

    UNIQUE = "UNIQUE"
    AMBIGUOUS = "AMBIGUOUS"
    NONE = "NONE"


@dataclass(frozen=True)
class MatchDecision:
    """Decision from scoring candidates against configured thresholds."""

    status: MatchStatus
    best: Scored | None
    options: tuple[Scored, ...]


def score(
    mention: str,
    candidates: Sequence[MatchCandidate],
    limit: int = 10,
) -> list[Scored]:
    """Score a mention against candidates using rapidfuzz WRatio on phonetic keys."""
    m_key = match_key(mention)
    if not m_key:
        return []

    scored: list[Scored] = []
    for cand in candidates:
        best_score = -1.0
        best_key = ""
        for raw_key in cand.keys:
            c_key = match_key(raw_key)
            if not c_key:
                continue
            if m_key == c_key:
                val = 100.0
            else:
                w_val = float(fuzz.WRatio(m_key, c_key))
                t_val = 0.95 * float(fuzz.token_set_ratio(m_key, c_key)) if " " in m_key else 0.0
                val = max(w_val, t_val)
            if val > best_score:
                best_score = val
                best_key = raw_key
        if best_score >= 0.0:
            scored.append(Scored(candidate=cand, score=best_score, matched_key=best_key))

    scored.sort(key=lambda item: (-item.score, item.candidate.label))
    return scored[:limit]


def decide(
    scored: list[Scored],
    unique_min: float,
    margin_min: float,
    option_min: float,
) -> MatchDecision:
    """Classify scored candidates as UNIQUE, AMBIGUOUS, or NONE."""
    options = tuple(item for item in scored if item.score >= option_min)[:5]
    if not options:
        return MatchDecision(status=MatchStatus.NONE, best=None, options=())

    top = options[0]
    second_score = options[1].score if len(options) > 1 else 0.0
    if top.score >= unique_min and (top.score - second_score) >= margin_min:
        return MatchDecision(status=MatchStatus.UNIQUE, best=top, options=options)

    return MatchDecision(status=MatchStatus.AMBIGUOUS, best=None, options=options)
