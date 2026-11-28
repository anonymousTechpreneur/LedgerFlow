"""Prompt context builder for the Intent Agent."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, Field

from app.domain.clarifications import Clarification
from app.domain.draft import Draft
from app.domain.matching import MatchCandidate
from app.domain.numbers_hi import NumericSpan
from app.domain.validation import ProductInfo
from app.modules.intelligence.shortlist import RefMap


class PromptContext(BaseModel):
    """Structured prompt context (balances, phones, and UUIDs excluded)."""

    selected_firm_ref: str
    firms: list[tuple[str, str]]
    active_session: str | None = None
    open_sessions: list[str] = Field(default_factory=list)
    pending_clarification: str | None = None
    products: list[str] = Field(default_factory=list)
    parties: list[str] = Field(default_factory=list)
    detected_numbers: list[str] = Field(default_factory=list)
    utterance: str


def build_prompt_context(
    utterance: str,
    selected_firm_id: UUID,
    firms: list[MatchCandidate],
    prods: list[MatchCandidate],
    parties: list[MatchCandidate],
    ref_map: RefMap,
    product_infos: dict[UUID, ProductInfo],
    active_draft: Draft | None,
    open_session_summaries: list[str],
    pending_clarification: Clarification | None,
    numbers: list[NumericSpan],
) -> PromptContext:
    """Build PromptContext with short refs and zero sensitive/financial history."""
    firm_inv = {v: k for k, v in ref_map.firms.items()}
    prod_inv = {v: k for k, v in ref_map.products.items()}
    party_inv = {v: k for k, v in ref_map.parties.items()}

    selected_ref = firm_inv.get(selected_firm_id, "F1")
    firm_pairs = [(firm_inv[f.id], f.label) for f in firms if f.id in firm_inv]

    active_str: str | None = None
    if active_draft is not None:
        p_label = active_draft.party.mention or "none"
        if active_draft.party.id and active_draft.party.id in party_inv:
            p_label = f"{party_inv[active_draft.party.id]} {p_label}"
        line_strs = []
        for ln in active_draft.lines:
            pref = prod_inv.get(ln.product.id, "") if ln.product.id else ""
            rate_str = f"@ ₹{ln.rate_paise / 100:.2f}" if ln.rate_paise is not None else ""
            line_strs.append(
                f"{ln.line_id} {pref} {ln.product.mention or ''} {ln.quantity or '?'} {ln.unit or ''} {rate_str}".strip()
            )
        active_str = f"{active_draft.kind.value} · party {p_label} · " + " | ".join(line_strs)

    prod_lines: list[str] = []
    for pr in prods:
        ref = prod_inv[pr.id]
        pinfo = product_infos.get(pr.id)
        aliases_str = ", ".join(pr.keys[1:5]) if len(pr.keys) > 1 else ""
        units_str = pinfo.units.display_unit if pinfo else ""
        packs_str = ", ".join(f"{pk.code.value.lower()}={pk.size_base}" for pk in pinfo.units.packs) if pinfo else ""
        prod_lines.append(f"{ref} {pr.label} | aliases: {aliases_str} | unit: {units_str} | packs: {packs_str}")

    party_lines = [
        f"{party_inv[pt.id]} {pt.label}" for pt in parties if pt.id in party_inv
    ]
    num_lines = [f"{sp.value} ('{sp.raw}')" for sp in numbers]

    return PromptContext(
        selected_firm_ref=selected_ref,
        firms=firm_pairs,
        active_session=active_str,
        open_sessions=open_session_summaries,
        pending_clarification=pending_clarification.question if pending_clarification else None,
        products=prod_lines,
        parties=party_lines,
        detected_numbers=num_lines,
        utterance=utterance,
    )


def render_user_prompt(ctx: PromptContext) -> str:
    """Render PromptContext into delimited <context> and <utterance> blocks."""
    firms_str = " | ".join(f"{ref} {name}" for ref, name in ctx.firms)
    lines = [
        "<context>",
        f"selected_firm: {ctx.selected_firm_ref}",
        f"firms: {firms_str}",
        f"active_session: {ctx.active_session or 'none'}",
        f"open_sessions: {' ; '.join(ctx.open_sessions) if ctx.open_sessions else 'none'}",
        f"pending_clarification: {ctx.pending_clarification or 'none'}",
        "products:",
        *(ctx.products or ["(none)"]),
        "parties:",
        *(ctx.parties or ["(none)"]),
        f"detected_numbers: {', '.join(ctx.detected_numbers) if ctx.detected_numbers else 'none'}",
        "</context>",
        "<utterance>",
        ctx.utterance,
        "</utterance>",
    ]
    return "\n".join(lines)
