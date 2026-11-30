from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import BaseModel, SecretStr
from pydantic_ai.exceptions import ModelConnectionError, ModelHTTPError, UserError
from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models.function import FunctionModel

from app.core.config import Settings
from app.core.errors import LLMFailedError, LLMNotConfiguredError, LLMUnavailableError
from app.modules.intelligence.ports import AgentRun, AgentTask
from app.modules.intelligence.runtime import pydantic_ai_runtime
from app.modules.intelligence.runtime.pydantic_ai_runtime import PydanticAIRuntime


class _Output(BaseModel):
    value: str


@pytest.mark.asyncio
@pytest.mark.parametrize("local_fails", [False, True])
async def test_local_model_is_first_and_online_is_fallback(
    monkeypatch: pytest.MonkeyPatch, local_fails: bool,
) -> None:
    runtime = PydanticAIRuntime(Settings(
        _env_file=None, LLM_LOCAL_MODEL="qwen2.5:7b",
        LLM_INTENT_MODEL="groq:openai/gpt-oss-20b", GROQ_API_KEY=SecretStr("test"),
    ))
    result = AgentRun(
        output=_Output(value="ok"), model="test", input_tokens=1, output_tokens=1,
        latency_ms=1, cost_estimate=Decimal(0), retries=0,
    )
    responses = [LLMUnavailableError("Local unavailable"), result] if local_fails else [result]
    run_model = AsyncMock(side_effect=responses)
    monkeypatch.setattr(runtime, "_run_model", run_model)
    task = AgentTask(
        agent="intent", system_prompt="", user_prompt="", output_type=_Output,
        timeout_s=2, schema_retries=0,
    )

    assert runtime.is_configured("intent")
    assert await runtime.run(task, uuid4()) == result
    assert [call.args[3] for call in run_model.call_args_list] == (
        ["ollama:qwen2.5:7b", "groq:openai/gpt-oss-20b"] if local_fails
        else ["ollama:qwen2.5:7b"]
    )


@pytest.mark.asyncio
async def test_invalid_local_output_does_not_fall_back_online(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = PydanticAIRuntime(Settings(
        _env_file=None, LLM_LOCAL_MODEL="qwen2.5:7b",
        LLM_INTENT_MODEL="groq:openai/gpt-oss-20b", GROQ_API_KEY=SecretStr("test"),
    ))
    run_model = AsyncMock(side_effect=LLMFailedError("Invalid model response"))
    monkeypatch.setattr(runtime, "_run_model", run_model)
    task = AgentTask(
        agent="intent", system_prompt="", user_prompt="", output_type=_Output,
        timeout_s=2, schema_retries=0,
    )
    with pytest.raises(LLMFailedError, match="Invalid model response"):
        await runtime.run(task, uuid4())
    assert [call.args[3] for call in run_model.call_args_list] == ["ollama:qwen2.5:7b"]


@pytest.mark.asyncio
async def test_local_provider_connection_error_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FailingAgent:
        async def run(self, _prompt: str) -> None:
            raise ModelConnectionError("qwen2.5:7b", "connection refused")

    monkeypatch.setattr(pydantic_ai_runtime, "Agent", lambda **_kwargs: FailingAgent())
    runtime = PydanticAIRuntime(Settings(
        _env_file=None, LLM_LOCAL_MODEL="qwen2.5:7b", LLM_INTENT_MODEL="",
    ))
    task = AgentTask(
        agent="intent", system_prompt="", user_prompt="", output_type=_Output,
        timeout_s=2, schema_retries=0,
    )
    with pytest.raises(LLMUnavailableError):
        await runtime.run(task, uuid4())


@pytest.mark.asyncio
async def test_local_intent_instructions_prevent_invented_payment_amount(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agent_class = pydantic_ai_runtime.Agent
    captured = {}

    def local_agent(**kwargs):
        captured.update(kwargs)
        kwargs["model"] = FunctionModel(
            lambda _messages, _info: ModelResponse(parts=[TextPart('{"value":"ok"}')])
        )
        return agent_class(**kwargs)

    monkeypatch.setattr(pydantic_ai_runtime, "Agent", local_agent)
    runtime = PydanticAIRuntime(Settings(_env_file=None, LLM_LOCAL_MODEL="qwen2.5:7b"))
    task = AgentTask(
        agent="intent", system_prompt="test", user_prompt="hello", output_type=_Output,
        timeout_s=2, schema_retries=0,
    )
    assert (await runtime.run(task, uuid4())).output.value == "ok"
    assert "Do not calculate payment amounts" in captured["system_prompt"]
    assert captured["model_settings"]["temperature"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(("model", "effort"), [
    ("qwen3.5:4b-q4_K_M", "none"), ("qwen3:8b", "none"), ("qwen2.5:7b", None),
])
@pytest.mark.parametrize("agent", ["intent", "sql"])
async def test_local_thinking_models_use_fast_mode(
    monkeypatch: pytest.MonkeyPatch, model: str, effort: str | None, agent: str,
) -> None:
    agent_class = pydantic_ai_runtime.Agent
    captured = {}

    def local_agent(**kwargs):
        captured.update(kwargs)
        kwargs["model"] = FunctionModel(
            lambda _messages, _info: ModelResponse(parts=[TextPart('{"value":"ok"}')])
        )
        return agent_class(**kwargs)

    monkeypatch.setattr(pydantic_ai_runtime, "Agent", local_agent)
    runtime = PydanticAIRuntime(Settings(_env_file=None, LLM_LOCAL_MODEL=model))
    task = AgentTask(
        agent=agent, system_prompt="", user_prompt="hello", output_type=_Output,
        timeout_s=2, schema_retries=0,
    )
    assert (await runtime.run(task, uuid4())).output.value == "ok"
    assert captured["model_settings"].get("openai_reasoning_effort") == effort


@pytest.mark.asyncio
async def test_groq_model_requires_its_key() -> None:
    runtime = PydanticAIRuntime(Settings(
        _env_file=None, LLM_INTENT_MODEL="groq:openai/gpt-oss-20b",
    ))
    task = AgentTask(
        agent="intent", system_prompt="", user_prompt="", output_type=_Output,
        timeout_s=1, schema_retries=0,
    )
    assert not runtime.is_configured("intent")
    with pytest.raises(LLMNotConfiguredError, match="GROQ_API_KEY"):
        await runtime.run(task, uuid4())


@pytest.mark.asyncio
@pytest.mark.parametrize("agent", ["intent", "sql"])
async def test_groq_output_uses_prompted_schema(
    monkeypatch: pytest.MonkeyPatch, agent: str,
) -> None:
    agent_class = pydantic_ai_runtime.Agent
    captured = {}

    def respond(messages, info):
        captured["output_tools"] = info.output_tools
        return ModelResponse(parts=[TextPart('{"value":"ok"}')])

    def local_agent(**kwargs):
        captured["model"] = kwargs["model"]
        kwargs["model"] = FunctionModel(respond)
        return agent_class(**kwargs)

    monkeypatch.setattr(pydantic_ai_runtime, "Agent", local_agent)
    runtime = PydanticAIRuntime(Settings(
        _env_file=None, GROQ_API_KEY=SecretStr("test-key"),
        LLM_INTENT_MODEL="groq:openai/gpt-oss-20b",
        LLM_SQL_MODEL="groq:openai/gpt-oss-120b",
    ))
    task = AgentTask(
        agent=agent, system_prompt="", user_prompt="", output_type=_Output,
        timeout_s=2, schema_retries=0,
    )
    assert runtime.is_configured(agent)
    result = await runtime.run(task, uuid4())
    assert result.output.value == "ok"
    assert captured["output_tools"] == []
    assert captured["model"].model_name == (
        "openai/gpt-oss-120b" if agent == "sql" else "openai/gpt-oss-20b"
    )


@pytest.mark.asyncio
async def test_agent_model_configuration_error_is_reported_as_llm_failure(monkeypatch) -> None:
    def reject_model(**_kwargs):
        raise UserError("Unknown model")

    monkeypatch.setattr(pydantic_ai_runtime, "Agent", reject_model)
    runtime = PydanticAIRuntime(Settings(LLM_INTENT_MODEL="unrecognized-model"))
    task = AgentTask(
        agent="intent",
        system_prompt="",
        user_prompt="",
        output_type=_Output,
        timeout_s=1,
        schema_retries=0,
    )

    with pytest.raises(LLMFailedError, match="LLM processing failed"):
        await runtime.run(task, uuid4())


@pytest.mark.parametrize(
    ("status_code", "message"),
    [
        (503, "temporarily unavailable"),
        (429, "rate limit"),
        (413, "size or token limit"),
        (401, "API key and model access"),
    ],
)
@pytest.mark.asyncio
async def test_provider_http_errors_have_actionable_messages(
    monkeypatch: pytest.MonkeyPatch,
    status_code: int,
    message: str,
) -> None:
    class FailingAgent:
        async def run(self, _prompt: str) -> None:
            raise ModelHTTPError(
                status_code=status_code,
                model_name="google:gemini-test",
                body={"error": "provider failure"},
            )

    monkeypatch.setattr(pydantic_ai_runtime, "Agent", lambda **_kwargs: FailingAgent())
    runtime = PydanticAIRuntime(Settings(LLM_INTENT_MODEL="google:gemini-test"))
    task = AgentTask(
        agent="intent",
        system_prompt="",
        user_prompt="",
        output_type=_Output,
        timeout_s=1,
        schema_retries=0,
    )

    with pytest.raises(LLMFailedError, match=message):
        await runtime.run(task, uuid4())


@pytest.mark.asyncio
async def test_google_intent_output_is_validated_without_provider_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agent_class = pydantic_ai_runtime.Agent
    captured = {}

    def respond(messages, info):
        captured["output_tools"] = info.output_tools
        return ModelResponse(parts=[TextPart('{"value":"ok"}')])

    def local_agent(**kwargs):
        kwargs["model"] = FunctionModel(respond)
        return agent_class(**kwargs)

    monkeypatch.setattr(pydantic_ai_runtime, "Agent", local_agent)
    runtime = PydanticAIRuntime(Settings(LLM_INTENT_MODEL="google:gemini-3.1-flash-lite"))
    task = AgentTask(
        agent="intent",
        system_prompt="",
        user_prompt="test",
        output_type=_Output,
        timeout_s=2,
        schema_retries=0,
    )

    result = await runtime.run(task, uuid4())

    assert result.output.value == "ok"
    assert captured["output_tools"] == []
