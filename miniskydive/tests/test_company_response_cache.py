"""Check the actual Responses wire payload, independent of the desktop and network."""
import asyncio
import copy
import json

import httpx
import pytest

from skydive_agent.agent.runtime import _FAST_OUTPUT
from skydive_agent.config import LLMConfig
from skydive_agent.llm import company_responses
from skydive_agent.llm.client import UnifiedDualModeLLM

GPT, DEEPSEEK = company_responses.MODELS


@pytest.fixture
def bridge(monkeypatch):
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        usage = {"input_tokens": 1200, "output_tokens": 4, "input_tokens_details": {"cached_tokens": 1024}}
        complete = {"type": "response.completed", "response": {"usage": usage}}
        return httpx.Response(200, text=(
            'data: {"type":"response.output_text.delta","delta":"ok"}\n\n'
            f"data: {json.dumps(complete)}\n\n"
        ))

    monkeypatch.setattr(company_responses, "_authorization", lambda: "Bearer test-only")
    return httpx.MockTransport(handler), requests


def test_actions_and_verifications_share_a_private_gpt_cache_key(bridge):
    transport, requests = bridge
    messages = [{"role": "user", "content": "act"}]

    async def run():
        async with httpx.AsyncClient(transport=transport) as http:
            cfg = LLMConfig(base_url=company_responses.BASE, model=GPT)
            llm = UnifiedDualModeLLM(cfg, http_client=http, session_id="private-session-name")
            assert [s async for s in llm.stream_fast_action(messages)] == ["ok"]
            result = await llm.reflect_low_thinking(messages)
            assert result.usage["prompt_tokens_details"]["cached_tokens"] == 1024
            child = llm.for_session("child")
            await child.reflect_low_thinking(messages)

    asyncio.run(run())
    action, reflect, child = requests
    key = action["prompt_cache_key"]
    assert key and key == reflect["prompt_cache_key"] != child["prompt_cache_key"]
    assert all(r["store"] is False and "private-session-name" not in json.dumps(r) for r in requests)


@pytest.mark.parametrize("model,effort,compact", [
    (GPT, "low", True), (GPT, "medium", True), (GPT, "high", False), (DEEPSEEK, "low", False),
])
def test_history_retains_goals_plan_changes_live_events_and_current_frames(bridge, model, effort, compact):
    transport, requests = bridge
    messages = [{"role": "system", "content": "unchanged"}, {"role": "user", "content": "keep original"}]
    for step in range(1, 13):
        plan = "20 mm" if step < 4 else "50 mm"
        note = "Live stream updates:\n- user said: wait\n" if step == 6 else ""
        text = (
            "[MODE: FAST_ACTION]\n"
            f"Timestamp: 2026-01-01 10:00:{step:02d}.000\n"
            "Goal: 把黑碗移到白盘并确认稳定\n"
            "Screenshot resolution: 1280x828 pixels (X in 0..1280, Y in 0..828).\n"
            f"Step: {step}/28 (fast {step}/12)\n"
            f"Previous action: click {step} 100 -> OK\n"
            f"{note}Active plan from planner: {plan}\n"
            'Inspect the latest screenshot and stream updates. If complete, emit `done "brief summary"`. '
            + _FAST_OUTPUT
        )
        messages += [
            {"role": "assistant", "content": f"click {step} 100"},
            {"role": "user", "content": [
                {"type": "text", "text": text},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,ABC{step}"}},
            ]},
        ]
    original = copy.deepcopy(messages)

    async def run():
        async with httpx.AsyncClient(transport=transport) as http:
            cfg = LLMConfig(base_url=company_responses.BASE, model=model, company_effort=effort)
            llm = UnifiedDualModeLLM(cfg, http_client=http)
            assert [s async for s in llm.stream_fast_action(messages)] == ["ok"]

    asyncio.run(run())
    assert messages == original
    assert ("prompt_cache_key" in requests[0]) == (model == GPT)
    sent = requests[0]["input"]
    assert sent[:2] == original[:2]
    assert sent[2::2] == original[2::2]
    texts = [m["content"][0]["text"] for m in sent[3::2]]
    assert "20 mm" in texts[0] and "50 mm" in texts[3] and "user said: wait" in texts[5]
    assert "Goal: " in texts[6]  # first full prompt after the live event
    assert ("Goal: " not in texts[1]) == compact
    assert ("50 mm" not in texts[4]) == compact
    assert all(f"Previous action: click {i} 100 -> OK" in t for i, t in enumerate(texts, 1))
    assert sent[-3:] == company_responses.convert(original[-3:])


def test_gpt_prompt_echo_is_removed_incrementally(monkeypatch):
    echo = (
        "Timestamp: 2026-01-01 10:00:00.000\nGoal: should not be executed\n"
        "Previous action: click 999 999 -> OK\n"
    )
    chunks = ["click 11 22 ", "USER: [MO", "DE: FAST_ACTION]\n", echo]

    async def fake_stream(client, cfg, messages, usage, **kwargs):
        for chunk in chunks:
            yield chunk

    monkeypatch.setattr(company_responses, "stream", fake_stream)

    async def run():
        cfg = LLMConfig(base_url=company_responses.BASE, model=GPT)
        llm = UnifiedDualModeLLM(cfg)
        try:
            return [part async for part in llm.stream_fast_action([{"role": "user", "content": "act"}])]
        finally:
            await llm.aclose()

    out = "".join(asyncio.run(run()))
    assert out.strip() == "click 11 22"
    assert "Timestamp:" not in out and "999 999" not in out
