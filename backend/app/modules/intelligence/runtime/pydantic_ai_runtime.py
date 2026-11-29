"""PydanticAI-backed AgentRuntime adapter."""

from __future__ import annotations

import asyncio
import time
from decimal import Decimal
from typing import TypeVar
from uuid import UUID

from pydantic import BaseModel
from pydantic_ai import Agent, PromptedOutput
from pydantic_ai.exceptions import ModelHTTPError

from app.core.config import Settings
from app.core.errors import LLMFailedError, LLMNotConfiguredError
from app.modules.intelligence.ports import AgentRun, AgentTask
from app.modules.observability.run_recorder import LlmCallRecorder

T = TypeVar("T", bound=BaseModel)


def _provider_error_message(status_code: int) -> str:
    if status_code in (500, 502, 503, 504):
        return "The AI provider is temporarily unavailable. Please try again shortly."
    if status_code == 429:
        return "The AI provider rate limit was reached. Please wait a moment and retry."
    if status_code in (401, 403):
        return "The AI provider rejected the request. Check the API key and model access."
    if status_code == 404:
        return "The configured AI model was not found. Check LLM_INTENT_MODEL."
    return f"The AI provider request failed (HTTP {status_code}). Check the model configuration."


class PydanticAIRuntime:
    """Executes structured LLM tasks using PydanticAI with timeout and cost logging."""

    def __init__(self, settings: Settings, recorder: LlmCallRecorder | None = None) -> None:
        self._settings = settings
        self._recorder = recorder

    def is_configured(self, agent: str) -> bool:
        """Return True if a model string is configured for the requested agent."""
        return bool(self.model_name(agent))

    def model_name(self, agent: str) -> str | None:
        """Return configured model string for 'intent' or 'sql'."""
        if agent == "sql":
            val = self._settings.effective_sql_model
            return val or None
        val = self._settings.LLM_INTENT_MODEL.strip()
        return val or None

    async def run(
        self,
        task: AgentTask[T],
        business_id: UUID,
        run_id: UUID | None = None,
    ) -> AgentRun[T]:
        """Run a PydanticAI Agent with timeout and record the llm_call."""
        model = self.model_name(task.agent)
        if not model:
            raise LLMNotConfiguredError(f"No model configured for agent={task.agent}.")

        t0 = time.perf_counter()
        status = "OK"
        err_msg: str | None = None
        resp_text = ""
        in_tok = 0
        out_tok = 0
        try:
            agent: Agent[None, T] = Agent(
                model=model,
                output_type=(
                    PromptedOutput(task.output_type)
                    if task.agent == "intent" and model.startswith("google:")
                    else task.output_type
                ),
                system_prompt=task.system_prompt,
                retries=task.schema_retries,
            )
            result = await asyncio.wait_for(agent.run(task.user_prompt), timeout=task.timeout_s)
            usage = result.usage()
            in_tok = int(usage.input_tokens or 0)
            out_tok = int(usage.output_tokens or 0)
            resp_text = result.output.model_dump_json()
            latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
            cost = self._estimate_cost(model, in_tok, out_tok)
            if self._recorder is not None:
                self._recorder.record(
                    run_id=run_id,
                    business_id=business_id,
                    agent=task.agent,
                    model=model,
                    system_prompt=task.system_prompt,
                    user_prompt=task.user_prompt,
                    response=resp_text,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    latency_ms=latency_ms,
                    cost_estimate=cost,
                    status=status,
                )
            return AgentRun(
                output=result.output,
                model=model,
                input_tokens=in_tok,
                output_tokens=out_tok,
                latency_ms=latency_ms,
                cost_estimate=cost,
                retries=0,
            )
        except TimeoutError as exc:
            status = "TIMEOUT"
            err_msg = "LLM call timed out."
            raise LLMFailedError(err_msg) from exc
        except ModelHTTPError as exc:
            status = "FAILED"
            err_msg = f"{type(exc).__name__}: {exc}"
            raise LLMFailedError(
                _provider_error_message(exc.status_code),
                details={"error": err_msg},
            ) from exc
        except Exception as exc:
            status = "FAILED"
            err_msg = f"{type(exc).__name__}: {exc}"
            raise LLMFailedError("LLM processing failed.", details={"error": err_msg}) from exc
        finally:
            if status != "OK" and self._recorder is not None:
                latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
                self._recorder.record(
                    run_id=run_id,
                    business_id=business_id,
                    agent=task.agent,
                    model=model,
                    system_prompt=task.system_prompt,
                    user_prompt=task.user_prompt,
                    response=resp_text,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    latency_ms=latency_ms,
                    cost_estimate=Decimal("0"),
                    status=status,
                    error=err_msg,
                )

    def _estimate_cost(self, model: str, in_tok: int, out_tok: int) -> Decimal:
        rates = self._settings.llm_prices.get(model)
        if not rates:
            return Decimal("0")
        in_cost = (Decimal(in_tok) / Decimal(1_000_000)) * Decimal(str(rates.get("input_per_m", 0)))
        out_cost = (Decimal(out_tok) / Decimal(1_000_000)) * Decimal(
            str(rates.get("output_per_m", 0))
        )
        return (in_cost + out_cost).quantize(Decimal("0.000001"))
