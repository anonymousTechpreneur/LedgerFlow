"""Deterministic translator from guarded IntentEnvelope to executable Commands."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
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
from app.domain.money import parse_rupees
from app.domain.text import normalize
from app.domain.units import canonical_unit
from app.modules.catalogue.match_index import BusinessMatchIndex
from app.modules.intelligence.commands import (
    ApplyOpsCmd,
    AskClarificationCmd,
    CancelSessionCmd,
    Command,
    ConfirmSessionCmd,
    IgnoreCmd,
    NavigateCmd,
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
    CreateFirm,
    CreateParty,
    CreateProduct,
    CreateTransaction,
    EditLine,
    IntentEnvelope,
    Item,
    Mention,
    Navigate,
    NotForSystem,
    Pay,
    Query,
    RecordMoney,
    Reject,
    SessionControl,
    StartItem,
    SwitchFirm,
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
            exact = any(
                normalize(mention.mention) == normalize(key)
                for key in decision.best.candidate.keys
            )
            return EntitySlot(
                id=decision.best.candidate.id,
                mention=mention.mention,
                state=MatchState.VERIFIED if exact else MatchState.LLM_UNVERIFIED,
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
    if len(envelope.actions) != 1 and any(
        isinstance(action, (CreateParty, CreateProduct, CreateFirm, Navigate, SwitchFirm))
        for action in envelope.actions
    ):
        return [UnclearCmd(message="Please perform navigation or catalogue creation separately.")]
    if any(path.endswith(".party") for path in ctx.ungrounded_paths):
        return [
            UnclearCmd(
                message=(
                    "Which party is this for? Please say or type the full name."
                )
            )
        ]
    if any(path.endswith(".product") for path in ctx.ungrounded_paths):
        return [UnclearCmd(message="The product name was not clear. Please repeat it.")]
    if any(path.endswith(".firm") for path in ctx.ungrounded_paths):
        return [UnclearCmd(message="The firm name was not clear. Please repeat it.")]
    if any(path.endswith(".line_ref") for path in ctx.ungrounded_paths):
        return [UnclearCmd(message="Please specify which item you want to change.")]
    if any(path.endswith((".from_value", ".from_unit")) for path in ctx.ungrounded_paths):
        return [UnclearCmd(message="Please repeat the original quantity and unit.")]
    if any(".payments[" in path and path.endswith(".amount") for path in ctx.ungrounded_paths):
        return [UnclearCmd(message="Please repeat the payment amounts; they were not clear.")]
    if any(".payments[" in path and path.endswith(".mode") for path in ctx.ungrounded_paths):
        return [UnclearCmd(message="Please repeat the payment mode; it was not clear.")]
    commands: list[Command] = []
    pending_pause_id: UUID | None = None

    for act_idx, act in enumerate(envelope.actions):
        if isinstance(act, SessionControl):
            cmd = _translate_session_control(act, ctx)
            if isinstance(cmd, PauseSessionCmd):
                pending_pause_id = cmd.session_id
            commands.append(cmd)
        elif isinstance(act, (CreateParty, CreateProduct, CreateFirm)):
            entity = (
                "party" if isinstance(act, CreateParty)
                else "product" if isinstance(act, CreateProduct) else "firm"
            )
            commands.append(AskClarificationCmd(
                clarification=Clarification(
                    kind=ClarificationKind.PROVIDE_VALUE,
                    question=f"Enter the new {entity}'s full name.",
                    expects="TEXT",
                    resume={"type": f"CREATE_{entity.upper()}_NAME", "session_id": None},
                )
            ))
        elif isinstance(act, Navigate):
            if act.party is not None and act.product is not None:
                commands.append(UnclearCmd(message="Please open one party or product at a time."))
            elif act.product is not None:
                if f"actions[{act_idx}].product" in ctx.ungrounded_paths:
                    commands.append(UnclearCmd(message="The product name was not clear. Please repeat it."))
                elif act.destination != "INVENTORY":
                    commands.append(UnclearCmd(message="A product can only be opened in inventory."))
                else:
                    slot = _resolve_entity(act.product, ctx.index.products, ctx.ref_map.products, ctx.settings)
                    if slot.id is not None and slot.state != MatchState.LLM_UNVERIFIED:
                        commands.append(NavigateCmd(destination="INVENTORY", product_id=slot.id))
                    else:
                        choices = [slot.id] if slot.id else slot.options
                        candidates = [p for p in ctx.index.products if p.id in choices]
                        if not candidates:
                            commands.append(UnclearCmd(message="Could not identify that product."))
                        else:
                            commands.append(AskClarificationCmd(
                                clarification=Clarification(
                                    kind=ClarificationKind.CHOOSE_ONE,
                                    question=f"Which product should I open for '{act.product.mention}'?",
                                    options=[
                                        Option(
                                            key=str(i + 1),
                                            label=f"{p.label} ({p.disambiguator})"
                                            if p.disambiguator else p.label,
                                            value=str(p.id),
                                        )
                                        for i, p in enumerate(candidates)
                                    ],
                                    resume={"type": "NAVIGATE_PRODUCT"},
                                )
                            ))
            elif act.party is None:
                commands.append(NavigateCmd(destination=act.destination))
            elif act.destination != "BALANCES":
                commands.append(UnclearCmd(message="A party ledger can only be opened in balances."))
            else:
                slot = _resolve_entity(act.party, ctx.index.parties, ctx.ref_map.parties, ctx.settings)
                if slot.id is not None and slot.state != MatchState.LLM_UNVERIFIED:
                    commands.append(NavigateCmd(destination="BALANCES", party_id=slot.id))
                else:
                    choices = [slot.id] if slot.id else slot.options
                    candidates = [p for p in ctx.index.parties if p.id in choices]
                    if not candidates:
                        commands.append(UnclearCmd(message="Could not identify that party."))
                    else:
                        commands.append(AskClarificationCmd(
                            clarification=Clarification(
                                kind=ClarificationKind.CHOOSE_ONE,
                                question=f"Whose ledger should I open for '{act.party.mention}'?",
                                options=[
                                    Option(
                                        key=str(i + 1),
                                        label=f"{p.label} ({p.disambiguator})"
                                        if p.disambiguator else p.label,
                                        value=str(p.id),
                                    )
                                    for i, p in enumerate(candidates)
                                ],
                                resume={"type": "NAVIGATE_PARTY"},
                            )
                        ))
        elif isinstance(act, SwitchFirm):
            firms = ctx.index.firms
            if act.firm is not None:
                slot = _resolve_entity(act.firm, firms, ctx.ref_map.firms, ctx.settings)
                firm_ids = ([slot.id] if slot.id else slot.options)
                firms = tuple(firm for firm in firms if firm.id in firm_ids)
            if not firms:
                commands.append(UnclearCmd(message="No matching firm found. Choose a firm in Settings."))
            else:
                commands.append(AskClarificationCmd(
                    clarification=Clarification(
                        kind=ClarificationKind.CHOOSE_ONE,
                        question="Switch to which firm?",
                        options=[
                            Option(key=str(i + 1), label=firm.label, value=str(firm.id))
                            for i, firm in enumerate(firms)
                        ],
                        resume={"type": "SWITCH_FIRM"},
                    )
                ))
        elif isinstance(act, CreateTransaction):
            cmds = _translate_create(act, act_idx, ctx, pending_pause_id)
            commands.extend(cmds)
            pending_pause_id = None
        elif isinstance(act, StartItem):
            session = ctx.active_session
            if (
                session is None or session.kind not in (TxnKind.SALE, TxnKind.PURCHASE)
                or session.status not in ("DRAFT", "READY")
            ):
                commands.append(UnclearCmd(message="Open a sale or purchase before adding an item."))
            else:
                commands.append(ApplyOpsCmd(
                    session_id=session.id, expected_version=session.version,
                    ops=[AddLine(product=EntitySlot())],
                ))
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
                commands.append(UnclearCmd(message="Start a sale or purchase before adding items."))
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
            else:
                commands.append(UnclearCmd(message="Start an order before choosing its party."))
        elif isinstance(act, SetPaymentsIntent):
            if ctx.active_session is not None:
                if ctx.active_draft and len(ctx.active_draft.payments) > 1 and not act.replace_all:
                    commands.append(UnclearCmd(
                        message="There are multiple payment parts. Explicitly say replace all "
                        "payments and provide the replacement."
                    ))
                    continue
                commands.append(
                    ApplyOpsCmd(
                        session_id=ctx.active_session.id,
                        expected_version=ctx.active_session.version,
                        ops=[SetPayments(parts=_pays_to_parts(act.payments))],
                    )
                )
            else:
                commands.append(UnclearCmd(message="Start an order before setting its payment."))
        elif isinstance(act, RecordMoney):
            commands.append(_translate_record_money(act, ctx))
        elif isinstance(act, Query):
            commands.append(_translate_query(act, ctx))
        elif isinstance(act, Confirm):
            if ctx.active_session is not None:
                commands.append(
                    ConfirmSessionCmd(
                        session_id=ctx.active_session.id,
                        expected_version=ctx.active_session.version,
                    )
                )
            else:
                commands.append(UnclearCmd(message="There is no ready order to confirm."))
        elif isinstance(act, UndoLast):
            commands.append(UnclearCmd(message="Please reverse from History or specify transaction."))
        elif isinstance(act, NotForSystem):
            commands.append(IgnoreCmd(reason="Not addressed to LedgerFlow."))
        elif isinstance(act, Unclear):
            question = act.reason.strip()
            commands.append(UnclearCmd(
                message=question if question.endswith("?") else "Sorry, please say that again or type it."
            ))
        elif isinstance(act, (Reject, AnswerClarification)):
            commands.append(UnclearCmd(message="Please answer the current question separately."))

    unclear = next((command for command in commands if isinstance(command, UnclearCmd)), None)
    if unclear:
        return [unclear]
    if ctx.active_session is not None and ctx.active_session.status == "PAUSED" and any(
        isinstance(command, ApplyOpsCmd) and command.session_id == ctx.active_session.id
        for command in commands
    ):
        return [UnclearCmd(message="Resume this order before changing it.")]
    if len(commands) <= 1:
        return commands
    if all(isinstance(command, ApplyOpsCmd) for command in commands):
        updates = [command for command in commands if isinstance(command, ApplyOpsCmd)]
        first = updates[0]
        if all(
            update.session_id == first.session_id and update.expected_version == first.expected_version
            for update in updates
        ):
            return [ApplyOpsCmd(
                session_id=first.session_id,
                expected_version=first.expected_version,
                ops=[op for update in updates for op in update.ops],
            )]
    if (
        len(commands) == 2 and isinstance(commands[0], PauseSessionCmd)
        and isinstance(commands[1], NewSessionCmd)
        and commands[1].pause_session_id == commands[0].session_id
    ):
        return [commands[1]]
    return [UnclearCmd(message="Please perform these actions separately.")]


def _translate_create(
    act: CreateTransaction,
    act_idx: int,
    ctx: TranslatorContext,
    pending_pause_id: UUID | None,
) -> list[Command]:
    if act.firm is not None:
        firm_slot = _resolve_entity(act.firm, ctx.index.firms, ctx.ref_map.firms, ctx.settings)
        if firm_slot.id is None or firm_slot.state == MatchState.LLM_UNVERIFIED:
            return [UnclearCmd(message="Please select the intended firm and repeat the request.")]
        if firm_slot.id != ctx.selected_firm_id:
            firm_label = next((f.label for f in ctx.index.firms if f.id == firm_slot.id), act.firm.mention)
            return [UnclearCmd(message=f"Please switch to {firm_label} and repeat the request.")]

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

    if act.line_ref.upper() == "LAST" or any(
        line.line_id.upper() == act.line_ref.upper() for line in ctx.active_draft.lines
    ):
        resolved = resolve_line_ref(ctx.active_draft, act.line_ref)
    else:
        ref = normalize(act.line_ref)
        products = {candidate.id: candidate for candidate in ctx.index.products}
        matches = []
        for line in ctx.active_draft.lines:
            names = [line.product.mention or ""]
            if line.product.id in products:
                names.extend(products[line.product.id].keys)
            if ref and ref in {normalize(name) for name in names}:
                matches.append(line.line_id)
        resolved = matches[0] if len(matches) == 1 else matches
    if isinstance(resolved, list):
        if not resolved:
            return UnclearCmd(message=f"Could not find item '{act.line_ref}' in this order.")
        return UnclearCmd(message="More than one item matches. Specify its line ID.")

    target_line = next((ln for ln in ctx.active_draft.lines if ln.line_id == resolved), None)
    if target_line is None:
        return UnclearCmd(message="Item not found.")

    if act.field == "quantity" and act.to_value is not None:
        if act.from_unit and canonical_unit(act.from_unit) != canonical_unit(target_line.unit or ""):
            return UnclearCmd(message="The stated unit does not match the order. Please check it.")
        if act.from_value is not None:
            if target_line.quantity is None or act.from_value.value != Decimal(target_line.quantity):
                return UnclearCmd(
                    message="The stated original quantity does not match this item. "
                    "Please check the current quantity and repeat the change."
                )
        return ApplyOpsCmd(
            session_id=ctx.active_session.id,
            expected_version=ctx.active_session.version,
            ops=[UpdateLine(
                line_id=resolved, quantity=str(act.to_value.value),
                ungrounded=[field for field in target_line.ungrounded if field != "quantity"],
            )],
        )

    if act.field == "rate" and act.to_value is not None:
        if act.from_value is not None and (
            target_line.rate_paise is None
            or parse_rupees(act.from_value.value) != target_line.rate_paise
        ):
            return UnclearCmd(
                message="The stated original rate does not match this item. "
                "Please check the current rate and repeat the change."
            )
        return ApplyOpsCmd(
            session_id=ctx.active_session.id,
            expected_version=ctx.active_session.version,
            ops=[UpdateLine(
                line_id=resolved, rate_paise=parse_rupees(act.to_value.value),
                ungrounded=[field for field in target_line.ungrounded if field != "rate"],
            )],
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
        if act.party is None and ctx.active_session is not None and ctx.active_session.status == "PAUSED":
            return ResumeSessionCmd(session_id=ctx.active_session.id)
        if act.party is not None:
            slot = _resolve_entity(act.party, ctx.index.parties, ctx.ref_map.parties, ctx.settings)
            matches: list[OpenSessionInfo] = []
            if slot.id is not None and slot.state != MatchState.LLM_UNVERIFIED:
                matches = [s for s in ctx.open_sessions if s.party_id == slot.id]
                if len(matches) == 1:
                    return ResumeSessionCmd(session_id=matches[0].id)
            elif slot.id is not None:
                matches = [s for s in ctx.open_sessions if s.party_id == slot.id]
            elif slot.options:
                matches = [s for s in ctx.open_sessions if s.party_id in slot.options]
            if matches:
                return _choose_session_to_resume(matches, ctx)
            return UnclearCmd(message=f"Could not identify an order for '{act.party.mention}'.")
        paused = [s for s in ctx.open_sessions if s.status == "PAUSED"]
        if len(paused) == 1:
            return ResumeSessionCmd(session_id=paused[0].id)
        if paused:
            return _choose_session_to_resume(paused, ctx)
        return UnclearCmd(message="No paused order found to resume.")
    return UnclearCmd(message="No active order.")


def _choose_session_to_resume(
    sessions: list[OpenSessionInfo], ctx: TranslatorContext,
) -> AskClarificationCmd:
    return AskClarificationCmd(
        clarification=Clarification(
            kind=ClarificationKind.CHOOSE_ONE,
            question="Which order should I resume?",
            options=[
                Option(
                    key=str(i + 1),
                    label=f"{s.party_label or 'No party'} - {s.kind.value} - "
                          f"{s.line_count} items - {str(s.id)[:8]}",
                    value=str(s.id),
                )
                for i, s in enumerate(sessions)
            ],
            resume={
                "type": "RESUME_SESSION",
                "party_names": {
                    str(i + 1): next(
                        (party.label for party in ctx.index.parties if party.id == session.party_id),
                        None,
                    )
                    for i, session in enumerate(sessions)
                },
            },
        )
    )


def _translate_query(act: Query, ctx: TranslatorContext) -> Command:
    if act.template == "FREEFORM":
        return RunFreeformQueryCmd(question=act.question)

    if act.party is not None and act.template not in ("PARTY_BALANCE", "PARTY_STATEMENT", "TXN_SEARCH"):
        return UnclearCmd(message="This report cannot be filtered by party. Please rephrase the question.")
    if act.product is not None and act.template not in ("STOCK_LEVEL", "LOW_STOCK"):
        return UnclearCmd(message="This report cannot be filtered by product. Please rephrase the question.")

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
            if slot.state == MatchState.LLM_UNVERIFIED:
                return UnclearCmd(message=f"Please select the party for '{act.party.mention}'.")
            params["party_id"] = str(slot.id)
        else:
            return UnclearCmd(message=f"Could not identify party '{act.party.mention}'.")
    if act.product is not None:
        slot = _resolve_entity(act.product, ctx.index.products, ctx.ref_map.products, ctx.settings)
        if slot.id is None and slot.options:
            product_map = {c.id: c.label for c in ctx.index.products}
            opts = [
                Option(key=str(i + 1), label=product_map.get(oid, str(oid)), value=str(oid))
                for i, oid in enumerate(slot.options)
            ]
            return AskClarificationCmd(
                clarification=Clarification(
                    kind=ClarificationKind.CHOOSE_ONE,
                    question=f"Which {act.product.mention}?",
                    options=opts,
                    resume={
                        "type": "RUN_QUERY", "template": act.template,
                        "params": params, "fill": "product_id",
                    },
                )
            )
        if slot.id is not None:
            if slot.state == MatchState.LLM_UNVERIFIED:
                return UnclearCmd(message=f"Please select the product for '{act.product.mention}'.")
            params["product_id"] = str(slot.id)
        else:
            return UnclearCmd(message=f"Could not identify product '{act.product.mention}'.")
    return RunQueryCmd(template=act.template, params=params)
