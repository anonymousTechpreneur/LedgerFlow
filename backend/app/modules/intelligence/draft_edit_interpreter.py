"""Interpret a narrowly scoped draft edit and ground it in the user's request."""

from __future__ import annotations

import json
import re
from uuid import UUID

from app.core.config import Settings
from app.domain.draft import Draft, DraftLine
from app.domain.numbers_hi import extract_numbers
from app.domain.text import normalize
from app.domain.units import canonical_unit
from app.modules.catalogue.match_index import BusinessMatchIndex
from app.modules.intelligence.grounding import _is_grounded
from app.modules.intelligence.lexicon import contains_negation
from app.modules.intelligence.ports import AgentRun, AgentRuntime, AgentTask
from app.modules.intelligence.schemas import (
    DraftEditInterpretation,
    EditLine,
    IntentEnvelope,
    Value,
)


def find_spoken_draft_target(
    text: str, draft: Draft, index: BusinessMatchIndex,
) -> tuple[str, DraftLine] | None:
    products = {product.id: product for product in index.products}
    matches: list[tuple[str, DraftLine]] = []
    for line in draft.lines:
        names = [line.line_id, line.product.mention or ""]
        if line.product.id in products:
            names.extend(products[line.product.id].keys)
        spoken = [
            normalize(name) for name in names
            if name and normalize(name)
            and re.search(rf"(?<!\w){re.escape(normalize(name))}(?!\w)", text)
        ]
        if spoken:
            matches.append((max(spoken, key=len), line))
    return matches[0] if len(matches) == 1 else None


async def interpret_draft_edit(
    runtime: AgentRuntime, settings: Settings, business_id: UUID, run_id: UUID,
    draft: Draft, index: BusinessMatchIndex, text: str,
) -> tuple[IntentEnvelope | None, AgentRun[DraftEditInterpretation] | None]:
    """Accept only a single grounded numeric edit to an explicitly named draft line."""
    text_norm = normalize(text)
    target = find_spoken_draft_target(text_norm, draft, index)
    spans = extract_numbers(text_norm)
    if target is None or len(spans) != 1 or contains_negation(text_norm):
        return None, None
    mention, line = target
    spoken_units = {
        unit for word in text_norm.split() if (unit := canonical_unit(word)) is not None
    }
    if spoken_units and spoken_units != {canonical_unit(line.rate_unit or line.unit or "")}:
        return None, None
    task = AgentTask(
        agent="intent",
        system_prompt=(
            "Determine whether the request explicitly changes the quantity or unit rate "
            "of the named item in the current draft. Do not treat questions, totals, "
            "payments or new items as edits. Return null fields when uncertain. "
            "Return the exact words identifying the field and the exact spoken number; "
            "never calculate or invent a number."
        ),
        user_prompt=json.dumps({"draft_item": mention, "request": text}, ensure_ascii=False),
        output_type=DraftEditInterpretation,
        timeout_s=settings.LLM_TIMEOUT_S,
        schema_retries=settings.LLM_SCHEMA_RETRIES,
    )
    run = await runtime.run(task, business_id, run_id=run_id)
    result = run.output
    if (
        result.field is None or result.value is None or not result.value_source
        or not result.field_source
    ):
        return None, run
    source = normalize(result.field_source)
    if not source or not re.search(rf"(?<!\w){re.escape(source)}(?!\w)", text_norm):
        return None, run
    other_field = "rate" if result.field == "quantity" else "quantity"
    if re.search(rf"(?<!\w){other_field}(?!\w)", text_norm):
        return None, run
    value = Value(value=result.value, source_text=result.value_source)
    if not _is_grounded(value, text_norm, spans):
        return None, run
    return IntentEnvelope(actions=[EditLine(
        line_ref=mention, field=result.field, to_value=value,
    )]), run
