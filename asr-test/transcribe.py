"""Only synthetic local Chinese WAV input. No real input events, microphones or API calls."""

import asyncio
import json
import re
import subprocess
import sys
import tempfile
import tomllib
import wave
from pathlib import Path

TEST = Path(__file__).resolve().parent
PROJECT = TEST.parent / "miniskydive"


def synthetic_pcm(name, phrase):
    # Only use generated speech. Synthesize missing local fixtures on macOS.
    path = TEST / (name + "-tts.wav")
    with tempfile.TemporaryDirectory() as scratch:
        if not path.is_file():
            aiff = Path(scratch) / "input.aiff"
            path = Path(scratch) / "input.wav"
            subprocess.run(
                ["/usr/bin/say", "-v", "Tingting", "-o", str(aiff), phrase], check=True
            )
            subprocess.run(
                [
                    "/usr/bin/afconvert",
                    "-f",
                    "WAVE",
                    "-d",
                    "LEI16@16000",
                    "-c",
                    "1",
                    str(aiff),
                    str(path),
                ],
                check=True,
            )
        with wave.open(str(path), "rb") as wav:
            if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (
                16000,
                1,
                2,
            ):
                raise ValueError("需要 16 kHz 单声道 16 位 PCM 合成语音")
            pcm = wav.readframes(wav.getnframes())
            if not pcm:
                raise ValueError(
                    "合成语音为空，请检查 Tingting 语音包或提供合成测试 WAV"
                )
            return pcm


async def test_local():
    sys.path.insert(0, str(PROJECT / "src"))
    from skydive_agent.audio.asr import DynamicASR, LocalSenseVoiceASR
    from skydive_agent.config import ASRConfig

    data = tomllib.loads((PROJECT / "config.toml").read_text())["asr"]
    cfg = ASRConfig(
        mode=data["mode"],
        language=data["language"],
        local_model_dir=data.get("local_model_dir", ""),
    )
    if cfg.mode != "local":
        raise RuntimeError("需要本机语音识别")
    engine = DynamicASR(cfg, local_asr=LocalSenseVoiceASR(cfg, auto_download=False))
    results = []
    try:
        await engine.prewarm()
        for name, expected in [
            ("lark", "打开飞书"),
            ("scroll", "向下滚动一点"),
            ("blue", "点击蓝色按钮"),
        ]:
            result = await engine.transcribe(synthetic_pcm(name, expected), 16000)
            ok = re.sub(r"[\s，。！？、,.!?]", "", result.text) == expected
            results.append(
                dict(
                    expected=expected,
                    text=result.text,
                    ok=ok,
                    elapsed_ms=round(result.elapsed_ms, 1),
                )
            )
    finally:
        await engine.aclose()
    report = json.dumps(
        dict(backend=engine.name, language=cfg.language, results=results),
        ensure_ascii=False,
        indent=2,
    )
    print(report)
    (TEST / "results.json").write_text(report + "\n")
    assert all(item["ok"] for item in results)


if __name__ == "__main__":
    asyncio.run(test_local())
