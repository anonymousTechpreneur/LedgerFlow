"""PydanticAI-backed AgentRuntime adapter."""

from __future__ import annotations

import asyncio
import time
from decimal import Decimal
from typing import TypeVar
from uuid import UUID

from groq import AsyncGroq
from openai import APIConnectionError, AsyncOpenAI
from pydantic import BaseModel
from pydantic_ai import Agent, PromptedOutput
from pydantic_ai.exceptions import ModelConnectionError, ModelHTTPError
from pydantic_ai.models.groq import GroqModel
from pydantic_ai.models.openai import OpenAIChatModel, OpenAIChatModelSettings
from pydantic_ai.providers.groq import GroqProvider
from pydantic_ai.providers.openai import OpenAIProvider

from app.core.config import Settings
from app.core.errors import LLMFailedError, LLMNotConfiguredError, LLMUnavailableError
from app.core.logging import get_logger
from app.modules.intelligence.ports import AgentRun, AgentTask
from app.modules.intelligence.schemas import ClarificationInterpretation, DraftEditInterpretation
from app.modules.observability.run_recorder import LlmCallRecorder

T = TypeVar("T", bound=BaseModel)
log = get_logger(__name__)


def _provider_error_message(status_code: int) -> str:
    if status_code in (500, 502, 503, 504):
        return "The AI provider is temporarily unavailable. Please try again shortly."
    if status_code == 429:
        return "The AI provider rate limit was reached. Please wait a moment and retry."
    if status_code == 413:
        return (
            "The AI request exceeds the provider's size or token limit. "
            "Try a shorter request or reduce open drafts."
        )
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
        online = self._online_model_name(agent)
        return bool(self._settings.LLM_LOCAL_MODEL.strip() or (
            online and (
                not online.startswith("groq:")
                or self._settings.GROQ_API_KEY.get_secret_value().strip()
            )
        ))

    def model_name(self, agent: str) -> str | None:
        """Return configured model string for 'intent' or 'sql'."""
        local = self._settings.LLM_LOCAL_MODEL.strip()
        return f"ollama:{local}" if local else self._online_model_name(agent)

    def _online_model_name(self, agent: str) -> str | None:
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
        """Try local inference first, then the configured online model."""
        local = self._settings.LLM_LOCAL_MODEL.strip()
        online = self._online_model_name(task.agent)
        if not local and not online:
            raise LLMNotConfiguredError(f"No model configured for agent={task.agent}.")
        if local:
            try:
                return await self._run_model(task, business_id, run_id, f"ollama:{local}")
            except LLMUnavailableError as exc:
                log.warning("llm.local_unavailable", reason=exc.message)
                if not online or (
                    online.startswith("groq:")
                    and not self._settings.GROQ_API_KEY.get_secret_value().strip()
                ):
                    raise LLMUnavailableError(
                        "Local AI is unavailable and no online AI is configured."
                    ) from exc
        if (
            online and online.startswith("groq:")
            and not self._settings.GROQ_API_KEY.get_secret_value().strip()
        ):
            raise LLMNotConfiguredError("Groq is not configured. Set GROQ_API_KEY.")
        if not online:
            raise LLMNotConfiguredError(f"No online model configured for agent={task.agent}.")
        return await self._run_model(task, business_id, run_id, online)

    async def _run_model(
        self, task: AgentTask[T], business_id: UUID, run_id: UUID | None, model: str,
    ) -> AgentRun[T]:
        t0 = time.perf_counter()
        status = "OK"
        err_msg: str | None = None
        resp_text = ""
        in_tok = 0
        out_tok = 0
        system_prompt = task.system_prompt
        try:
            if model.startswith("ollama:"):
                agent_model = OpenAIChatModel(
                    model.removeprefix("ollama:"),
                    provider=OpenAIProvider(openai_client=AsyncOpenAI(
                        base_url=self._settings.OLLAMA_BASE_URL,
                        api_key="ollama",
                        max_retries=0,
                    )),
                )
            elif model.startswith("groq:"):
                agent_model = GroqModel(
                    model.removeprefix("groq:"),
                    provider=GroqProvider(groq_client=AsyncGroq(
                        api_key=self._settings.GROQ_API_KEY.get_secret_value(), max_retries=0,
                    )),
                )
            else:
                agent_model = model
            if (
                model.startswith("ollama:") and task.agent == "intent"
                and task.output_type not in (ClarificationInterpretation, DraftEditInterpretation)
            ):
                system_prompt += (
                    "\n\nImportant: Do not calculate payment amounts. If only the payment method "
                    "is spoken, set payment amount to null. Set firm to null unless its name is "
                    "spoken. For every number, source_text must contain only the exact number "
                    "words, not the unit or currency. For 'Ram se 2 kilo chana 50 rupaye kilo "
                    "kharida', use \"firm\": null, "
                    '"quantity": {"value": 2, "source_text": "2"}, '
                    '"rate": {"value": 50, "source_text": "50"}. For a UPI sale without a stated '
                    'payment amount, use "payments": [{"mode": "DIGITAL", "amount": null}].'
                )
            local_settings: OpenAIChatModelSettings | None = None
            if model.startswith("ollama:"):
                local_settings = OpenAIChatModelSettings(temperature=0)
                if model.removeprefix("ollama:").lower().startswith(("qwen3:", "qwen3.5:")):
                    local_settings["openai_reasoning_effort"] = "none"
            agent: Agent[None, T] = Agent(
                model=agent_model,
                output_type=(
                    PromptedOutput(task.output_type)
                    if model.startswith(("groq:", "ollama:")) or (
                        task.agent == "intent" and model.startswith("google:")
                    )
                    else task.output_type
                ),
                system_prompt=system_prompt,
                model_settings=local_settings,
                retries=task.schema_retries,
            )
            timeout = (
                self._settings.LLM_LOCAL_TIMEOUT_S
                if model.startswith("ollama:") else task.timeout_s
            )
            result = await asyncio.wait_for(agent.run(task.user_prompt), timeout=timeout)
            usage = result.usage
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
                    system_prompt=system_prompt,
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
            raise LLMUnavailableError(err_msg) from exc
        except (APIConnectionError, ModelConnectionError) as exc:
            status = "FAILED"
            err_msg = f"{type(exc).__name__}: connection failed"
            raise LLMUnavailableError("The AI provider could not be reached.") from exc
        except ModelHTTPError as exc:
            status = "FAILED"
            err_msg = f"{type(exc).__name__}: {exc}"
            error_type = (
                LLMUnavailableError if exc.status_code in (404, 429, 500, 502, 503, 504)
                else LLMFailedError
            )
            raise error_type(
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
                    system_prompt=system_prompt,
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
