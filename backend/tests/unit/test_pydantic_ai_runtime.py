from uuid import uuid4

import pytest
from pydantic import BaseModel
from pydantic_ai.exceptions import ModelHTTPError, UserError
from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models.function import FunctionModel

from app.core.config import Settings
from app.core.errors import LLMFailedError
from app.modules.intelligence.ports import AgentTask
from app.modules.intelligence.runtime import pydantic_ai_runtime
from app.modules.intelligence.runtime.pydantic_ai_runtime import PydanticAIRuntime


class _Output(BaseModel):
    value: str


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
