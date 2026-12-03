import json
from unittest.mock import AsyncMock

import httpx
import pytest
from langchain_openai import ChatOpenAI

from app.config import Settings
from app.contracts import DataContextResult
from app.reasoning import OpenAIReasoning, ReasoningUnavailable


@pytest.mark.parametrize("retry_succeeds", [True, False])
async def test_strict_openai_schema_and_transport_retry(monkeypatch, retry_succeeds):
    settings = Settings(openai_api_key="test-key", openai_model="gpt-4.1-mini", data_agent_model="")
    reasoning = OpenAIReasoning(settings)
    sleep = AsyncMock()
    monkeypatch.setattr("app.reasoning.asyncio.sleep", sleep)
    attempts = 0

    async def completion(request):
        nonlocal attempts
        attempts += 1
        payload = json.loads(request.content)
        assert payload["response_format"]["type"] == "json_schema"
        contract = payload["response_format"]["json_schema"]
        assert contract["strict"] is True
        assert contract["name"] == "DataContextResult"
        assert contract["schema"]["additionalProperties"] is False
        assert contract["schema"]["required"] == ["summary"]

        if attempts == 1:
            raise httpx.ReadTimeout("Connection stalled", request=request)
        if not retry_succeeds:
            raise httpx.ConnectError("Connection unavailable", request=request)
        return httpx.Response(200, json={
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "created": 1,
            "model": settings.openai_model,
            "choices": [{
                "index": 0, "finish_reason": "stop",
                "message": {"role": "assistant", "content": json.dumps({"summary": "Campaign found."})},
            }],
        })

    async with httpx.AsyncClient(transport=httpx.MockTransport(completion)) as client:
        reasoning.clients[settings.openai_model] = ChatOpenAI(
            model=settings.openai_model, api_key=settings.openai_api_key,
            http_async_client=client, max_retries=0,
        )
        if retry_succeeds:
            result = await reasoning.ask("data_context", DataContextResult, {})
            assert result == DataContextResult(summary="Campaign found.")
        else:
            with pytest.raises(ReasoningUnavailable, match="Could not connect to OpenAI"):
                await reasoning.ask("data_context", DataContextResult, {})

    assert attempts == 2
    sleep.assert_awaited_once()
