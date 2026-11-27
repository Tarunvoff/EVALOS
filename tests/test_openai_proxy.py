from __future__ import annotations

import json
import pytest
from httpx import ASGITransport, AsyncClient

from evalos.api.app import app
from evalos.pipeline import ProviderRegistry
from evalos.providers.base import BaseProvider
from evalos.types import StreamEvent


class FakeOpenAIProxyProvider(BaseProvider):
    name = "fake_openai_proxy"

    async def generate(self, *, model: str, messages: list[dict], **kwargs) -> dict:
        system = messages[0]["content"] if messages else ""
        user = messages[1]["content"] if len(messages) > 1 else ""

        if "generate evaluation criteria" in system:
            return {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                [
                                    {
                                        "name": "clarity",
                                        "description": "Clear response",
                                        "weight": 1.0,
                                        "threshold": 0.7,
                                    }
                                ]
                            )
                        }
                    }
                ]
            }

        if "adversarial evaluator" in system:
            return {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "results": [
                                        {
                                            "name": "clarity",
                                            "score": 0.95,
                                            "passed": True,
                                            "rationale": "Clear and well structured",
                                            "confidence": 0.95,
                                        }
                                    ]
                                }
                            )
                        }
                    }
                ]
            }

        return {
            "choices": [
                {
                    "message": {
                        "content": "OpenAI proxy response through EvalOS reliability runtime."
                    }
                }
            ],
            "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
        }

    async def stream(self, *, model: str, messages: list[dict]):
        yield StreamEvent(type="text", data={"choices": [{"delta": {"content": "OpenAI "}}]})
        yield StreamEvent(type="text", data={"choices": [{"delta": {"content": "streaming "}}]})
        yield StreamEvent(type="text", data={"choices": [{"delta": {"content": "works."}}]})
        yield StreamEvent(type="done", data=None)


@pytest.fixture(autouse=True)
def _register_fake_provider(monkeypatch):
    ProviderRegistry.register("fake_openai_proxy", FakeOpenAIProxyProvider)
    monkeypatch.setenv("EVALOS_PROVIDER", "fake_openai_proxy")


@pytest.mark.asyncio
async def test_models_endpoints():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. List models
        res = await client.get("/v1/models")
        assert res.status_code == 200
        data = res.json()
        assert data["object"] == "list"
        model_ids = [m["id"] for m in data["data"]]
        assert "evalos-reliability-runtime" in model_ids

        # 2. Get specific model
        res_single = await client.get("/v1/models/llama3:latest")
        assert res_single.status_code == 200
        assert res_single.json()["id"] == "llama3:latest"


@pytest.mark.asyncio
async def test_chat_completions_sync():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        payload = {
            "model": "fake-model",
            "messages": [
                {"role": "system", "content": "You are a test assistant."},
                {"role": "user", "content": "Say hello!"},
            ],
            "stream": False,
            "optimize_for": ["clarity"],
        }
        res = await client.post("/v1/chat/completions", json=payload)
        assert res.status_code == 200

        # Check standard OpenAI response format
        data = res.json()
        assert data["object"] == "chat.completion"
        assert len(data["choices"]) == 1
        assert data["choices"][0]["message"]["role"] == "assistant"
        assert "OpenAI proxy response" in data["choices"][0]["message"]["content"]
        assert data["choices"][0]["finish_reason"] == "stop"
        assert "usage" in data
        assert data["usage"]["total_tokens"] > 0

        # Check EvalOS reliability metadata
        assert "evalos" in data
        assert data["evalos"]["invariants_verified"] is True
        assert data["evalos"]["quality_score"] >= 0.7

        # Check custom EvalOS response headers
        assert "X-EvalOS-Repairs" in res.headers
        assert "X-EvalOS-Quality-Score" in res.headers
        assert "X-EvalOS-Rollback-Count" in res.headers
        assert res.headers["X-EvalOS-Invariants-Verified"] == "true"


@pytest.mark.asyncio
async def test_chat_completions_streaming():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        payload = {
            "model": "fake-model",
            "messages": [{"role": "user", "content": "Stream me!"}],
            "stream": True,
        }
        res = await client.post("/v1/chat/completions", json=payload)
        assert res.status_code == 200
        assert "text/event-stream" in res.headers["content-type"]

        lines = res.text.strip().split("\n\n")
        assert len(lines) >= 3

        # First line is assistant role declaration
        first_line = lines[0].replace("data: ", "")
        first_chunk = json.loads(first_line)
        assert first_chunk["object"] == "chat.completion.chunk"
        assert first_chunk["choices"][0]["delta"]["role"] == "assistant"

        # Content lines
        content_accumulated = ""
        for line in lines[1:-1]:
            if line == "data: [DONE]":
                continue
            raw_data = line.replace("data: ", "")
            chunk = json.loads(raw_data)
            delta_content = chunk["choices"][0]["delta"].get("content")
            if delta_content:
                content_accumulated += delta_content

        assert "OpenAI" in content_accumulated or "works" in content_accumulated
        # Last element should be [DONE]
        assert lines[-1] == "data: [DONE]"
