"""Deterministic translator from guarded IntentEnvelope to executable Commands."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from app.core.config import Settings
from app.domain.clarifications import Clarification, ClarificationKind, Option
from app.domain.draft import (
    AddLine,
    Draft,
    DraftOp,
    EntitySlot,
    MatchState,
    PaymentMode,
    PaymentPart,
    RemoveLine,
    SetAmount,
    SetParty,
    SetPayments,
    TxnKind,
    UpdateLine,
    resolve_line_ref,
)
from app.domain.matching import MatchCandidate, MatchStatus, decide, score
from app.domain.money import format_inr, parse_rupees
from app.domain.units import canonical_unit
from app.modules.catalogue.match_index import BusinessMatchIndex
from app.modules.intelligence.commands import (
    ApplyOpsCmd,
    AskClarificationCmd,
    CancelSessionCmd,
    Command,
    ConfirmSessionCmd,
    IgnoreCmd,
    NewSessionCmd,
    PauseSessionCmd,
    ResumeSessionCmd,
    RunFreeformQueryCmd,
    RunQueryCmd,
    UnclearCmd,
)
from app.modules.intelligence.schemas import (
    AddItems,
    AnswerClarification,
    Confirm,
    CreateTransaction,
    EditLine,
    IntentEnvelope,
    Item,
    Mention,
    NotForSystem,
    Pay,
    Query,
    RecordMoney,
    Reject,
    SessionControl,
    Unclear,
    UndoLast,
)
from app.modules.intelligence.schemas import (
    RemoveLine as RemoveLineIntent,
)
from app.modules.intelligence.schemas import (
    SetParty as SetPartyIntent,
)
from app.modules.intelligence.schemas import (
    SetPayments as SetPaymentsIntent,
)
from app.modules.intelligence.shortlist import RefMap


@dataclass
class OpenSessionInfo:
    """Lightweight open session metadata for translator routing."""

    id: UUID
    kind: TxnKind
    status: str
    version: int
    party_id: UUID | None
    party_label: str | None
    line_count: int
    has_content: bool


@dataclass
class TranslatorContext:
    """Pure snapshot passed into translate()."""

    selected_firm_id: UUID
    active_session: OpenSessionInfo | None
    active_draft: Draft | None
    open_sessions: list[OpenSessionInfo]
    open_clarification: Clarification | None
    index: BusinessMatchIndex
    ref_map: RefMap
    settings: Settings
    ungrounded_paths: set[str]


def _resolve_entity(
    mention: Mention | None,
    pool: tuple[MatchCandidate, ...],
    ref_lookup: dict[str, UUID],
    settings: Settings,
) -> EntitySlot:
    if mention is None:
        return EntitySlot()
    llm_id = ref_lookup.get(mention.ref) if mention.ref else None
    scored = score(mention.mention, pool, limit=10)
    decision = decide(
        scored,
        unique_min=settings.MATCH_UNIQUE_MIN,
        margin_min=settings.MATCH_MARGIN_MIN,
        option_min=settings.MATCH_OPTION_MIN,
    )
    if decision.status == MatchStatus.UNIQUE and decision.best is not None:
        if llm_id is None or llm_id == decision.best.candidate.id:
            return EntitySlot(
                id=decision.best.candidate.id,
                mention=mention.mention,
                state=MatchState.VERIFIED,
            )
        return EntitySlot(
            id=None,
            mention=mention.mention,
            options=[decision.best.candidate.id, llm_id],
        )
    if decision.status == MatchStatus.AMBIGUOUS:
        opt_ids = [o.candidate.id for o in decision.options]
        if llm_id is not None and llm_id not in opt_ids:
            opt_ids.append(llm_id)
        return EntitySlot(id=None, mention=mention.mention, options=opt_ids)
    if llm_id is not None:
        return EntitySlot(
            id=llm_id,
            mention=mention.mention,
            state=MatchState.LLM_UNVERIFIED,
        )
    return EntitySlot(id=None, mention=mention.mention)


def _item_to_add_op(item: Item, idx: int, prefix: str, ctx: TranslatorContext) -> AddLine:
    slot = _resolve_entity(item.product, ctx.index.products, ctx.ref_map.products, ctx.settings)
    ungrounded: list[str] = []
    if f"{prefix}[{idx}].quantity" in ctx.ungrounded_paths:
        ungrounded.append("quantity")
    if f"{prefix}[{idx}].rate" in ctx.ungrounded_paths:
        ungrounded.append("rate")

    qty_str = str(item.quantity.value) if item.quantity else None
    unit_str = canonical_unit(item.unit) or item.unit if item.unit else None
    rate_paise = parse_rupees(item.rate.value) if item.rate else None
    rate_unit = canonical_unit(item.rate_unit) or item.rate_unit if item.rate_unit else None
    return AddLine(
        product=slot,
        quantity=qty_str,
        unit=unit_str,
        rate_paise=rate_paise,
        rate_unit=rate_unit,
        ungrounded=ungrounded,
    )


def _pays_to_parts(payments: list[Pay]) -> list[PaymentPart]:
    return [
        PaymentPart(
            mode=PaymentMode(p.mode),
            amount_paise=parse_rupees(p.amount.value) if p.amount else None,
        )
        for p in payments
    ]


def translate(envelope: IntentEnvelope, ctx: TranslatorContext) -> list[Command]:
    """Translate a guarded IntentEnvelope into deterministic Commands."""
    commands: list[Command] = []
    pending_pause_id: UUID | None = None

    for act_idx, act in enumerate(envelope.actions):
        if isinstance(act, SessionControl):
            cmd = _translate_session_control(act, ctx)
            if isinstance(cmd, PauseSessionCmd):
                pending_pause_id = cmd.session_id
            commands.append(cmd)
        elif isinstance(act, CreateTransaction):
            cmds = _translate_create(act, act_idx, ctx, pending_pause_id)
            commands.extend(cmds)
            pending_pause_id = None
        elif isinstance(act, AddItems):
            ops: list[DraftOp] = [
                _item_to_add_op(it, i, f"actions[{act_idx}].items", ctx)
                for i, it in enumerate(act.items)
            ]
            if ctx.active_session is not None:
                commands.append(
                    ApplyOpsCmd(
                        session_id=ctx.active_session.id,
                        expected_version=ctx.active_session.version,
                        ops=ops,
                    )
                )
            else:
                commands.append(NewSessionCmd(firm_id=ctx.selected_firm_id, kind=TxnKind.SALE, ops=ops))
        elif isinstance(act, EditLine):
            commands.append(_translate_edit_line(act, ctx))
        elif isinstance(act, RemoveLineIntent):
            commands.append(_translate_remove_line(act, ctx))
        elif isinstance(act, SetPartyIntent):
            if ctx.active_session is not None:
                slot = _resolve_entity(act.party, ctx.index.parties, ctx.ref_map.parties, ctx.settings)
                commands.append(
                    ApplyOpsCmd(
                        session_id=ctx.active_session.id,
                        expected_version=ctx.active_session.version,
                        ops=[SetParty(party=slot)],
                    )
                )
        elif isinstance(act, SetPaymentsIntent):
            if ctx.active_session is not None:
                commands.append(
                    ApplyOpsCmd(
                        session_id=ctx.active_session.id,
                        expected_version=ctx.active_session.version,
                        ops=[SetPayments(parts=_pays_to_parts(act.payments))],
                    )
                )
        elif isinstance(act, RecordMoney):
            commands.append(_translate_record_money(act, ctx))
        elif isinstance(act, Query):
            commands.append(_translate_query(act, ctx))
        elif isinstance(act, Confirm) and ctx.active_session is not None:
            commands.append(
                ConfirmSessionCmd(
                    session_id=ctx.active_session.id,
                    expected_version=ctx.active_session.version,
                )
            )
        elif isinstance(act, UndoLast):
            commands.append(UnclearCmd(message="Please reverse from History or specify transaction."))
        elif isinstance(act, NotForSystem):
            commands.append(IgnoreCmd(reason="Not addressed to LedgerFlow."))
        elif isinstance(act, Unclear):
            commands.append(UnclearCmd(message="Sorry, please say that again or type it."))
        elif isinstance(act, (Reject, AnswerClarification)):
            pass

    return commands


def _translate_create(
    act: CreateTransaction,
    act_idx: int,
    ctx: TranslatorContext,
    pending_pause_id: UUID | None,
) -> list[Command]:
    if act.firm is not None:
        firm_slot = _resolve_entity(act.firm, ctx.index.firms, ctx.ref_map.firms, ctx.settings)
        if firm_slot.id is not None and firm_slot.id != ctx.selected_firm_id:
            firm_label = next((f.label for f in ctx.index.firms if f.id == firm_slot.id), act.firm.mention)
            clar = Clarification(
                kind=ClarificationKind.CONFIRM_ACTION,
                question=f"Switch to {firm_label}?",
                options=[
                    Option(key="yes", label=f"Yes, switch to {firm_label}", value="yes"),
                    Option(key="no", label="No, stay on current firm", value="no"),
                ],
                resume={
                    "type": "SWITCH_FIRM",
                    "firm_id": str(firm_slot.id),
                    "envelope": {"actions": [act.model_dump(mode="json")]},
                },
            )
            return [AskClarificationCmd(clarification=clar)]

    ops: list[DraftOp] = []
    party_slot = _resolve_entity(act.party, ctx.index.parties, ctx.ref_map.parties, ctx.settings)
    if act.party is not None:
        ops.append(SetParty(party=party_slot))
    for i, it in enumerate(act.items):
        ops.append(_item_to_add_op(it, i, f"actions[{act_idx}].items", ctx))
    if act.payments:
        ops.append(SetPayments(parts=_pays_to_parts(act.payments)))

    if (
        ctx.active_session is not None
        and not ctx.active_session.has_content
        and ctx.active_session.kind.value == act.kind
    ):
        return [
            ApplyOpsCmd(
                session_id=ctx.active_session.id,
                expected_version=ctx.active_session.version,
                ops=ops,
            )
        ]

    pause_id = pending_pause_id
    if pause_id is None and ctx.active_session is not None and ctx.active_session.has_content:
        pause_id = ctx.active_session.id

    return [
        NewSessionCmd(
            firm_id=ctx.selected_firm_id,
            kind=TxnKind(act.kind),
            ops=ops,
            pause_session_id=pause_id,
        )
    ]


def _translate_edit_line(act: EditLine, ctx: TranslatorContext) -> Command:
    if ctx.active_session is None or ctx.active_draft is None:
        return UnclearCmd(message="No active order to edit.")

    resolved = resolve_line_ref(ctx.active_draft, act.line_ref)
    if isinstance(resolved, list):
        if not resolved:
            return UnclearCmd(message=f"Could not find item '{act.line_ref}' in this order.")
        options = [Option(key=str(i + 1), label=lid, value=lid) for i, lid in enumerate(resolved)]
        return AskClarificationCmd(
            session_id=ctx.active_session.id,
            clarification=Clarification(
                kind=ClarificationKind.CHOOSE_ONE,
                question="Which item did you want to edit?",
                options=options,
                resume={"type": "EDIT_LINE_PICK", "session_id": str(ctx.active_session.id)},
            ),
        )

    target_line = next((ln for ln in ctx.active_draft.lines if ln.line_id == resolved), None)
    if target_line is None:
        return UnclearCmd(message="Item not found.")

    if act.field == "quantity" and act.to_value is not None:
        if act.from_value is not None and target_line.quantity is not None:
            if str(act.from_value.value) != str(target_line.quantity):
                clar = Clarification(
                    kind=ClarificationKind.CONFIRM_ACTION,
                    question=f"Item quantity is {target_line.quantity}, not {act.from_value.value}. Change to {act.to_value.value}?",
                    options=[
                        Option(key="yes", label=f"Yes, change to {act.to_value.value}", value="yes"),
                        Option(key="no", label="No, keep as is", value="no"),
                    ],
                    resume={
                        "type": "FILL_ISSUE",
                        "session_id": str(ctx.active_session.id),
                        "line_id": resolved,
                        "new_qty": str(act.to_value.value),
                    },
                )
                return AskClarificationCmd(clarification=clar, session_id=ctx.active_session.id)
        return ApplyOpsCmd(
            session_id=ctx.active_session.id,
            expected_version=ctx.active_session.version,
            ops=[UpdateLine(line_id=resolved, quantity=str(act.to_value.value))],
        )

    if act.field == "rate" and act.to_value is not None:
        return ApplyOpsCmd(
            session_id=ctx.active_session.id,
            expected_version=ctx.active_session.version,
            ops=[UpdateLine(line_id=resolved, rate_paise=parse_rupees(act.to_value.value))],
        )

    if act.field == "unit" and act.to_text:
        canon = canonical_unit(act.to_text) or act.to_text
        return ApplyOpsCmd(
            session_id=ctx.active_session.id,
            expected_version=ctx.active_session.version,
            ops=[UpdateLine(line_id=resolved, unit=canon)],
        )

    return UnclearCmd(message="Could not apply that edit.")


def _translate_remove_line(act: RemoveLineIntent, ctx: TranslatorContext) -> Command:
    if ctx.active_session is None or ctx.active_draft is None:
        return UnclearCmd(message="No active order.")
    resolved = resolve_line_ref(ctx.active_draft, act.line_ref)
    if isinstance(resolved, list) or not resolved:
        return UnclearCmd(message=f"Could not find item '{act.line_ref}' to remove.")
    return ApplyOpsCmd(
        session_id=ctx.active_session.id,
        expected_version=ctx.active_session.version,
        ops=[RemoveLine(line_id=resolved)],
    )


def _translate_record_money(act: RecordMoney, ctx: TranslatorContext) -> Command:
    ops: list[DraftOp] = []
    if act.party is not None:
        slot = _resolve_entity(act.party, ctx.index.parties, ctx.ref_map.parties, ctx.settings)
        ops.append(SetParty(party=slot))
    if act.amount is not None:
        ops.append(SetAmount(amount_paise=parse_rupees(act.amount.value)))
    if act.mode is not None:
        ops.append(SetPayments(parts=[PaymentPart(mode=PaymentMode(act.mode))]))
    return NewSessionCmd(
        firm_id=ctx.selected_firm_id,
        kind=TxnKind(act.kind),
        ops=ops,
        pause_session_id=ctx.active_session.id if (ctx.active_session and ctx.active_session.has_content) else None,
    )


def _translate_session_control(act: SessionControl, ctx: TranslatorContext) -> Command:
    if act.action == "PAUSE" and ctx.active_session is not None:
        return PauseSessionCmd(session_id=ctx.active_session.id)
    if act.action == "CANCEL" and ctx.active_session is not None:
        return CancelSessionCmd(session_id=ctx.active_session.id)
    if act.action == "NEW":
        return NewSessionCmd(
            firm_id=ctx.selected_firm_id,
            kind=TxnKind.SALE,
            pause_session_id=ctx.active_session.id if (ctx.active_session and ctx.active_session.has_content) else None,
        )
    if act.action == "RESUME":
        if act.party is not None:
            slot = _resolve_entity(act.party, ctx.index.parties, ctx.ref_map.parties, ctx.settings)
            if slot.id is not None:
                matches = [s for s in ctx.open_sessions if s.party_id == slot.id]
                if len(matches) == 1:
                    return ResumeSessionCmd(session_id=matches[0].id)
            if slot.options:
                matches = [s for s in ctx.open_sessions if s.party_id in slot.options]
                if len(matches) == 1:
                    return ResumeSessionCmd(session_id=matches[0].id)
                if len(matches) > 1:
                    opts = [
                        Option(
                            key=str(i + 1),
                            label=f"{s.party_label or s.kind} ({format_inr(0) if not s.line_count else f'{s.line_count} lines'})",
                            value=str(s.id),
                        )
                        for i, s in enumerate(matches)
                    ]
                    return AskClarificationCmd(
                        clarification=Clarification(
                            kind=ClarificationKind.CHOOSE_ONE,
                            question="Which order to resume?",
                            options=opts,
                            resume={"type": "RESUME_SESSION"},
                        )
                    )
        paused = [s for s in ctx.open_sessions if s.status == "PAUSED"]
        if len(paused) == 1:
            return ResumeSessionCmd(session_id=paused[0].id)
        return UnclearCmd(message="No paused order found to resume.")
    return UnclearCmd(message="No active order.")


def _translate_query(act: Query, ctx: TranslatorContext) -> Command:
    if act.template == "FREEFORM":
        return RunFreeformQueryCmd(question=act.question)

    params: dict[str, object] = {"period": act.period or "THIS_MONTH"}
    if act.party is not None:
        slot = _resolve_entity(act.party, ctx.index.parties, ctx.ref_map.parties, ctx.settings)
        if slot.id is None and slot.options:
            party_map = {c.id: c.label for c in ctx.index.parties}
            opts = [
                Option(key=str(i + 1), label=party_map.get(oid, str(oid)), value=str(oid))
                for i, oid in enumerate(slot.options)
            ]
            return AskClarificationCmd(
                clarification=Clarification(
                    kind=ClarificationKind.CHOOSE_ONE,
                    question=f"Which {act.party.mention}?",
                    options=opts,
                    resume={"type": "RUN_QUERY", "template": act.template, "params": params, "fill": "party_id"},
                )
            )
        if slot.id is not None:
            params["party_id"] = str(slot.id)
    if act.product is not None:
        slot = _resolve_entity(act.product, ctx.index.products, ctx.ref_map.products, ctx.settings)
        if slot.id is not None:
            params["product_id"] = str(slot.id)
    return RunQueryCmd(template=act.template, params=params)
