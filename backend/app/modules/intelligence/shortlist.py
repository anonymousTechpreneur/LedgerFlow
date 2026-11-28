"""Candidate shortlisting for compact, accurate Intent Agent prompts."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, Field

from app.domain.matching import MatchCandidate, score
from app.modules.catalogue.match_index import BusinessMatchIndex


class RefMap(BaseModel):
    """Server-side mapping from short prompt refs (P1, C1, F1) back to UUIDs."""

    products: dict[str, UUID] = Field(default_factory=dict)
    parties: dict[str, UUID] = Field(default_factory=dict)
    firms: dict[str, UUID] = Field(default_factory=dict)


def _ngrams(text_norm: str, max_n: int = 4) -> list[str]:
    words = text_norm.split()
    grams: list[str] = []
    for n in range(1, min(max_n, len(words)) + 1):
        for i in range(len(words) - n + 1):
            grams.append(" ".join(words[i : i + n]))
    return grams or ([text_norm] if text_norm else [])


def _best_candidates(
    grams: list[str],
    pool: tuple[MatchCandidate, ...],
    limit: int,
    always_include: set[UUID],
) -> list[MatchCandidate]:
    best_scores: dict[UUID, float] = {}
    by_id = {c.id: c for c in pool}
    for gram in grams:
        for item in score(gram, pool, limit=limit):
            prev = best_scores.get(item.candidate.id, -1.0)
            if item.score > prev:
                best_scores[item.candidate.id] = item.score

    ranked = sorted(best_scores.items(), key=lambda kv: -kv[1])
    selected: list[MatchCandidate] = []
    seen: set[UUID] = set()
    for uid in always_include:
        if uid in by_id and uid not in seen:
            selected.append(by_id[uid])
            seen.add(uid)
    for uid, _ in ranked:
        if len(selected) >= limit:
            break
        if uid not in seen and uid in by_id:
            selected.append(by_id[uid])
            seen.add(uid)
    return selected


def build_shortlist(
    text_norm: str,
    index: BusinessMatchIndex,
    max_products: int,
    max_parties: int,
    always_product_ids: set[UUID] | None = None,
    always_party_ids: set[UUID] | None = None,
) -> tuple[list[MatchCandidate], list[MatchCandidate], list[MatchCandidate], RefMap]:
    """Select top product/party candidates and all firms, assigning P/C/F refs."""
    grams = _ngrams(text_norm)
    prods = _best_candidates(grams, index.products, max_products, always_product_ids or set())
    parties = _best_candidates(grams, index.parties, max_parties, always_party_ids or set())
    firms = list(index.firms)

    ref_map = RefMap()
    for idx, pr in enumerate(prods, start=1):
        ref_map.products[f"P{idx}"] = pr.id
    for idx, pt in enumerate(parties, start=1):
        ref_map.parties[f"C{idx}"] = pt.id
    for idx, fm in enumerate(firms, start=1):
        ref_map.firms[f"F{idx}"] = fm.id

    return prods, parties, firms, ref_map
