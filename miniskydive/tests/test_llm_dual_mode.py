# Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from skydive_agent.agent.action_stream import ActionStream
from skydive_agent.config import LLMConfig
from skydive_agent.llm.client import UnifiedDualModeLLM
from skydive_agent.llm.realtime_bridge import build_realtime_endpoint


def test_deepseek_official_api_uses_top_level_thinking_switch():
    """api.deepseek.com ignores `chat_template_kwargs`, so fast mode would silently keep thinking enabled."""
    llm = UnifiedDualModeLLM(LLMConfig(base_url="https://api.deepseek.com/v1", model="deepseek-flash"))
    fast = llm.build_fast_action_payload([])
    slow = llm.build_low_reflect_payload([])
    assert fast["thinking"] == {"type": "disabled"}
    assert slow["thinking"] == {"type": "enabled"}
    assert slow["reasoning_effort"] == "low"
    assert "chat_template_kwargs" not in fast and "chat_template_kwargs" not in slow

    # Self-hosted endpoints keep the template switch.
    vllm = UnifiedDualModeLLM(LLMConfig(base_url="http://127.0.0.1:8000/v1", model="deepseek-flash"))
    fast = vllm.build_fast_action_payload([])
    assert fast["chat_template_kwargs"]["enable_thinking"] is False and "thinking" not in fast


@pytest.mark.parametrize("url", ["https://proxy.example/api.deepseek.com/v1", "https://api.deepseek.com.example/v1"])
def test_deepseek_host_mentioned_by_a_proxy_keeps_vllm_template_kwargs(url):
    proxy = UnifiedDualModeLLM(LLMConfig(base_url=url, dialect="vllm"))
    fast = proxy.build_fast_action_payload([])
    slow = proxy.build_low_reflect_payload([])
    assert "thinking" not in fast and "thinking" not in slow
    assert fast["chat_template_kwargs"]["enable_thinking"] is False
    assert slow["chat_template_kwargs"]["enable_thinking"] is True


@pytest.mark.parametrize(
    ("effort", "thinking", "sent"),
    [("high", "enabled", "high"), ("none", "disabled", None), ("disabled", "disabled", None), ("", "enabled", None)],
)
def test_deepseek_official_reflection_respects_configured_effort(effort, thinking, sent):
    llm = UnifiedDualModeLLM(
        LLMConfig(base_url="https://api.deepseek.com/v1", model="deepseek-flash", reflect_reasoning_effort=effort)
    )
    payload = llm.build_low_reflect_payload([])
    assert payload["thinking"] == {"type": thinking}
    assert payload.get("reasoning_effort") == sent


def test_deepseek_official_api_skips_prefill():
    requests: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        requests.append(req)
        return httpx.Response(200, json={"choices": []})

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            cfg = LLMConfig(base_url="https://api.deepseek.com/v1", model="deepseek-flash")
            assert await UnifiedDualModeLLM(cfg, http_client=client).prefill_cache([{"role": "user", "content": "x"}]) == 0.0

    asyncio.run(run())
    assert requests == []


def test_qwen4_and_deepseek_dialects_toggle_thinking_correctly():
    qwen_llm = UnifiedDualModeLLM(LLMConfig(dialect="qwen4", model="Qwen4-35B-A3B"))
    q_fast = qwen_llm.build_fast_action_payload([{"role": "user", "content": "hi"}])
    assert q_fast["stream"] is True
    assert q_fast["chat_template_kwargs"]["enable_thinking"] is False
    assert "thinking" not in q_fast

    q_ref = qwen_llm.build_low_reflect_payload([{"role": "user", "content": "reflect"}])
    assert q_ref["stream"] is False
    assert q_ref["reasoning_effort"] == "low"
    assert q_ref["chat_template_kwargs"]["enable_thinking"] is True
    assert q_ref["response_format"] == {"type": "json_object"}

    ds_llm = UnifiedDualModeLLM(LLMConfig(dialect="deepseek", model="vision-model-fast"))
    d_fast = ds_llm.build_fast_action_payload([{"role": "user", "content": "hi"}])
    assert d_fast["stream"] is True
    assert d_fast["chat_template_kwargs"] == {"enable_thinking": False, "thinking_mode": "chat"}

    d_ref = ds_llm.build_low_reflect_payload([{"role": "user", "content": "reflect"}])
    assert d_ref["stream"] is False
    assert d_ref["temperature"] == 0.2
    assert d_ref["response_format"] == {"type": "json_object"}
    assert d_ref["chat_template_kwargs"] == {
        "enable_thinking": True,
        "thinking_mode": "thinking",
        "reasoning_effort": "low",
    }


def test_sse_stream_and_low_reflection_mock_transport():
    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode())
        if body["stream"]:
            sse = (
                'data: {"choices":[{"delta":{"content":"click 500 500\\n"}}]}\n\n'
                'data: {"choices":[],"usage":{"prompt_tokens":1024,"prompt_tokens_details":{"cached_tokens":900}}}\n\n'
                "data: [DONE]\n\n"
            )
            return httpx.Response(200, content=sse.encode(), headers={"content-type": "text/event-stream"})
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "reasoning_content": "Checked screenshot",
                            "content": json.dumps({
                                "task_completed": True,
                                "should_continue": False,
                                "next_action_plan": "",
                                "reason": "ok",
                                "confidence": 0.95,
                            }),
                        }
                    }
                ],
                "usage": {"prompt_tokens": 1400, "prompt_tokens_details": {"cached_tokens": 1024}},
            },
        )

    async def run():
        http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        llm = UnifiedDualModeLLM(LLMConfig(dialect="qwen4"), http_client=http)
        chunks = [c async for c in llm.stream_fast_action([{"role": "user", "content": "x"}])]
        usage_fast = dict(llm.last_usage)
        ref = await llm.reflect_low_thinking([{"role": "user", "content": "y"}])
        await http.aclose()
        return "".join(chunks), usage_fast, ref

    text, usage_fast, ref = asyncio.run(run())
    assert text == "click 500 500\n"
    assert usage_fast["prompt_tokens_details"]["cached_tokens"] == 900
    assert ref.usage["prompt_tokens_details"]["cached_tokens"] == 1024


@pytest.mark.parametrize(
    "tail",
    [
        "",
        'data: {"error":{"message":"upstream failed"}}',
        "data: not-json",
        "unexpected line",
        'data: {"choices":[null]}',
        'data: {"choices":[{"finish_reason":"length"}]}',
        'data: {"choices":[{"finish_reason":"content_filter"}]}',
    ],
)
def test_interrupted_stream_never_flushes_partial_action(tail):
    body = 'data: {"choices":[{"delta":{"content":"noop\\nclick 100 2"}}]}\n\n'
    if tail:
        body += tail + "\n\ndata: [DONE]\n\n"

    async def run():
        def handler(req):
            assert req.url.host == "vendor.example"
            return httpx.Response(200, text=body)

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as http:
            llm = UnifiedDualModeLLM(
                LLMConfig(
                    base_url="https://vendor.example/v1",
                    fallback_base_url="https://backup.example/v1",
                ),
                http_client=http,
            )
            rt = SimpleNamespace(llm=llm, _cancel_event=asyncio.Event())
            stream = ActionStream(rt, step=1, quick=True, early_partial=False, prior_open=None)
            queue = asyncio.Queue()
            with pytest.raises(RuntimeError, match="Fast action LLM"):
                await stream._stream_commands([{"role": "user", "content": "x"}], queue)
            assert queue.get_nowait().verb == "noop"
            assert queue.empty()

    asyncio.run(run())


def test_remote_provider_retries_only_rejected_options():
    seen = []

    def handler(request):
        assert str(request.url) == "https://vendor.example/v1/chat/completions?version=2"
        body = json.loads(request.content)
        assert "chat_template_kwargs" not in body
        for key in ("stream_options", "response_format", "reasoning_effort"):
            if key in body:
                seen.append(key)
                return httpx.Response(400, json={"error": f"unsupported field {key}"})
        if body["stream"]:
            return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}')
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    async def run():
        cfg = LLMConfig(base_url="https://vendor.example/v1?version=2", model="vision")
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            llm = UnifiedDualModeLLM(cfg, http_client=http)
            messages = [{"role": "user", "content": "hi"}]
            assert [s async for s in llm.stream_fast_action(messages)] == ["ok"]
            cfg.dialect = "openai"
            assert (await llm.reflect_low_thinking(messages)).content == "{}"
            cfg.base_url = "https://openai.example/openai/deployments/x?version=2"
            url, _ = build_realtime_endpoint(cfg, "openai_realtime")
            assert url == (
                "wss://openai.example/openai/deployments/x/realtime"
                "?version=2&model=vision"
            )

    asyncio.run(run())
    assert seen == ["stream_options", "response_format", "reasoning_effort"]
