"""UtterancePipeline: 11-step cost-aware orchestration from text to Outcome."""

from __future__ import annotations

import time
import uuid
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import DomainError, LLMFailedError, LLMNotConfiguredError, NeedsAckError
from app.core.logging import get_logger
from app.core.tracing import get_trace_id, step
from app.db.models import DraftSession, Party, Utterance
from app.domain.clarifications import Clarification, ClarificationKind, Option, from_issue
from app.domain.draft import (
    Draft,
    EntitySlot,
    MatchState,
    PaymentMode,
    PaymentPart,
    SetAmount,
    SetParty,
    SetPayments,
    UpdateLine,
)
from app.domain.numbers_hi import extract_numbers, parse_number
from app.domain.issues import IssueCode
from app.domain.session_states import SessionEvent
from app.domain.text import normalize
from app.domain.units import canonical_unit
from app.modules.auth.schemas import Principal
from app.modules.catalogue.service import CatalogueService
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
from app.modules.intelligence.context import build_prompt_context, render_user_prompt
from app.modules.intelligence.fast_path import try_fast_path
from app.modules.intelligence.grounding import apply_guards
from app.modules.intelligence.ports import AgentRuntime, AgentTask
from app.modules.intelligence.schemas import AnswerClarification, IntentEnvelope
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
    IGNORED = "IGNORED"
    LLM_NOT_CONFIGURED = "LLM_NOT_CONFIGURED"
    NOT_UNDERSTOOD = "NOT_UNDERSTOOD"
    FAILED = "FAILED"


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
            if existing_utt is not None and req.active_session_id is not None:
                sess = self._sessions.get_session(principal.business_id, req.active_session_id)
                return UtteranceResult(
                    run_id=run_id, trace_id=trace_id,
                    outcome=UtteranceOutcome.DRAFT_UPDATED, active_session=sess,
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
            )
            fp_step.summary["hit"] = fast_env is not None

        envelope = fast_env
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
                    messages=[{"level": "warning", "text": "AI key not set. Use manual entry or fast-path commands."}],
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
                        messages=[{"level": "error", "text": exc.message}], llm_used=True,
                    )

            with step("guard", steps_log):
                guarded = apply_guards(envelope, text_norm, spans, ref_map)
                envelope = guarded.envelope
                ungrounded = guarded.ungrounded_paths

        with step("translate", steps_log):
            if len(envelope.actions) == 1 and isinstance(envelope.actions[0], AnswerClarification) and open_clar_row is not None:
                ans = envelope.actions[0]
                res = await self.answer_clarification(
                    clarification_id=open_clar_row.id,
                    principal=principal,
                    option_key=ans.option_key,
                    value_text=str(ans.value.value) if ans.value else ans.text,
                    unit=ans.unit,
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
                    llm_calls=llm_calls,
                    cost_estimate=cost,
                )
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
        )

    def _next_clarification(
        self, principal: Principal, session: SessionView
    ) -> tuple[SessionView, ClarificationView | None]:
        if session.ready or not session.issues:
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
        issue = evaluation.blocking[0]
        if issue.code in (IssueCode.PARTY_MISSING, IssueCode.PARTY_UNKNOWN, IssueCode.PRODUCT_UNKNOWN):
            index = self._catalogue.get_match_index(principal.business_id)
            candidates = index.products if issue.code == IssueCode.PRODUCT_UNKNOWN else index.parties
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
                    "Choose a product." if issue.code == IssueCode.PRODUCT_UNKNOWN else "Choose a party."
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
    ) -> UtteranceResult:
        """Deterministically resume a suspended clarification command (0 LLM calls)."""
        run_id = uuid.uuid4()
        trace_id = get_trace_id()
        row = self._session_repo.get_clarification(principal.business_id, clarification_id)
        if row is None or row.status != "OPEN":
            return UtteranceResult(
                run_id=run_id, trace_id=trace_id, outcome=UtteranceOutcome.FAILED,
                messages=[{"level": "error", "text": "Clarification not found."}],
            )
        clar = Clarification.model_validate(row.payload)
        resume = clar.resume
        rtype = resume.get("type")
        selected_opt = next((o for o in clar.options if o.key == option_key), None) if option_key else None
        if option_key and selected_opt is None:
            raise DomainError("INVALID_CLARIFICATION", "Choose one of the available options.")
        if value_text:
            parsed = try_fast_path(normalize(value_text), False, True, clar)
            if parsed and len(parsed.actions) == 1 and isinstance(parsed.actions[0], AnswerClarification):
                answer = parsed.actions[0]
                if answer.value is not None:
                    value_text = str(answer.value.value)
                    unit = answer.unit or unit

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

        if rtype == "RESUME_SESSION" and selected_opt and selected_opt.value:
            sid = UUID(selected_opt.value)
            srow = self._session_repo.get_session(principal.business_id, sid)
            if srow:
                row.status = "ANSWERED"
                row.answered_at = self._clock.now_utc()
                sess = self._sessions.transition(principal.business_id, sid, srow.version, SessionEvent.RESUME)
                return UtteranceResult(
                    run_id=run_id, trace_id=trace_id, outcome=UtteranceOutcome.SESSION_CHANGED, active_session=sess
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
                selected_value = selected_opt.value if selected_opt else None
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
                else:
                    op = self._build_fill_op(resume, selected_value, value_text, unit)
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

    def _build_fill_op(
        self,
        resume: dict[str, Any],
        opt_value: str | None,
        value_text: str | None,
        unit: str | None,
    ) -> Any:
        code = resume.get("issue_code", "")
        line_id = resume.get("line_id")
        if code in ("PARTY_AMBIGUOUS", "PARTY_MISSING", "PARTY_UNKNOWN") and opt_value and opt_value != "new":
            return SetParty(party=EntitySlot(id=UUID(opt_value), state=MatchState.CHOSEN))
        if code in ("PRODUCT_AMBIGUOUS", "PRODUCT_UNKNOWN") and opt_value and line_id:
            return UpdateLine(line_id=line_id, product=EntitySlot(id=UUID(opt_value), state=MatchState.CHOSEN))
        if code in ("PAYMENT_MISSING", "PAYMENT_SHORT") and opt_value:
            return SetPayments(parts=[PaymentPart(mode=PaymentMode(opt_value))])
        if (code == "RATE_MISSING" or code == "UNGROUNDED_VALUE" and "rate" in resume.get("path", "")) and value_text and line_id:
            num = parse_number(normalize(value_text))
            if num is not None:
                return UpdateLine(line_id=line_id, rate_paise=int(num * 100), rate_unit=canonical_unit(unit) if unit else None, ungrounded=[])
        if code == "AMOUNT_MISSING" and value_text:
            num = parse_number(normalize(value_text))
            if num is not None:
                return SetAmount(amount_paise=int(num * 100))
        if code in ("QTY_MISSING", "UNIT_MISSING", "UNGROUNDED_VALUE") and value_text and line_id:
            num = parse_number(normalize(value_text))
            if num is not None:
                return UpdateLine(line_id=line_id, quantity=str(num), unit=canonical_unit(unit) if unit else None, ungrounded=[])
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
