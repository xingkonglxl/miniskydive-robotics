# Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
"""Tests for built-in LocalSenseVoiceASR and live DynamicASR hot-switching (local <-> remote HTTP)."""
from __future__ import annotations

import asyncio
import hashlib
import io
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from skydive_agent.audio import sensevoice
from skydive_agent.audio.asr import (
    ASREvent,
    DynamicASR,
    HttpFastASR,
    LocalSenseVoiceASR,
    ensure_sensevoice_model,
    make_asr,
    resolve_sensevoice_dir,
)
from skydive_agent.config import ASRConfig


class _StubLocalASR(LocalSenseVoiceASR):
    def __init__(self, cfg: ASRConfig):
        super().__init__(cfg, auto_download=False)
        self.calls = 0

    async def transcribe(self, pcm: bytes, rate: int) -> ASREvent:
        self.calls += 1
        return ASREvent(text="本地语音识别成功", is_final=True, elapsed_ms=18.5)


def test_dynamic_asr_hot_switches_between_local_and_remote_http() -> None:
    cfg = ASRConfig(
        mode="local",
        endpoint="https://asr.example.com/v1/audio/transcriptions",
        model="FunAudioLLM/SenseVoiceSmall",
        api_key_value="sk-remote-asr-key",
    )
    seen_auth: list[str | None] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen_auth.append(req.headers.get("authorization"))
        return httpx.Response(200, json={"text": "language Chinese<asr_text>remote api ok</asr_text>"})

    async def _run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as hc:
            stub_local = _StubLocalASR(cfg)
            remote_http = HttpFastASR(cfg, http_client=hc)
            dyn = DynamicASR(cfg, local_asr=stub_local, http_asr=remote_http)

            # 1. Local built-in mode active by default
            assert dyn.name == "local:sensevoice-int8"
            ev1 = await dyn.transcribe(b"\x00\x00" * 320, 16000)
            assert ev1.text == "本地语音识别成功" and stub_local.calls == 1 and not seen_auth

            # 2. Hot-switch live to remote HTTP API -> uses independent ASR key
            cfg.mode = "http"
            assert dyn.name == "http:FunAudioLLM/SenseVoiceSmall"
            ev2 = await dyn.transcribe(b"\x00\x00" * 320, 16000)
            assert ev2.text == "remote api ok" and seen_auth == ["Bearer sk-remote-asr-key"]

            # 3. Hot-switch back to local built-in mode
            cfg.mode = "local"
            ev3 = await dyn.transcribe(b"\x00\x00" * 320, 16000)
            assert ev3.text == "本地语音识别成功" and stub_local.calls == 2

    asyncio.run(_run())


def test_make_asr_returns_dynamic_dispatcher_for_local_and_http() -> None:
    d_local = make_asr(ASRConfig(mode="local"))
    assert isinstance(d_local, DynamicASR) and d_local.name == "local:sensevoice-int8"
    d_http = make_asr(ASRConfig(mode="http", model="whisper-1"))
    assert isinstance(d_http, DynamicASR) and d_http.name == "http:whisper-1"


def test_model_download_retries_bad_mirror_and_rejects_changed_cache(tmp_path, monkeypatch):
    assets = {"tokens.txt": b"tokens", "model.int8.onnx": b"model"}
    digests = {name: hashlib.sha256(data).hexdigest() for name, data in assets.items()}
    monkeypatch.setattr(sensevoice, "_SHA256", digests)
    requests = []

    def fetch(request, timeout):
        url = request.full_url
        requests.append(url)
        name = url.rsplit("/", 1)[-1]
        return io.BytesIO(b"bad" if "hf-mirror.com" in url else assets[name])

    monkeypatch.setattr(sensevoice.urllib.request, "urlopen", fetch)
    ensure_sensevoice_model(tmp_path)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == assets
    assert len(requests) == 4
    assert all("/resolve/main/" not in url for url in requests)

    (tmp_path / "model.int8.onnx").write_bytes(b"changed")
    for auto_download in (False, True):
        with pytest.raises(RuntimeError, match="SHA-256 mismatch"):
            ensure_sensevoice_model(tmp_path, auto_download=auto_download)
    assert len(requests) == 4


def test_model_download_never_publishes_invalid_bytes(tmp_path, monkeypatch):
    monkeypatch.setattr(sensevoice.urllib.request, "urlopen", lambda *a, **kw: io.BytesIO(b"bad"))
    with pytest.raises(RuntimeError, match="SHA-256 mismatch"):
        ensure_sensevoice_model(tmp_path)
    assert not list(tmp_path.iterdir())


def test_real_local_sensevoice_if_model_cached() -> None:
    model_dir = resolve_sensevoice_dir()
    if not ((model_dir / "model.int8.onnx").is_file() and (model_dir / "tokens.txt").is_file()):
        pytest.skip("SenseVoice int8 model not pre-cached on this machine")
    cfg = ASRConfig(mode="local", local_model_dir=str(model_dir))
    asr = LocalSenseVoiceASR(cfg, auto_download=False)
    # 0.5s silence returns empty string without error and verifies ONNX session loads cleanly
    ev = asyncio.run(asr.transcribe(b"\x00\x00" * 8000, 16000))
    assert isinstance(ev.text, str) and ev.elapsed_ms < 5000.0


def test_local_asr_cleans_recognizer_metadata(monkeypatch) -> None:
    class Stream:
        result = SimpleNamespace(text="<|zh|><|NEUTRAL|><|Speech|>打开设置")

        def accept_waveform(self, *_args):
            pass

    recognizer = SimpleNamespace(create_stream=Stream, decode_stream=lambda _stream: None)
    asr = LocalSenseVoiceASR(ASRConfig(mode="local"), auto_download=False)
    monkeypatch.setattr(asr, "_ensure_loaded_sync", lambda: recognizer)
    assert asr._transcribe_sync(b"\x00\x01" * 160, 16000) == "打开设置"


def test_app_bundle_config_redirects_runs_dir_outside_readonly_bundle(tmp_path: Path) -> None:
    from skydive_agent.config import load_config

    bundle_backend = tmp_path / "MiniSkydive.app" / "Contents" / "Resources" / "backend"
    bundle_backend.mkdir(parents=True)
    cfg_file = bundle_backend / "config.toml"
    cfg_file.write_text('[context]\nruns_dir = "runs"\n', encoding="utf-8")

    cfg = load_config(cfg_file)
    assert ".app/Contents/" not in Path(cfg.context.runs_dir).as_posix()
    assert cfg.context.runs_dir.endswith("/runs")
