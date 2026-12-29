# Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
"""Tests for automatic LLM failover when the primary endpoint becomes unreachable."""
from __future__ import annotations

import asyncio
import json
from dataclasses import asdict

import httpx
import pytest

from skydive_agent.config import LLMConfig, load_config
from skydive_agent.llm.client import UnifiedDualModeLLM


def test_load_config_reads_sibling_env_local_fallback(tmp_path, monkeypatch):
    for k in (
        "SKYDIVE_API_BASE_URL",
        "SKYDIVE_MODEL",
        "SKYDIVE_API_TOKEN",
        "SKYDIVE_FALLBACK_API_BASE_URL",
        "SKYDIVE_FALLBACK_MODEL",
        "SKYDIVE_FALLBACK_API_TOKEN",
    ):
        monkeypatch.delenv(k, raising=False)

    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text('[llm]\nbase_url = "http://127.0.0.1:8002/v1"\nmodel = "primary-m"\n', encoding="utf-8")
    (tmp_path / ".env.local").write_text(
        'SKYDIVE_FALLBACK_API_BASE_URL="https://api.example.com/v1"\n'
        'SKYDIVE_FALLBACK_MODEL="fallback-flash"\n'
        'SKYDIVE_FALLBACK_API_TOKEN="dummy-token-123"\n',
        encoding="utf-8",
    )

    cfg = load_config(cfg_file)
    assert cfg.llm.base_url == "http://127.0.0.1:8002/v1"
    assert cfg.llm.fallback_base_url == "https://api.example.com/v1"
    assert cfg.llm.fallback_model == "fallback-flash"
    assert cfg.llm.fallback_api_key_value == "dummy-token-123"


def test_desktop_owned_tokens_block_ambient_credentials(tmp_path, monkeypatch):
    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text("[llm]\nmodel = 'vision'\n[asr]\nmode = 'http'\n", encoding="utf-8")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-ambient")
    monkeypatch.setenv("SKYDIVE_LLM_API_KEY", "sk-ambient-llm")
    monkeypatch.setenv("SKYDIVE_ASR_API_KEY", "sk-ambient-asr")
    monkeypatch.setenv("SKYDIVE_DESKTOP_LLM_TOKEN", "")
    monkeypatch.setenv("SKYDIVE_DESKTOP_ASR_TOKEN", "")

    cfg = load_config(cfg_file)
    assert cfg.llm.api_key() is None
    assert cfg.asr.api_key() is None

    monkeypatch.setenv("SKYDIVE_DESKTOP_LLM_TOKEN", "sk-desktop-llm")
    monkeypatch.setenv("SKYDIVE_DESKTOP_ASR_TOKEN", "sk-desktop-asr")
    cfg = load_config(cfg_file)
    assert cfg.llm.api_key() == "sk-desktop-llm"
    assert cfg.asr.api_key() == "sk-desktop-asr"


def test_stream_fast_action_and_reflect_auto_failover_when_primary_offline():
    seen: list[tuple[str, str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/_dedup_health"):
            return httpx.Response(404)
        if url.startswith("http://127.0.0.1:19999/"):
            raise httpx.ConnectError("Connection refused", request=request)
        body = json.loads(request.content.decode())
        seen.append((url, body["model"], request.headers.get("Authorization", "")))
        if body.get("stream"):
            sse = (
                'data: {"choices":[{"delta":{"content":"say \\"ok\\"\\ndone \\"ok\\""}}]}\n\n'
                'data: {"choices":[],"usage":{"completion_tokens":5}}\n\n'
                "data: [DONE]\n\n"
            )
            return httpx.Response(200, text=sse, headers={"Content-Type": "text/event-stream"})
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": '{"task_completed": true, "should_continue": false, "next_action_plan": ""}'
                        }
                    }
                ]
            },
        )

    cfg = LLMConfig(
        base_url="http://127.0.0.1:19999/v1",
        model="primary-h800",
        fallback_base_url="https://fallback.example.com/v1",
        fallback_model="fallback-flash",
        fallback_api_key_value="dummy-secret-key",
    )

    async def _run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            llm = UnifiedDualModeLLM(cfg, http_client=client)
            chunks = []
            async for delta in llm.stream_fast_action([{"role": "user", "content": "hi"}]):
                chunks.append(delta)
            assert "say" in "".join(chunks)
            assert llm.last_usage == {"completion_tokens": 5}
            res = await llm.reflect_low_thinking([{"role": "user", "content": "check"}])
            assert '"task_completed": true' in res.content

    asyncio.run(_run())
    assert len(seen) == 2
    assert all(url == "https://fallback.example.com/v1/chat/completions" for url, _, _ in seen)
    assert all(model == "fallback-flash" for _, model, _ in seen)
    assert all(auth == "Bearer dummy-secret-key" for _, _, auth in seen)


def test_fallback_is_request_scoped_and_never_reuses_primary_key(monkeypatch):
    monkeypatch.setenv("SKYDIVE_API_TOKEN", "primary-test")
    seen = []

    def handler(request):
        model = json.loads(request.content)["model"]
        seen.append((request.url.host, request.url.path, request.url.query.decode(), model,
                     request.headers.get("Authorization")))
        if len(seen) == 1:
            return httpx.Response(503)
        return httpx.Response(200, text="data: [DONE]\n\n")

    async def run():
        cfg = LLMConfig(
            base_url="https://primary.example/v1", model="primary",
            fallback_base_url="https://backup.example?version=2", fallback_model="backup",
        )
        before = asdict(cfg)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            base = UnifiedDualModeLLM(cfg, http_client=http)
            first, second = base.for_session("first"), base.for_session("second")
            for llm in (first, second, first):
                assert [chunk async for chunk in llm.stream_fast_action([])] == []
            assert asdict(cfg) == before

    asyncio.run(run())
    primary = ("primary.example", "/v1/chat/completions", "", "primary", "Bearer primary-test")
    backup = ("backup.example", "/v1/chat/completions", "version=2", "backup", None)
    assert seen == [primary, backup, primary, primary]


def test_stream_transport_error_after_start_never_replays_on_fallback():
    class BrokenStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: {"choices":[{"delta":{"content":"click 1 2"}}]}\n\n'
            raise httpx.ReadError("dropped")

    seen = []

    def handler(request):
        seen.append(request.url.host)
        return httpx.Response(200, stream=BrokenStream())

    async def run():
        cfg = LLMConfig(
            base_url="https://primary.example/v1",
            fallback_base_url="https://backup.example/v1",
        )
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            llm = UnifiedDualModeLLM(cfg, http_client=http)
            chunks = []
            with pytest.raises(RuntimeError, match="LLM transport error: ReadError"):
                async for chunk in llm.stream_fast_action([]):
                    chunks.append(chunk)
            return chunks

    assert asyncio.run(run()) == ["click 1 2"]
    assert seen == ["primary.example"]
