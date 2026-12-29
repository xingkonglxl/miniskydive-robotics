# Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
"""Reflection rescue must preserve strict chat-template role alternation."""
from __future__ import annotations

import asyncio
import copy
import json
from typing import Any

import httpx
import pytest

from skydive_agent.config import LLMConfig
from skydive_agent.llm.client import UnifiedDualModeLLM


def _cfg() -> LLMConfig:
    return LLMConfig(base_url="http://127.0.0.1:9/v1", model="test-model", api_key_value="k", dialect="qwen4")


def _response(*, content: str = "", reasoning: str = "") -> httpx.Response:
    message: dict[str, str] = {"content": content}
    if reasoning:
        message["reasoning_content"] = reasoning
    return httpx.Response(
        200,
        json={"choices": [{"message": message}], "usage": {"prompt_tokens": 100}},
    )


def _run_reflect(
    messages: list[dict[str, Any]], *, rescue_content: str = "", primary_content: str = ""
) -> tuple[Any, list[dict[str, Any]]]:
    payloads: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/_dedup_health"):
            return httpx.Response(404)
        payloads.append(json.loads(request.content))
        if len(payloads) == 1:
            return _response(content=primary_content, reasoning="" if primary_content else "deep thoughts about the screen")
        return _response(content=rescue_content)

    async def call() -> Any:
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        try:
            return await UnifiedDualModeLLM(_cfg(), http_client=client).reflect_low_thinking(messages)
        finally:
            await client.aclose()

    return asyncio.run(call()), payloads


@pytest.mark.parametrize(
    ("mode", "messages"),
    [
        (
            "merge",
            [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": "first"},
                {"role": "assistant", "content": "ok"},
                {"role": "user", "content": "reflect now"},
            ],
        ),
        (
            "multimodal",
            [
                {"role": "system", "content": "sys"},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "reflect on this screenshot"},
                        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AAAA"}},
                    ],
                },
            ],
        ),
        (
            "append",
            [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": "hi"},
                {"role": "assistant", "content": "ok"},
            ],
        ),
    ],
)
def test_rescue_preserves_alternating_roles(mode: str, messages: list[dict[str, Any]]) -> None:
    original = copy.deepcopy(messages)
    result, payloads = _run_reflect(
        messages,
        rescue_content='{"task_completed": true, "should_continue": false, "next_action_plan": ""}',
    )
    assert "task_completed" in result.content and len(payloads) == 2
    expected_roles = ["system", "user"] if mode == "multimodal" else ["system", "user", "assistant", "user"]
    assert [m["role"] for m in payloads[1]["messages"]] == expected_roles

    rescue = payloads[1]["messages"][-1]["content"]
    if mode == "multimodal":
        assert isinstance(rescue, list) and len(rescue) == 3
        assert rescue[:2] == messages[-1]["content"]
        assert rescue[2]["type"] == "text"
        rescue_text = rescue[2]["text"]
    else:
        assert isinstance(rescue, str)
        rescue_text = rescue
    if mode == "merge":
        assert rescue_text.startswith("reflect now")
    elif mode == "append":
        assert rescue_text.startswith("[Completed reasoning excerpt]")
    assert "deep thoughts about the screen" in rescue_text
    assert "Output ONLY the final valid JSON object" in rescue_text
    assert messages == original


def test_primary_response_skips_rescue_request() -> None:
    result, payloads = _run_reflect(
        [{"role": "user", "content": "reflect"}],
        primary_content='{"task_completed": true, "should_continue": false, "next_action_plan": ""}',
    )
    assert len(payloads) == 1 and "task_completed" in result.content
