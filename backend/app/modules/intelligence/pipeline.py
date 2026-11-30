"""UtterancePipeline: 11-step cost-aware orchestration from text to Outcome."""

from __future__ import annotations

import re
import time
import uuid
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import (
    DomainError,
    LedgerFlowError,
    LLMFailedError,
    LLMNotConfiguredError,
    NeedsAckError,
)
from app.core.logging import get_logger
from app.core.tracing import get_trace_id, step
from app.db.models import ClarificationRow, DraftSession, Firm, Party, Utterance
from app.domain.clarifications import Clarification, ClarificationKind, Option, from_issue
from app.domain.draft import (
    AddLine,
    Draft,
    EntitySlot,
    MatchState,
    PaymentMode,
    PaymentPart,
    SetAmount,
    SetParty,
    SetPayments,
    TxnKind,
    UpdateLine,
)
from app.domain.issues import IssueCode
from app.domain.money import parse_rupees
from app.domain.numbers_hi import extract_numbers, parse_number
from app.domain.session_states import SessionEvent
from app.domain.text import normalize
from app.domain.units import GLOBAL_UNITS, canonical_unit
from app.modules.auth.schemas import Principal
from app.modules.catalogue.schemas import FirmCreate, PartyCreate, ProductCreate
from app.modules.catalogue.service import CatalogueService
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
from app.modules.intelligence.context import build_prompt_context, render_user_prompt
from app.modules.intelligence.clarification_interpreter import interpret_clarification
from app.modules.intelligence.draft_edit_interpreter import (
    find_spoken_draft_target, interpret_draft_edit,
)
from app.modules.intelligence.fast_path import try_fast_path
from app.modules.intelligence.grounding import apply_guards
from app.modules.intelligence.ports import AgentRuntime, AgentTask
from app.modules.intelligence.schemas import (
    AnswerClarification,
    EditLine,
    IntentEnvelope,
    Unclear,
)
from app.modules.intelligence.schemas import (
    SetPayments as SetPaymentsIntent,
)
from app.modules.intelligence.shortlist import RefMap, build_shortlist
from app.modules.intelligence.translator import OpenSessionInfo, TranslatorContext, translate
from app.modules.ledger.commit_service import CommitService
from app.modules.ledger.schemas import TransactionView
from app.modules.observability.run_recorder import RunRecorder
from app.modules.sessions.repository import SessionRepository
from app.modules.sessions.schemas import ClarificationView, SessionView
from app.modules.sessions.service import SessionService

log = get_logger(__name__)
_SYSTEM_PROMPT_PATH = Path(__file__).parent / "prompts" / "intent_system.md"


def _apply_explicit_line_total(commands: list[Command], text_norm: str) -> None:
    """Derive a per-unit rate only for an unambiguous single-item total."""
    if len(commands) != 1 or not isinstance(commands[0], NewSessionCmd):
        return
    lines = [op for op in commands[0].ops if isinstance(op, AddLine)]
    if len(lines) != 1:
        return
    line = lines[0]
    spans = extract_numbers(text_norm)
    totals = [
        span for span in spans
        if re.match(r"\s+(?:rupaye|rupees?)\s+(?:me|mein|men|mem)\b", text_norm[span.end:])
    ]
    if len(totals) != 1:
        return
    line.rate_paise = None
    line.rate_unit = None
    if "rate" not in line.ungrounded:
        line.ungrounded.append("rate")
    if (
        len(spans) != 2 or line.quantity is None or "quantity" in line.ungrounded
        or not line.unit or canonical_unit(line.unit) not in GLOBAL_UNITS
    ):
        return
    quantity = Decimal(line.quantity)
    other = next((span for span in spans if span is not totals[0]), None)
    if not quantity.is_finite() or quantity <= 0 or other is None or other.value != quantity:
        return
    parties = [op.party for op in commands[0].ops if isinstance(op, SetParty)]
    if len(parties) > 1 or not line.product.mention:
        return
    subject = ""
    if parties:
        if not parties[0].mention:
            return
        subject = rf"{re.escape(normalize(parties[0].mention))}\s+ne\s+"
    match = re.fullmatch(
        rf"{subject}{re.escape(totals[0].raw)}\s+rupaye\s+(?:me|mein|men|mem)\s+"
        rf"{re.escape(other.raw)}\s+(?P<unit>\w+)\s+"
        rf"{re.escape(normalize(line.product.mention))}\s+(?:liye|liya)",
        text_norm,
    )
    if not match or canonical_unit(match["unit"]) != canonical_unit(line.unit):
        return
    if parties:
        commands[0].kind = TxnKind.SALE
    try:
        total_paise = parse_rupees(totals[0].value)
    except DomainError:
        return
    rate = Decimal(total_paise) / quantity
    if rate != rate.to_integral_value() or rate > 2**63 - 1:
        return
    line.rate_paise = int(rate)
    line.rate_unit = canonical_unit(line.unit)
    line.ungrounded.remove("rate")


class QueryExecutorPort(Protocol):
    """Protocol for running deterministic and freeform queries from the pipeline."""

    def run_template(
        self, business_id: UUID, firm_id: UUID, template: str, params: dict[str, Any]
    ) -> dict[str, Any]: ...

    async def run_freeform(
        self, business_id: UUID, firm_id: UUID, question: str, run_id: UUID | None = None
    ) -> dict[str, Any]: ...


class UtteranceRequest(BaseModel):
    """Incoming spoken/typed utterance request."""

    text: str = Field(min_length=1, max_length=500)
    speech_source: str = "wispr_dictation"
    stt_confidence: float | None = None
    active_session_id: UUID | None = None
    active_session_version: int | None = None
    client_request_id: str = Field(min_length=8, max_length=64)


class UtteranceOutcome(StrEnum):
    """Possible pipeline outcomes."""

    DRAFT_UPDATED = "DRAFT_UPDATED"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    READY_TO_CONFIRM = "READY_TO_CONFIRM"
    COMMITTED = "COMMITTED"
    REVERSED = "REVERSED"
    QUERY_ANSWERED = "QUERY_ANSWERED"
    SESSION_CHANGED = "SESSION_CHANGED"
    NAVIGATED = "NAVIGATED"
    IGNORED = "IGNORED"
    LLM_NOT_CONFIGURED = "LLM_NOT_CONFIGURED"
    NOT_UNDERSTOOD = "NOT_UNDERSTOOD"
    FAILED = "FAILED"


class NavigationEffect(BaseModel):
    """Validated client navigation and optional selected firm."""

    destination: Literal["HOME", "BALANCES", "INVENTORY", "HISTORY", "REPORTS", "SETTINGS"]
    firm_id: UUID | None = None
    party_id: UUID | None = None
    product_id: UUID | None = None


class UtteranceResult(BaseModel):
    """Full response from POST /utterances or POST /clarifications/{id}/answer."""

    run_id: UUID
    trace_id: str
    outcome: UtteranceOutcome
    messages: list[dict[str, str]] = Field(default_factory=list)
    active_session: SessionView | None = None
    clarification: ClarificationView | None = None
    answer: dict[str, Any] | None = None
    transaction: TransactionView | None = None
    transcript: dict[str, Any] | None = None
    llm_used: bool = False
    navigation: NavigationEffect | None = None


class UtterancePipeline:
    """Executes the 11-step utterance pipeline and clarification answers."""

    def __init__(
        self,
        db: Session,
        settings: Settings,
        clock: Clock,
        catalogue: CatalogueService,
        sessions: SessionService,
        commit_svc: CommitService,
        runtime: AgentRuntime,
        query_svc: QueryExecutorPort | None = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._clock = clock
        self._catalogue = catalogue
        self._sessions = sessions
        self._session_repo = SessionRepository(db)
        self._commit = commit_svc
        self._runtime = runtime
        self._queries = query_svc
        self._runs = RunRecorder(db)

    async def handle(
        self, req: UtteranceRequest, principal: Principal, firm_id: UUID
    ) -> UtteranceResult:
        """Execute steps 1-11 for an incoming utterance."""
        t0 = time.perf_counter()
        run_id = uuid.uuid4()
        trace_id = get_trace_id()
        steps_log: list[dict[str, Any]] = []
        llm_calls = 0
        cost = Decimal("0")

        with step("dedupe", steps_log):
            existing_utt = self._db.scalar(
                select(Utterance).where(
                    Utterance.business_id == principal.business_id,
                    Utterance.client_request_id == req.client_request_id,
                )
            )
            if existing_utt is not None:
                raise LedgerFlowError(
                    code="REQUEST_ALREADY_RECEIVED",
                    message="This request was already received. Refresh drafts and history before retrying.",
                    http_status=409,
                )

            utt = Utterance(
                id=uuid.uuid4(),
                created_at=self._clock.now_utc(),
                business_id=principal.business_id,
                firm_id=firm_id,
                session_id=req.active_session_id,
                text=req.text,
                speech_source=req.speech_source,
                stt_confidence=req.stt_confidence,
                client_request_id=req.client_request_id,
            )
            self._db.add(utt)
            self._db.flush()

        with step("load_context", steps_log):
            open_rows = self._session_repo.list_open_sessions(principal.business_id, firm_id)
            open_infos = [self._to_open_info(principal.business_id, r) for r in open_rows]
            active_row = next((r for r in open_rows if r.id == req.active_session_id), None)
            active_info = next((o for o in open_infos if o.id == req.active_session_id), None)
            active_draft = Draft.model_validate(active_row.draft) if active_row else None
            open_clar_row = (
                self._session_repo.get_open_clarification_for_session(principal.business_id, active_row.id)
                if active_row
                else self._session_repo.get_open_clarification_for_auth(
                    principal.business_id, principal.auth_session_id
                )
            )
            open_clar = Clarification.model_validate(open_clar_row.payload) if open_clar_row else None

        with step("normalize", steps_log):
            text_norm = normalize(req.text)
            spans = extract_numbers(text_norm)

        with step("fast_path", steps_log) as fp_step:
            fast_env = try_fast_path(
                text_norm=text_norm,
                active_session_ready=(active_info.status == "READY") if active_info else False,
                has_active_session=active_info is not None,
                open_clarification=open_clar,
                active_session_paused=active_info is not None and active_info.status == "PAUSED",
            )
            fp_step.summary["hit"] = fast_env is not None

        envelope = fast_env
        model_clarification_answer = False
        ref_map = RefMap()
        ungrounded: set[str] = set()
        index = self._catalogue.get_match_index(principal.business_id)

        if envelope is None:
            with step("shortlist", steps_log):
                always_prods = {ln.product.id for ln in active_draft.lines if ln.product.id} if active_draft else set()
                always_parties = {o.party_id for o in open_infos if o.party_id}
                prods, parties, firms, ref_map = build_shortlist(
                    text_norm=text_norm,
                    index=index,
                    max_products=self._settings.SHORTLIST_PRODUCTS,
                    max_parties=self._settings.SHORTLIST_PARTIES,
                    always_product_ids=always_prods,
                    always_party_ids=always_parties,
                )

            if not self._runtime.is_configured("intent"):
                self._runs.record(
                    run_id, principal.business_id, firm_id, req.active_session_id, utt.id,
                    UtteranceOutcome.LLM_NOT_CONFIGURED.value, steps_log,
                    int((time.perf_counter() - t0) * 1000),
                )
                self._db.commit()
                return UtteranceResult(
                    run_id=run_id,
                    trace_id=trace_id,
                    outcome=UtteranceOutcome.LLM_NOT_CONFIGURED,
                    messages=[{"level": "warning", "text": "AI is unavailable for this request. Use a simple command or manual entry."}],
                )

            with step("intent_agent", steps_log) as ia_step:
                pinfos = self._catalogue.load_product_infos(principal.business_id)
                open_strs = [f"{o.party_label or o.kind} - {o.status} - {o.line_count} lines" for o in open_infos]
                pctx = build_prompt_context(
                    utterance=req.text,
                    selected_firm_id=firm_id,
                    firms=firms,
                    prods=prods,
                    parties=parties,
                    ref_map=ref_map,
                    product_infos=pinfos,
                    active_draft=active_draft,
                    open_session_summaries=open_strs,
                    pending_clarification=open_clar,
                    numbers=spans,
                )
                sys_prompt = _SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")
                task = AgentTask(
                    agent="intent",
                    system_prompt=sys_prompt,
                    user_prompt=render_user_prompt(pctx),
                    output_type=IntentEnvelope,
                    timeout_s=self._settings.LLM_TIMEOUT_S,
                    schema_retries=self._settings.LLM_SCHEMA_RETRIES,
                )
                try:
                    self._runs.start(
                        run_id,
                        principal.business_id,
                        firm_id,
                        req.active_session_id,
                        utt.id,
                    )
                    agent_run = await self._runtime.run(task, principal.business_id, run_id=run_id)
                    llm_calls += 1
                    cost += agent_run.cost_estimate
                    envelope = agent_run.output
                    ia_step.summary["actions"] = [a.type for a in envelope.actions]
                except (LLMNotConfiguredError, LLMFailedError) as exc:
                    self._runs.record(
                        run_id, principal.business_id, firm_id, req.active_session_id, utt.id,
                        UtteranceOutcome.FAILED.value, steps_log,
                        int((time.perf_counter() - t0) * 1000), error=str(exc), llm_calls=llm_calls,
                    )
                    self._db.commit()
                    return UtteranceResult(
                        run_id=run_id, trace_id=trace_id, outcome=UtteranceOutcome.FAILED,
                        messages=[{"level": "error", "text": (
                            f"{exc.message} This request needs AI; try again or use a simple command "
                            "or manual entry. No changes were made."
                        )}], llm_used=True,
                    )

            with step("guard", steps_log):
                model_clarification_answer = (
                    open_clar_row is not None and len(envelope.actions) == 1
                    and isinstance(envelope.actions[0], AnswerClarification)
                )
                if not model_clarification_answer:
                    guarded = apply_guards(envelope, text_norm, spans, ref_map, open_clar)
                    envelope = guarded.envelope
                    ungrounded = guarded.ungrounded_paths
                if (
                    active_draft is not None and active_info is not None
                    and active_info.status != "PAUSED"
                    and (
                        model_clarification_answer or ungrounded
                        or any(isinstance(action, Unclear) for action in envelope.actions)
                    )
                ):
                    try:
                        recovered, edit_run = await interpret_draft_edit(
                            self._runtime, self._settings, principal.business_id, run_id,
                            active_draft, index, req.text,
                        )
                    except (LLMNotConfiguredError, LLMFailedError) as exc:
                        self._runs.record(
                            run_id, principal.business_id, firm_id, req.active_session_id, utt.id,
                            UtteranceOutcome.FAILED.value, steps_log,
                            int((time.perf_counter() - t0) * 1000), error=str(exc),
                            llm_calls=llm_calls,
                        )
                        self._db.commit()
                        return UtteranceResult(
                            run_id=run_id, trace_id=trace_id, outcome=UtteranceOutcome.FAILED,
                            llm_used=True, messages=[{
                                "level": "error",
                                "text": f"{exc.message} Please retry; the draft was not changed.",
                            }],
                        )
                    if edit_run is not None:
                        llm_calls += 1
                        cost += edit_run.cost_estimate
                    if recovered is not None:
                        guarded = apply_guards(recovered, text_norm, spans, ref_map, open_clar)
                        envelope = guarded.envelope
                        ungrounded = guarded.ungrounded_paths
                        model_clarification_answer = False

        with step("translate", steps_log):
            if len(envelope.actions) == 1 and isinstance(envelope.actions[0], AnswerClarification) and open_clar_row is not None:
                ans = envelope.actions[0]
                res = await self.answer_clarification(
                    clarification_id=open_clar_row.id,
                    principal=principal,
                    option_key=None if model_clarification_answer else ans.option_key,
                    value_text=(
                        req.text if model_clarification_answer
                        else str(ans.value.value) if ans.value else ans.text
                    ),
                    unit=None if model_clarification_answer else ans.unit,
                    _allow_redirect=False,
                )
                self._runs.record(
                    run_id=run_id,
                    business_id=principal.business_id,
                    firm_id=firm_id,
                    session_id=res.active_session.id if res.active_session else req.active_session_id,
                    utterance_id=utt.id,
                    outcome=res.outcome.value,
                    steps=steps_log,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    llm_calls=llm_calls + int(res.llm_used),
                    cost_estimate=cost,
                )
                res.llm_used = res.llm_used or llm_calls > 0
                self._db.commit()
                return res

            t_ctx = TranslatorContext(
                selected_firm_id=firm_id,
                active_session=active_info,
                active_draft=active_draft,
                open_sessions=open_infos,
                open_clarification=open_clar,
                index=index,
                ref_map=ref_map,
                settings=self._settings,
                ungrounded_paths=ungrounded,
            )
            commands = translate(envelope, t_ctx)
            _apply_explicit_line_total(commands, text_norm)
            commands = [
                cmd.model_copy(update={"question": req.text})
                if isinstance(cmd, RunFreeformQueryCmd) else cmd
                for cmd in commands
            ]

        with step("execute", steps_log):
            result = await self._execute_commands(
                commands=commands,
                principal=principal,
                firm_id=firm_id,
                utt_id=utt.id,
                run_id=run_id,
                trace_id=trace_id,
                llm_used=(fast_env is None),
                ignored_segments=envelope.ignored_segments,
            )

        self._runs.record(
            run_id=run_id,
            business_id=principal.business_id,
            firm_id=firm_id,
            session_id=result.active_session.id if result.active_session else req.active_session_id,
            utterance_id=utt.id,
            outcome=result.outcome.value,
            steps=steps_log,
            duration_ms=int((time.perf_counter() - t0) * 1000),
            llm_calls=llm_calls,
            cost_estimate=cost,
        )
        self._db.commit()
        return result

    async def _execute_commands(
        self,
        commands: list[Command],
        principal: Principal,
        firm_id: UUID,
        utt_id: UUID,
        run_id: UUID,
        trace_id: str,
        llm_used: bool,
        ignored_segments: list[str],
    ) -> UtteranceResult:
        active_sess: SessionView | None = None
        messages: list[dict[str, str]] = []
        outcome = UtteranceOutcome.DRAFT_UPDATED
        answer: dict[str, Any] | None = None
        txn: TransactionView | None = None
        clar_view: ClarificationView | None = None
        navigation: NavigationEffect | None = None

        for cmd in commands:
            if isinstance(cmd, PauseSessionCmd):
                row = self._session_repo.get_session(principal.business_id, cmd.session_id)
                if row:
                    active_sess = self._sessions.transition(
                        principal.business_id, row.id, row.version, SessionEvent.PAUSE
                    )
                    messages.append({"level": "info", "text": f"Paused {active_sess.party.label or 'order'}"})
                    outcome = UtteranceOutcome.SESSION_CHANGED
            elif isinstance(cmd, ResumeSessionCmd):
                row = self._session_repo.get_session(principal.business_id, cmd.session_id)
                if row:
                    active_sess = self._sessions.transition(
                        principal.business_id, row.id, row.version, SessionEvent.RESUME
                    )
                    outcome = UtteranceOutcome.SESSION_CHANGED
            elif isinstance(cmd, CancelSessionCmd):
                row = self._session_repo.get_session(principal.business_id, cmd.session_id)
                if row:
                    active_sess = self._sessions.transition(
                        principal.business_id, row.id, row.version, SessionEvent.CANCEL
                    )
                    outcome = UtteranceOutcome.SESSION_CHANGED
            elif isinstance(cmd, NewSessionCmd):
                if cmd.pause_session_id is not None:
                    prow = self._session_repo.get_session(principal.business_id, cmd.pause_session_id)
                    if prow and prow.status != "PAUSED":
                        paused = self._sessions.transition(
                            principal.business_id, prow.id, prow.version, SessionEvent.PAUSE
                        )
                        messages.append({"level": "info", "text": f"Paused {paused.party.label or 'order'}"})
                active_sess = self._sessions.create_session(
                    business_id=principal.business_id,
                    firm_id=cmd.firm_id,
                    kind=cmd.kind,
                    auth_session_id=principal.auth_session_id,
                    ops=cmd.ops,
                    source="VOICE",
                    utterance_id=utt_id,
                    run_id=run_id,
                )
                outcome = UtteranceOutcome.READY_TO_CONFIRM if active_sess.ready else UtteranceOutcome.DRAFT_UPDATED
            elif isinstance(cmd, ApplyOpsCmd):
                active_sess = self._sessions.apply_ops(
                    business_id=principal.business_id,
                    session_id=cmd.session_id,
                    expected_version=cmd.expected_version,
                    ops=cmd.ops,
                    source="VOICE",
                    utterance_id=utt_id,
                    run_id=run_id,
                )
                outcome = UtteranceOutcome.READY_TO_CONFIRM if active_sess.ready else UtteranceOutcome.DRAFT_UPDATED
            elif isinstance(cmd, ConfirmSessionCmd):
                try:
                    txn = self._commit.commit_session(
                        business_id=principal.business_id,
                        actor_user_id=principal.user_id,
                        session_id=cmd.session_id,
                        expected_version=cmd.expected_version,
                    )
                    active_sess = self._sessions.get_session(principal.business_id, cmd.session_id)
                    outcome = UtteranceOutcome.COMMITTED
                    messages.append({"level": "info", "text": f"Saved {txn.txn_no}"})
                except NeedsAckError as exc:
                    clar_row = self._session_repo.create_clarification(
                        business_id=principal.business_id,
                        firm_id=firm_id,
                        session_id=cmd.session_id,
                        auth_session_id=principal.auth_session_id,
                        kind=ClarificationKind.CONFIRM_ACTION.value,
                        payload={
                            "kind": ClarificationKind.CONFIRM_ACTION.value,
                            "question": "Stock will go negative. Save anyway?",
                            "options": [
                                {"key": "yes", "label": "Yes, save anyway", "value": "yes"},
                                {"key": "no", "label": "No, cancel", "value": "no"},
                            ],
                            "resume": {
                                "type": "ACK_WARNINGS",
                                "session_id": str(cmd.session_id),
                                "warnings": [f"NEGATIVE_STOCK:{w['data']['product_id']}" for w in exc.details.get("warnings", [])],
                            },
                        },
                        now=self._clock.now_utc(),
                    )
                    clar_view = self._sessions._clar_view(clar_row)
                    active_sess = self._sessions.get_session(principal.business_id, cmd.session_id)
                    outcome = UtteranceOutcome.NEEDS_CLARIFICATION
                    break
            elif isinstance(cmd, AskClarificationCmd):
                clar_row = self._session_repo.create_clarification(
                    business_id=principal.business_id,
                    firm_id=firm_id,
                    session_id=cmd.session_id,
                    auth_session_id=principal.auth_session_id,
                    kind=cmd.clarification.kind.value,
                    payload=cmd.clarification.model_dump(mode="json"),
                    now=self._clock.now_utc(),
                )
                clar_view = self._sessions._clar_view(clar_row)
                outcome = UtteranceOutcome.NEEDS_CLARIFICATION
                break
            elif isinstance(cmd, NavigateCmd):
                navigation = NavigationEffect(
                    destination=cmd.destination, party_id=cmd.party_id, product_id=cmd.product_id,
                )
                outcome = UtteranceOutcome.NAVIGATED
            elif isinstance(cmd, RunQueryCmd) and self._queries is not None:
                answer = self._queries.run_template(principal.business_id, firm_id, cmd.template, cmd.params)
                outcome = UtteranceOutcome.QUERY_ANSWERED
            elif isinstance(cmd, RunFreeformQueryCmd) and self._queries is not None:
                answer = await self._queries.run_freeform(principal.business_id, firm_id, cmd.question, run_id=run_id)
                outcome = UtteranceOutcome.QUERY_ANSWERED
            elif isinstance(cmd, IgnoreCmd):
                outcome = UtteranceOutcome.IGNORED
            elif isinstance(cmd, UnclearCmd):
                outcome = UtteranceOutcome.NOT_UNDERSTOOD
                messages.append({"level": "warning", "text": cmd.message})

        if active_sess is not None and clar_view is None:
            active_sess, clar_view = self._next_clarification(principal, active_sess)
            if clar_view is not None:
                outcome = UtteranceOutcome.NEEDS_CLARIFICATION

        return UtteranceResult(
            run_id=run_id,
            trace_id=trace_id,
            outcome=outcome,
            messages=messages,
            active_session=active_sess,
            clarification=clar_view,
            answer=answer,
            transaction=txn,
            transcript={"ignored_segments": ignored_segments},
            llm_used=llm_used,
            navigation=navigation,
        )

    def _next_clarification(
        self, principal: Principal, session: SessionView
    ) -> tuple[SessionView, ClarificationView | None]:
        if session.status == "PAUSED" or session.ready or not session.issues:
            return session, None
        row = self._session_repo.get_session(principal.business_id, session.id)
        if row is None:
            raise DomainError("SESSION_NOT_FOUND", "Draft session not found.")
        existing = self._session_repo.get_open_clarification_for_session(principal.business_id, row.id)
        if existing is not None:
            return session, self._sessions._clar_view(existing)
        draft = Draft.model_validate(row.draft)
        evaluation = self._sessions.evaluate_draft(principal.business_id, row.firm_id, draft)
        if not evaluation.blocking:
            return session, None
        clarification = from_issue(
            evaluation.blocking[0],
            draft,
            lambda uid: self._label_for_uuid(principal.business_id, uid),
            session_id=row.id,
        )
        clarification.resume["session_version"] = row.version
        issue = evaluation.blocking[0]
        if issue.code in (
            IssueCode.PARTY_MISSING, IssueCode.PARTY_UNKNOWN, IssueCode.PRODUCT_UNKNOWN,
            IssueCode.EMPTY_DRAFT,
        ):
            index = self._catalogue.get_match_index(principal.business_id)
            is_product = issue.code in (IssueCode.PRODUCT_UNKNOWN, IssueCode.EMPTY_DRAFT)
            candidates = index.products if is_product else index.parties
            if candidates:
                clarification.kind = ClarificationKind.CHOOSE_ONE
                clarification.options = [
                    Option(
                        key=str(number),
                        label=f"{candidate.label} ({candidate.disambiguator})"
                        if candidate.disambiguator else candidate.label,
                        value=str(candidate.id),
                    )
                    for number, candidate in enumerate(candidates, start=1)
                ]
                clarification.question = (
                    "Choose a product." if is_product else "Choose a party."
                )
            if issue.code in (IssueCode.PARTY_MISSING, IssueCode.PARTY_UNKNOWN):
                clarification.kind = ClarificationKind.CHOOSE_ONE
                clarification.question = "Choose a party or create a new one."
                clarification.options.append(
                    Option(key="new", label="Create a new party", value="new")
                )
            elif is_product:
                clarification.kind = ClarificationKind.CHOOSE_ONE
                clarification.question = "Choose a product or create a new one."
                clarification.options.append(
                    Option(key="new", label="Create a new product", value="new")
                )
        clar_row = self._session_repo.create_clarification(
            business_id=principal.business_id,
            firm_id=row.firm_id,
            session_id=row.id,
            auth_session_id=principal.auth_session_id,
            kind=clarification.kind.value,
            payload=clarification.model_dump(mode="json"),
            now=self._clock.now_utc(),
        )
        return (
            self._sessions.get_session(principal.business_id, row.id),
            self._sessions._clar_view(clar_row),
        )

    async def answer_clarification(
        self,
        clarification_id: UUID,
        principal: Principal,
        option_key: str | None = None,
        value_text: str | None = None,
        unit: str | None = None,
        _interpret: bool = True,
        _allow_redirect: bool = True,
    ) -> UtteranceResult:
        """Resume a suspended command, interpreting conversational answers when needed."""
        run_id = uuid.uuid4()
        trace_id = get_trace_id()
        row = self._session_repo.get_clarification(principal.business_id, clarification_id)
        if row is not None and row.session_id is not None:
            self._session_repo.get_session(principal.business_id, row.session_id, for_update=True)
        row = self._session_repo.get_clarification(
            principal.business_id, clarification_id, for_update=True
        )
        if row is None or row.status != "OPEN":
            return UtteranceResult(
                run_id=run_id, trace_id=trace_id, outcome=UtteranceOutcome.FAILED,
                messages=[{"level": "error", "text": "Clarification not found."}],
            )
        if row.session_id is None and row.auth_session_id != principal.auth_session_id:
            raise DomainError("INVALID_CLARIFICATION", "This question belongs to another device.")
        clar = Clarification.model_validate(row.payload)
        resume = clar.resume
        rtype = resume.get("type")
        if value_text:
            parsed = try_fast_path(normalize(value_text), False, True, clar)
            direct_answer = False
            if (
                row.session_id and parsed and len(parsed.actions) == 1
                and isinstance(parsed.actions[0], (EditLine, SetPaymentsIntent))
            ):
                srow = self._creation_session(principal, row, resume)
                if srow is None:
                    raise DomainError("SESSION_NOT_FOUND", "Draft session not found.")
                return await self.handle(
                    UtteranceRequest(
                        text=value_text, active_session_id=srow.id,
                        active_session_version=srow.version, client_request_id=str(uuid.uuid4()),
                    ),
                    principal, row.firm_id,
                )
            if (
                parsed and len(parsed.actions) == 1
                and isinstance(parsed.actions[0], AnswerClarification)
            ):
                answer = parsed.actions[0]
                option_key = answer.option_key or option_key
                if answer.value is not None:
                    value_text = str(answer.value.value)
                    unit = answer.unit or unit
                direct_answer = True
            if not option_key and clar.options:
                if normalize(value_text) in {
                    "new", "new party", "new product", "create new", "create new party",
                    "create new product",
                    "naya party", "nayi party", "naya customer", "naya supplier",
                    "naya grahak", "nay grahak", "nay parti",
                } and any(o.key == "new" for o in clar.options):
                    option_key = "new"
                if rtype == "CREATE_PARTY_KIND":
                    option_key = {
                        "grahak": "CUSTOMER",
                        "graahak": "CUSTOMER",
                        "saplayar": "SUPPLIER",
                        "dono": "BOTH",
                        "donom": "BOTH",
                    }.get(normalize(value_text), option_key)
                if rtype == "CREATE_PRODUCT_PACKAGING":
                    option_key = {
                        "khula": "loose", "khul": "loose", "khule": "loose",
                        "packet": "packaged", "pack": "packaged", "band": "packaged",
                    }.get(normalize(value_text), option_key)
                if rtype == "RESUME_SESSION" and not option_key:
                    party_names = resume.get("party_names", {})
                    if isinstance(party_names, dict):
                        matches = [
                            key for key, name in party_names.items()
                            if isinstance(name, str) and normalize(name) == normalize(value_text)
                        ]
                        if len(matches) == 1:
                            option_key = matches[0]
                        elif len(matches) > 1:
                            raise DomainError(
                                "AMBIGUOUS_SESSION",
                                "This party has multiple orders. Choose the order by its number.",
                            )
                matching = [
                    o for o in clar.options
                    if normalize(o.label) == normalize(value_text)
                    or normalize(o.key) == normalize(value_text)
                ]
                if not option_key and len(matching) == 1:
                    option_key = matching[0].key
            text_norm = normalize(value_text)
            direct_text = (
                canonical_unit(text_norm) is not None
                or parse_number(text_norm) is not None
                or (
                    rtype in ("CREATE_PARTY_NAME", "CREATE_PRODUCT_NAME", "CREATE_FIRM_NAME")
                    and len(text_norm.split()) <= 3
                )
                or (rtype == "CREATE_FIRM_CODE" and len(text_norm.split()) <= 3)
            )
            if (
                _allow_redirect and row.session_id and not option_key
                and not direct_answer and not direct_text and len(extract_numbers(text_norm)) == 1
            ):
                srow = self._creation_session(principal, row, resume)
                if srow is not None and find_spoken_draft_target(
                    text_norm, Draft.model_validate(srow.draft),
                    self._catalogue.get_match_index(principal.business_id),
                ):
                    return await self.handle(
                        UtteranceRequest(
                            text=value_text, active_session_id=srow.id,
                            active_session_version=srow.version,
                            client_request_id=str(uuid.uuid4()),
                        ),
                        principal, row.firm_id,
                    )
            if (
                _interpret and not option_key and not direct_answer and not direct_text
                and not (
                    rtype == "FILL_ISSUE" and clar.kind == ClarificationKind.PROVIDE_VALUE
                    and resume.get("issue_code") in ("EMPTY_DRAFT", "PAYMENT_EXCEEDS_TOTAL")
                )
                and self._runtime.is_configured("intent")
            ):
                try:
                    interpreted = await interpret_clarification(
                        self._runtime, self._settings, principal.business_id, clar, value_text,
                    )
                except (LLMNotConfiguredError, LLMFailedError) as exc:
                    self._db.commit()
                    return UtteranceResult(
                        run_id=run_id, trace_id=trace_id, outcome=UtteranceOutcome.FAILED,
                        llm_used=True, messages=[{
                            "level": "error",
                            "text": f"{exc.message} Please retry or answer using a listed option or simple value.",
                        }],
                    )
                if interpreted is None:
                    self._db.commit()
                    return UtteranceResult(
                        run_id=run_id, trace_id=trace_id, outcome=UtteranceOutcome.NOT_UNDERSTOOD,
                        llm_used=True, messages=[{
                            "level": "warning",
                            "text": "I couldn't safely match that answer. Please clarify or choose an option.",
                        }],
                    )
                result = await self.answer_clarification(
                    clarification_id, principal, option_key=interpreted.option_key,
                    value_text=(
                        str(interpreted.value.value) if interpreted.value is not None
                        else interpreted.text or interpreted.unit
                    ),
                    unit=interpreted.unit, _interpret=False,
                )
                result.llm_used = True
                return result
        selected_opt = (
            next((o for o in clar.options if o.key == option_key), None) if option_key else None
        )
        if option_key and selected_opt is None:
            raise DomainError("INVALID_CLARIFICATION", "Choose one of the available options.")

        if (
            rtype == "FILL_ISSUE" and resume.get("issue_code") in (
                "EMPTY_DRAFT", "PAYMENT_EXCEEDS_TOTAL"
            )
            and clar.kind == ClarificationKind.PROVIDE_VALUE and value_text and row.session_id
        ):
            srow = self._creation_session(principal, row, resume)
            if srow is None:
                raise DomainError("SESSION_NOT_FOUND", "Draft session not found.")
            row.status = "ANSWERED"
            row.answered_at = self._clock.now_utc()
            self._db.flush()
            session = self._sessions.get_session(principal.business_id, srow.id)
            session, question = self._next_clarification(principal, session)
            self._db.commit()
            return UtteranceResult(
                run_id=run_id, trace_id=trace_id,
                outcome=UtteranceOutcome.NEEDS_CLARIFICATION if question else UtteranceOutcome.DRAFT_UPDATED,
                active_session=session, clarification=question,
                messages=[{
                    "level": "info",
                    "text": (
                        "Choose or create the product; no item has been added yet."
                        if resume.get("issue_code") == "EMPTY_DRAFT"
                        else "Choose a payment option or edit the order; nothing has been changed."
                    ),
                }],
            )

        if rtype in ("FILL_ISSUE", "CONFIRM_MATCH") and option_key == "new":
            code = resume.get("issue_code")
            if not resume.get("session_id"):
                raise DomainError(
                    "INVALID_CLARIFICATION", "Cannot create a party for this question."
                )
            sid = UUID(resume["session_id"])
            if code in (
                "PARTY_MISSING", "PARTY_UNKNOWN", "PARTY_AMBIGUOUS", "PARTY_MATCH_UNVERIFIED",
            ):
                return self._ask_party_name(
                    principal, row, sid, run_id=run_id, trace_id=trace_id
                )
            if code in (
                "PRODUCT_UNKNOWN", "PRODUCT_AMBIGUOUS", "PRODUCT_MATCH_UNVERIFIED", "EMPTY_DRAFT",
            ):
                return self._ask_product_name(
                    principal, row, sid, resume.get("line_id"), run_id=run_id, trace_id=trace_id
                )
            raise DomainError("INVALID_CLARIFICATION", "Cannot create an item for this question.")

        if rtype == "CREATE_PARTY_NAME" and value_text:
            name = value_text.strip()
            if not name or len(name) > 120:
                raise DomainError(
                    "INVALID_PARTY_NAME", "Enter a party name of up to 120 characters."
                )
            return self._ask_party_kind(
                principal, row, row.session_id, name, run_id=run_id, trace_id=trace_id
            )

        if rtype == "CREATE_FIRM_NAME" and value_text:
            name = value_text.strip()
            if not name or len(name) > 120:
                raise DomainError("INVALID_FIRM_NAME", "Enter a firm name of up to 120 characters.")
            question = Clarification(
                kind=ClarificationKind.PROVIDE_VALUE,
                question=f'Enter a short code for "{name}" (1–12 letters, numbers, - or _).',
                expects="TEXT",
                resume={"type": "CREATE_FIRM_CODE", "name": name},
            )
            return self._replace_clarification(
                principal, row, None, question, run_id=run_id, trace_id=trace_id,
            )

        if rtype == "CREATE_FIRM_CODE" and value_text:
            code = value_text.strip().upper()
            if not re.fullmatch(r"[A-Z0-9_-]{1,12}", code):
                raise DomainError("INVALID_FIRM_CODE", "Use 1–12 letters, numbers, - or _.")
            if self._db.scalar(select(Firm.id).where(
                Firm.business_id == principal.business_id, Firm.short_code == code,
            )):
                raise DomainError("FIRM_CODE_EXISTS", "That firm code is already in use.")
            question = Clarification(
                kind=ClarificationKind.CONFIRM_ACTION,
                question=f'Create and switch to "{resume["name"]}" with code {code}?',
                options=[
                    Option(key="yes", label="Yes, create and switch", value="yes"),
                    Option(key="no", label="No, cancel", value="no"),
                ],
                resume={"type": "CREATE_FIRM_CONFIRM", "name": resume["name"], "code": code},
            )
            return self._replace_clarification(
                principal, row, None, question, run_id=run_id, trace_id=trace_id,
            )

        if rtype == "CREATE_FIRM_CONFIRM" and option_key in ("yes", "no"):
            if option_key == "no":
                row.status = "ANSWERED"
                row.answered_at = self._clock.now_utc()
                self._db.commit()
                return UtteranceResult(
                    run_id=run_id, trace_id=trace_id, outcome=UtteranceOutcome.IGNORED,
                    messages=[{"level": "info", "text": "Firm creation cancelled."}],
                )
            try:
                firm = self._catalogue.create_firm(
                    principal.business_id,
                    FirmCreate(name=resume["name"], short_code=resume["code"]),
                    commit=False,
                )
            except IntegrityError as exc:
                diagnostic = getattr(exc.orig, "diag", None)
                if getattr(diagnostic, "constraint_name", None) != "uq_firm_business_code":
                    raise
                self._db.rollback()
                raise DomainError(
                    "FIRM_CODE_EXISTS", "That firm code is already in use. Cancel and choose another.",
                ) from exc
            row.status = "ANSWERED"
            row.answered_at = self._clock.now_utc()
            self._db.commit()
            self._catalogue.invalidate_match_index(principal.business_id)
            return UtteranceResult(
                run_id=run_id, trace_id=trace_id, outcome=UtteranceOutcome.NAVIGATED,
                navigation=NavigationEffect(destination="HOME", firm_id=firm.id),
            )

        if rtype == "CREATE_PARTY_KIND" and selected_opt:
            kind = selected_opt.value
            if kind not in ("CUSTOMER", "SUPPLIER", "BOTH"):
                raise DomainError("INVALID_CLARIFICATION", "Choose the party type.")
            srow = self._creation_session(principal, row, resume)
            party = self._catalogue.create_party(
                principal.business_id, PartyCreate(name=resume["name"], kind=kind), commit=False
            )
            row.status = "ANSWERED"
            row.answered_at = self._clock.now_utc()
            if srow is None:
                self._db.commit()
                self._catalogue.invalidate_match_index(principal.business_id)
                return UtteranceResult(
                    run_id=run_id, trace_id=trace_id, outcome=UtteranceOutcome.SESSION_CHANGED,
                    messages=[{"level": "success", "text": f"Created {party.name}."}],
                )
            sess = self._sessions.apply_ops(
                principal.business_id, srow.id, srow.version,
                [SetParty(party=EntitySlot(id=party.id, state=MatchState.CHOSEN))],
                source="VOICE",
            )
            self._catalogue.invalidate_match_index(principal.business_id)
            sess, next_clar = self._next_clarification(principal, sess)
            self._db.commit()
            return UtteranceResult(
                run_id=run_id, trace_id=trace_id,
                outcome=(
                    UtteranceOutcome.NEEDS_CLARIFICATION if next_clar
                    else UtteranceOutcome.READY_TO_CONFIRM if sess.ready
                    else UtteranceOutcome.DRAFT_UPDATED
                ),
                active_session=sess, clarification=next_clar,
                messages=[{"level": "success", "text": f"Created {party.name}."}],
            )

        if rtype == "CREATE_PRODUCT_NAME" and value_text:
            name = value_text.strip()
            if not name or len(name) > 120:
                raise DomainError("INVALID_PRODUCT_NAME", "Enter a product name up to 120 characters.")
            question = Clarification(
                kind=ClarificationKind.PROVIDE_VALUE,
                question=f'What unit measures "{name}"? For example kg, litre or piece.',
                expects="TEXT",
                resume={**resume, "type": "CREATE_PRODUCT_UNIT", "name": name},
            )
            return self._replace_clarification(
                principal, row, row.session_id, question, run_id=run_id, trace_id=trace_id
            )

        if rtype == "CREATE_PRODUCT_UNIT" and value_text:
            unit_code = canonical_unit(normalize(value_text))
            if unit_code not in GLOBAL_UNITS:
                raise DomainError(
                    "INVALID_PRODUCT_UNIT", "Enter a standard unit such as kg, litre or piece."
                )
            question = Clarification(
                kind=ClarificationKind.CHOOSE_ONE,
                question=f'Is "{resume["name"]}" loose or packaged?',
                options=[
                    Option(key="loose", label="Loose", value="loose"),
                    Option(key="packaged", label="Packaged", value="packaged"),
                ],
                resume={**resume, "type": "CREATE_PRODUCT_PACKAGING", "unit": unit_code},
            )
            return self._replace_clarification(
                principal, row, row.session_id, question, run_id=run_id, trace_id=trace_id
            )

        if rtype == "CREATE_PRODUCT_PACKAGING" and selected_opt:
            packaging = selected_opt.value
            if packaging not in ("loose", "packaged"):
                raise DomainError("INVALID_CLARIFICATION", "Choose loose or packaged.")
            question = Clarification(
                kind=ClarificationKind.CONFIRM_ACTION,
                question=f'Create "{resume["name"]}" as {packaging}, measured in {resume["unit"]}?',
                options=[
                    Option(key="yes", label="Yes, create product", value="yes"),
                    Option(key="no", label="No, cancel", value="no"),
                ],
                resume={**resume, "type": "CREATE_PRODUCT_CONFIRM", "packaging": packaging},
            )
            return self._replace_clarification(
                principal, row, row.session_id, question, run_id=run_id, trace_id=trace_id
            )

        if rtype == "CREATE_PRODUCT_CONFIRM" and option_key in ("yes", "no"):
            srow = self._creation_session(principal, row, resume)
            row.status = "ANSWERED"
            row.answered_at = self._clock.now_utc()
            if option_key == "no":
                self._db.flush()
                session = self._sessions.get_session(principal.business_id, srow.id) if srow else None
                next_clar = None
                if session:
                    session, next_clar = self._next_clarification(principal, session)
                self._db.commit()
                return UtteranceResult(
                    run_id=run_id, trace_id=trace_id,
                    outcome=UtteranceOutcome.NEEDS_CLARIFICATION if next_clar else UtteranceOutcome.IGNORED,
                    active_session=session, clarification=next_clar,
                    messages=[{"level": "info", "text": "Product creation cancelled."}],
                )
            unit_code = resume["unit"]
            if unit_code not in GLOBAL_UNITS or resume.get("packaging") not in ("loose", "packaged"):
                raise DomainError("INVALID_CLARIFICATION", "Invalid product details.")
            line_id = resume.get("line_id")
            if srow is not None:
                draft = Draft.model_validate(srow.draft)
                if resume.get("create_line"):
                    if draft.lines:
                        raise DomainError("STALE_CLARIFICATION", "The draft already has an item.")
                elif not any(line.line_id == line_id for line in draft.lines):
                    raise DomainError("INVALID_CLARIFICATION", "The draft item no longer exists.")
            product = self._catalogue.create_product(
                principal.business_id,
                ProductCreate(
                    name=resume["name"], dimension=GLOBAL_UNITS[unit_code].dimension.value,
                    display_unit=unit_code, is_loose=resume["packaging"] == "loose",
                ),
                commit=False,
            )
            if srow is None:
                self._db.commit()
                self._catalogue.invalidate_match_index(principal.business_id)
                return UtteranceResult(
                    run_id=run_id, trace_id=trace_id, outcome=UtteranceOutcome.SESSION_CHANGED,
                    messages=[{"level": "success", "text": f"Created {product.name}."}],
                )
            product_slot = EntitySlot(id=product.id, state=MatchState.CHOSEN)
            op = (
                AddLine(product=product_slot) if resume.get("create_line")
                else UpdateLine(line_id=line_id, product=product_slot)
            )
            sess = self._sessions.apply_ops(
                principal.business_id, srow.id, srow.version,
                [op], source="VOICE",
            )
            self._catalogue.invalidate_match_index(principal.business_id)
            sess, next_clar = self._next_clarification(principal, sess)
            self._db.commit()
            return UtteranceResult(
                run_id=run_id, trace_id=trace_id,
                outcome=(
                    UtteranceOutcome.NEEDS_CLARIFICATION if next_clar
                    else UtteranceOutcome.READY_TO_CONFIRM if sess.ready
                    else UtteranceOutcome.DRAFT_UPDATED
                ),
                active_session=sess, clarification=next_clar,
                messages=[{"level": "success", "text": f"Created {product.name}."}],
            )

        if rtype == "RUN_QUERY" and self._queries is not None and selected_opt is not None:
            row.status = "ANSWERED"
            row.answered_at = self._clock.now_utc()
            params = dict(resume.get("params", {}))
            params[resume["fill"]] = selected_opt.value
            answer = self._queries.run_template(principal.business_id, row.firm_id, resume["template"], params)
            self._db.commit()
            return UtteranceResult(
                run_id=run_id, trace_id=trace_id, outcome=UtteranceOutcome.QUERY_ANSWERED, answer=answer
            )

        if rtype == "SWITCH_FIRM" and selected_opt and selected_opt.value:
            firm_id = UUID(selected_opt.value)
            self._catalogue.get_firm(principal.business_id, firm_id)
            row.status = "ANSWERED"
            row.answered_at = self._clock.now_utc()
            self._db.commit()
            return UtteranceResult(
                run_id=run_id, trace_id=trace_id, outcome=UtteranceOutcome.NAVIGATED,
                navigation=NavigationEffect(destination="HOME", firm_id=firm_id),
            )

        if rtype == "NAVIGATE_PARTY" and selected_opt and selected_opt.value:
            party_id = UUID(selected_opt.value)
            if not self._catalogue.party_exists(principal.business_id, party_id):
                raise DomainError("PARTY_UNKNOWN", "The selected party no longer exists.")
            row.status = "ANSWERED"
            row.answered_at = self._clock.now_utc()
            self._db.commit()
            return UtteranceResult(
                run_id=run_id, trace_id=trace_id, outcome=UtteranceOutcome.NAVIGATED,
                navigation=NavigationEffect(destination="BALANCES", party_id=party_id),
            )

        if rtype == "NAVIGATE_PRODUCT" and selected_opt and selected_opt.value:
            product_id = UUID(selected_opt.value)
            if product_id not in self._catalogue.load_product_infos(principal.business_id):
                raise DomainError("PRODUCT_UNKNOWN", "The selected product no longer exists.")
            row.status = "ANSWERED"
            row.answered_at = self._clock.now_utc()
            self._db.commit()
            return UtteranceResult(
                run_id=run_id, trace_id=trace_id, outcome=UtteranceOutcome.NAVIGATED,
                navigation=NavigationEffect(destination="INVENTORY", product_id=product_id),
            )

        if rtype == "RESUME_SESSION" and selected_opt and selected_opt.value:
            sid = UUID(selected_opt.value)
            srow = self._session_repo.get_session(principal.business_id, sid)
            if srow is None or srow.firm_id != row.firm_id or srow.status not in ("DRAFT", "READY", "PAUSED"):
                raise DomainError("SESSION_NOT_FOUND", "This order is no longer available to resume.")
            row.status = "ANSWERED"
            row.answered_at = self._clock.now_utc()
            sess = self._sessions.transition(principal.business_id, sid, srow.version, SessionEvent.RESUME)
            sess, question = self._next_clarification(principal, sess)
            self._db.commit()
            return UtteranceResult(
                run_id=run_id, trace_id=trace_id,
                outcome=UtteranceOutcome.NEEDS_CLARIFICATION if question else UtteranceOutcome.SESSION_CHANGED,
                active_session=sess, clarification=question,
            )

        if rtype == "ACK_WARNINGS" and option_key == "yes":
            sid = UUID(resume["session_id"])
            srow = self._session_repo.get_session(principal.business_id, sid)
            if srow:
                row.status = "ANSWERED"
                row.answered_at = self._clock.now_utc()
                txn = self._commit.commit_session(
                    principal.business_id, principal.user_id, sid, srow.version,
                    acknowledged_warnings=list(resume.get("warnings", [])),
                )
                sess = self._sessions.get_session(principal.business_id, sid)
                return UtteranceResult(
                    run_id=run_id, trace_id=trace_id, outcome=UtteranceOutcome.COMMITTED,
                    active_session=sess, transaction=txn,
                )

        if rtype in ("FILL_ISSUE", "CONFIRM_MATCH") and resume.get("session_id"):
            sid = UUID(resume["session_id"])
            srow = self._session_repo.get_session(principal.business_id, sid)
            if srow is not None:
                if resume.get("issue_code") == "EMPTY_DRAFT" and (
                    srow.version != resume.get("session_version")
                    or Draft.model_validate(srow.draft).lines
                ):
                    raise DomainError("STALE_CLARIFICATION", "The draft changed. Reopen its current question.")
                selected_value = selected_opt.value if selected_opt else None
                if (
                    resume.get("issue_code") in (
                        "PAYMENT_MISSING", "PAYMENT_SHORT", "PAYMENT_EXCEEDS_TOTAL"
                    )
                    and selected_value == "UDHAAR"
                    and Draft.model_validate(srow.draft).kind in (TxnKind.RECEIPT, TxnKind.PAYMENT)
                ):
                    raise DomainError(
                        "INVALID_PAYMENT_MODE", "Choose cash or digital for a payment or receipt."
                    )
                if rtype == "CONFIRM_MATCH" and option_key == "yes":
                    code = resume.get("issue_code")
                    if code == "PARTY_MATCH_UNVERIFIED" and selected_value:
                        op = SetParty(party=EntitySlot(id=UUID(selected_value), state=MatchState.CHOSEN))
                    elif code == "PRODUCT_MATCH_UNVERIFIED" and selected_value and resume.get("line_id"):
                        op = UpdateLine(
                            line_id=resume["line_id"],
                            product=EntitySlot(id=UUID(selected_value), state=MatchState.CHOSEN),
                        )
                    else:
                        op = None
                elif (
                    rtype == "CONFIRM_MATCH" and option_key == "no"
                    and resume.get("issue_code") == "PARTY_MATCH_UNVERIFIED"
                ):
                    draft = Draft.model_validate(srow.draft)
                    op = SetParty(party=EntitySlot(mention=draft.party.mention))
                elif (
                    rtype == "CONFIRM_MATCH" and option_key == "no"
                    and resume.get("issue_code") == "PRODUCT_MATCH_UNVERIFIED"
                    and resume.get("line_id")
                ):
                    draft = Draft.model_validate(srow.draft)
                    line = next(
                        (item for item in draft.lines if item.line_id == resume["line_id"]), None
                    )
                    op = (
                        UpdateLine(
                            line_id=line.line_id, product=EntitySlot(mention=line.product.mention)
                        )
                        if line else None
                    )
                else:
                    draft = Draft.model_validate(srow.draft)
                    line = next(
                        (item for item in draft.lines if item.line_id == resume.get("line_id")),
                        None,
                    )
                    op = self._build_fill_op(
                        resume, selected_value, value_text, unit,
                        line.ungrounded if line else None,
                    )
                if resume.get("issue_code") == "PAYMENT_SHORT" and selected_value:
                    draft = Draft.model_validate(srow.draft)
                    op = SetPayments(
                        parts=[*draft.payments, PaymentPart(mode=PaymentMode(selected_value))]
                    )
                if op is not None:
                    row.status = "ANSWERED"
                    row.answered_at = self._clock.now_utc()
                    sess = self._sessions.apply_ops(
                        principal.business_id, sid, srow.version, [op], source="VOICE"
                    )
                    sess, next_clar = self._next_clarification(principal, sess)
                    self._db.commit()
                    return UtteranceResult(
                        run_id=run_id, trace_id=trace_id,
                        outcome=(
                            UtteranceOutcome.NEEDS_CLARIFICATION
                            if next_clar else UtteranceOutcome.READY_TO_CONFIRM
                            if sess.ready else UtteranceOutcome.DRAFT_UPDATED
                        ),
                        active_session=sess,
                        clarification=next_clar,
                    )

        raise DomainError(
            "INVALID_CLARIFICATION",
            "That answer could not resolve this question. Please provide a valid answer.",
        )

    def _ask_party_name(
        self, principal: Principal, row: ClarificationRow, session_id: UUID,
        *, run_id: UUID, trace_id: str,
    ) -> UtteranceResult:
        question = Clarification(
            kind=ClarificationKind.PROVIDE_VALUE,
            question="Enter the new party's full name.",
            expects="TEXT",
            resume={"type": "CREATE_PARTY_NAME", "session_id": str(session_id)},
        )
        return self._replace_clarification(
            principal, row, session_id, question, run_id=run_id, trace_id=trace_id
        )

    def _ask_party_kind(
        self, principal: Principal, row: ClarificationRow, session_id: UUID | None, name: str,
        *, run_id: UUID, trace_id: str,
    ) -> UtteranceResult:
        question = Clarification(
            kind=ClarificationKind.CHOOSE_ONE,
            question=f'Create "{name}" as:',
            options=[
                Option(key="CUSTOMER", label="Customer", value="CUSTOMER"),
                Option(key="SUPPLIER", label="Supplier", value="SUPPLIER"),
                Option(key="BOTH", label="Customer and supplier", value="BOTH"),
            ],
            resume={
                "type": "CREATE_PARTY_KIND",
                "session_id": str(session_id) if session_id else None,
                "name": name,
            },
        )
        return self._replace_clarification(
            principal, row, session_id, question, run_id=run_id, trace_id=trace_id
        )

    def _ask_product_name(
        self, principal: Principal, row: ClarificationRow, session_id: UUID,
        line_id: str | None, *, run_id: UUID, trace_id: str,
    ) -> UtteranceResult:
        create_line = (
            Clarification.model_validate(row.payload).resume.get("issue_code") == "EMPTY_DRAFT"
        )
        if not line_id and not create_line:
            raise DomainError("INVALID_CLARIFICATION", "The draft item could not be identified.")
        question = Clarification(
            kind=ClarificationKind.PROVIDE_VALUE,
            question="Enter the new product's full name.",
            expects="TEXT",
            resume={
                "type": "CREATE_PRODUCT_NAME", "session_id": str(session_id), "line_id": line_id,
                "create_line": create_line,
            },
        )
        return self._replace_clarification(
            principal, row, session_id, question, run_id=run_id, trace_id=trace_id
        )

    def _creation_session(
        self, principal: Principal, row: ClarificationRow, resume: dict[str, Any]
    ) -> DraftSession | None:
        if row.session_id is None:
            return None
        srow = self._session_repo.get_session(
            principal.business_id, row.session_id, for_update=True
        )
        if srow is None or srow.firm_id != row.firm_id:
            raise DomainError("SESSION_NOT_FOUND", "Draft session not found.")
        if srow.version != resume.get("session_version"):
            raise DomainError("STALE_CLARIFICATION", "The draft changed. Reopen its current question.")
        return srow

    def _replace_clarification(
        self, principal: Principal, row: ClarificationRow, session_id: UUID | None,
        question: Clarification,
        *, run_id: UUID, trace_id: str,
    ) -> UtteranceResult:
        if session_id:
            srow = self._creation_session(
                principal, row, Clarification.model_validate(row.payload).resume
            )
            if srow is None:
                raise DomainError("SESSION_NOT_FOUND", "Draft session not found.")
            question.resume["session_version"] = srow.version
        row.status = "ANSWERED"
        row.answered_at = self._clock.now_utc()
        next_row = self._session_repo.create_clarification(
            business_id=principal.business_id, firm_id=row.firm_id, session_id=session_id,
            auth_session_id=principal.auth_session_id, kind=question.kind.value,
            payload=question.model_dump(mode="json"), now=self._clock.now_utc(),
        )
        session = self._sessions.get_session(principal.business_id, session_id) if session_id else None
        self._db.commit()
        return UtteranceResult(
            run_id=run_id, trace_id=trace_id, outcome=UtteranceOutcome.NEEDS_CLARIFICATION,
            active_session=session, clarification=self._sessions._clar_view(next_row),
        )

    def _build_fill_op(
        self,
        resume: dict[str, Any],
        opt_value: str | None,
        value_text: str | None,
        unit: str | None,
        ungrounded: list[str] | None = None,
    ) -> Any:
        code = resume.get("issue_code", "")
        line_id = resume.get("line_id")
        if code in ("PARTY_AMBIGUOUS", "PARTY_MISSING", "PARTY_UNKNOWN") and opt_value and opt_value != "new":
            return SetParty(party=EntitySlot(id=UUID(opt_value), state=MatchState.CHOSEN))
        if code == "EMPTY_DRAFT" and opt_value and opt_value != "new":
            return AddLine(product=EntitySlot(id=UUID(opt_value), state=MatchState.CHOSEN))
        if code in ("PRODUCT_AMBIGUOUS", "PRODUCT_UNKNOWN") and opt_value and line_id:
            return UpdateLine(line_id=line_id, product=EntitySlot(id=UUID(opt_value), state=MatchState.CHOSEN))
        if code in ("PAYMENT_MISSING", "PAYMENT_SHORT", "PAYMENT_EXCEEDS_TOTAL") and opt_value:
            return SetPayments(parts=[PaymentPart(mode=PaymentMode(opt_value))])
        if (code == "RATE_MISSING" or code == "UNGROUNDED_VALUE" and "rate" in resume.get("path", "")) and value_text and line_id:
            num = parse_number(normalize(value_text))
            if num is not None:
                return UpdateLine(
                    line_id=line_id, rate_paise=parse_rupees(num),
                    rate_unit=canonical_unit(unit) if unit else None,
                    ungrounded=[field for field in (ungrounded or []) if field != "rate"],
                )
        if code == "AMOUNT_MISSING" and value_text:
            num = parse_number(normalize(value_text))
            if num is not None:
                return SetAmount(amount_paise=parse_rupees(num))
        if code in ("UNIT_MISSING", "UNIT_UNKNOWN", "UNIT_INCOMPATIBLE") and value_text and line_id:
            parsed_unit = canonical_unit(unit or normalize(value_text))
            if parsed_unit is not None:
                num = parse_number(normalize(value_text))
                return UpdateLine(
                    line_id=line_id, unit=parsed_unit,
                    quantity=str(num) if num is not None else None,
                )
            return None
        if code in ("QTY_MISSING", "UNGROUNDED_VALUE") and value_text and line_id:
            num = parse_number(normalize(value_text))
            if num is not None:
                return UpdateLine(
                    line_id=line_id, quantity=str(num),
                    unit=canonical_unit(unit) if unit else None,
                    ungrounded=[field for field in (ungrounded or []) if field != "quantity"],
                )
        return None

    def _to_open_info(self, business_id: UUID, row: DraftSession) -> OpenSessionInfo:
        draft = Draft.model_validate(row.draft)
        party_label = self._sessions._resolve_party_label(business_id, draft.party)
        return OpenSessionInfo(
            id=row.id,
            kind=draft.kind,
            status=row.status,
            version=row.version,
            party_id=draft.party.id,
            party_label=party_label,
            line_count=len(draft.lines),
            has_content=bool(draft.lines or draft.party.id or draft.amount_paise),
        )

    def _label_for_uuid(self, business_id: UUID, uid: UUID) -> str:
        party = self._db.scalar(select(Party).where(Party.id == uid, Party.business_id == business_id))
        if party is not None:
            return f"{party.name} ({party.locality})" if party.locality else party.name
        pinfos = self._catalogue.load_product_infos(business_id)
        if uid in pinfos:
            return pinfos[uid].name
        return str(uid)
