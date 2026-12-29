"""Check the installed WebSocket workflow with synthetic speech and frames.

The session reports the configured model, not the actual model or service tier.
"""

import asyncio
import base64
import json
import socket
import sys
import tempfile
import time
from io import BytesIO
from pathlib import Path

import httpx
import websockets
from PIL import Image, ImageDraw, ImageFont

from verify_models import APP, require

sys.path.insert(0, str(APP.parent / "asr-test"))
from skydive_agent.api.skydive_session import MEDIA_HEADER, resample_pcm16
from skydive_agent.llm.responses_bridge import BASE, GPT, MODELS, require_bridge
from transcribe import synthetic_pcm

PERF = APP.parent / "performance"
BLUE_PHRASE = "点击蓝色按钮"


def card(after, side):
    img = Image.new("RGB", (800, 480), "white")
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.load_default(size=27)
    except TypeError:  # Pillow < 10.1 has no size argument.
        font = ImageFont.load_default()
    d.text(
        (50, 30),
        "Button test   /   " + ("SUCCESS: BLUE BUTTON CLICKED" if after else "READY"),
        fill="#10202f",
        font=font,
    )
    if after:
        d.rounded_rectangle((100, 150, 700, 320), 24, fill="#12864a")
        d.text((240, 210), "SUCCESS - completed", fill="white", font=font)
    else:
        for i, x in enumerate((80, 480)):
            d.rounded_rectangle(
                (x, 170, x + 240, 310), 16, fill=("blue" if i == side else "red")
            )
            d.text(
                (x + 73, 223), "BLUE" if i == side else "RED", fill="white", font=font
            )
    b = BytesIO()
    img.save(b, format="JPEG", quality=90)
    return b.getvalue()


def card_message(side, text, after=False):
    data = "data:image/jpeg;base64," + base64.b64encode(card(after, side)).decode()
    return {
        "role": "user",
        "content": [
            {"type": "text", "text": text},
            {"type": "image_url", "image_url": {"url": data}},
        ],
    }


def hit(side, x, y):
    return 80 + 400 * side <= x <= 320 + 400 * side and 170 <= y <= 310


def provider_matches(provider, model):
    dialect, _, configured = provider.partition(":")
    return bool(dialect) and configured == model


async def speech(ws, audio):
    audio = bytes(14400) + audio + bytes(57600)
    for n, offset in enumerate(range(0, len(audio), 1440)):
        await ws.send(
            MEDIA_HEADER.pack(2, 0.1 + n * 0.03, n + 1) + audio[offset : offset + 1440]
        )
        await asyncio.sleep(0.03)


def record_transcript(report, data, start):
    elapsed = round(1000 * (time.monotonic() - start))
    if data["final"]:
        report["correct_zh"] = BLUE_PHRASE in data["text"]
        report["final_ms"] = elapsed
    else:
        report["partial"] += 1
        report.setdefault("first_partial_ms", elapsed)


async def acknowledge(commands, report, side, start, send, frame):
    for cmd in commands:
        if cmd["mode"] != "dry-run":
            raise RuntimeError("非演练指令")
        verb, *args = cmd["line"].split()
        report["actions"].append(verb)
        if verb == "click":
            x, y = map(int, args[:2])
            report["xy"] = [x, y]
            report["hit"] = hit(side, x, y)
            report["click_ms"] = round(1000 * (time.monotonic() - start))
            await frame(report["hit"], 2)
        await send(
            "computer.command.results",
            results=[
                {"cmd_id": cmd["cmd_id"], "ok": True, "at": time.monotonic() - start}
            ],
        )
        if len(report["actions"]) >= 6:
            await send("computer.input.nack", scope="user")
            raise RuntimeError("unexpected repeat")


async def trial(model, side, port, audio):
    r = {"model": model, "partial": 0, "actions": []}
    async with websockets.connect(
        f"ws://127.0.0.1:{port}/v1/session", proxy=None
    ) as ws:

        async def send(kind, **data):
            await ws.send(json.dumps(dict(type=kind, data=data)))

        await send(
            "session.create",
            mode="dry-run",
            modes=["dry-run"],
            live=False,
            displays=[{"id": 11}],
        )
        created = json.loads(await ws.recv())
        session = created.get("data") or {}
        provider = str(session.get("provider") or "")
        require(
            created.get("type") == "session.created"
            and provider_matches(provider, model)
            and session.get("mode") == "dry-run",
            f"演练会话未按请求模型 {model} 建立或未进入演练模式",
        )

        async def frame(after, seq):
            await ws.send(MEDIA_HEADER.pack(1, seq * 0.05, seq) + card(after, side))
            await send("media.frame.meta", display=11, seq=seq, change_ratio=0)

        await frame(False, 1)
        await send("live.start")
        speaker = asyncio.create_task(speech(ws, audio))
        t = time.monotonic()
        try:
            async with asyncio.timeout(55):
                while True:
                    ev = json.loads(await ws.recv())
                    kind, data = ev["type"], ev["data"]
                    if kind == "live.transcript":
                        record_transcript(r, data, t)
                    elif kind == "computer.commands":
                        await acknowledge(data["cmds"], r, side, t, send, frame)
                    elif kind == "task.updated" and data["state"] in (
                        "done",
                        "stopped",
                    ):
                        r["state"] = data["state"]
                        break
                    elif kind == "error":
                        r["error"] = data["code"]
                        break
        except TimeoutError:
            r["error"] = "timeout"
        finally:
            speaker.cancel()
            await asyncio.gather(speaker, return_exceptions=True)
    print(r, flush=True)
    return r


def validate_switch_response(response, model):
    require(response.status_code == 200, f"切换模型 HTTP {response.status_code}")
    payload = response.json()
    require(
        isinstance(payload, dict),
        f"切换模型回执无效，期望 {model}",
    )
    require(
        payload.get("model") == model,
        f"切换模型回执不一致，期望 {model}",
    )


def ensure_results(results):
    require(bool(results), "未产生语音验证结果")
    failed = [
        str(r.get("model") or i + 1)
        for i, r in enumerate(results)
        if not (
            r.get("hit")
            and r.get("correct_zh")
            and isinstance(r.get("actions"), list)
            and r["actions"].count("click") == 1
            and r.get("state") == "done"
        )
    ]
    require(not failed, f"合成语音、点击或完成状态验证失败：{', '.join(failed)}")


async def verify(port, audio):
    results = []
    async with httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=8
    ) as http:
        cfg = (await http.get("/v1/config")).json()
        if (
            cfg["url"] != BASE
            or cfg["asr"]["mode"] != "local"
            or not (await http.get("/health")).json()["dry_run"]
        ):
            raise RuntimeError("验证只允许本地 ASR、模型桥和演练模式")

        async def switch(model):
            c = await http.post(
                "/v1/config",
                json={
                    "url": BASE,
                    "model": model,
                    "dialect": "deepseek",
                    "asr": {"mode": "local"},
                },
            )
            validate_switch_response(c, model)

        try:
            for side, model in enumerate(MODELS):
                await switch(model)
                results.append(await trial(model, side, port, audio))
                (PERF / "voice-results.json").write_text(json.dumps(results, indent=2))
        finally:
            await switch(cfg["model"])
    ensure_results(results)


async def main():
    print("仅验证合成语音与截图的演练流程；模型名为请求值，未核验实际模型或服务档。")
    # Model changes apply to every connected client. Use the registered runtime
    # on a private, ephemeral loopback port so the user's GUI is never affected.
    import uvicorn
    from skydive_agent.api.server import create_app
    from skydive_agent.config import load_config

    registration = Path.home() / "Library/Application Support/Skydive-Agent/brain.json"
    root = Path(json.loads(registration.read_text())["root"])
    if root.resolve() != APP:
        raise RuntimeError("当前安装版未注册使用本仓库的后端")
    audio = resample_pcm16(synthetic_pcm("blue", BLUE_PHRASE), 16000, 24000)
    with tempfile.TemporaryDirectory() as output, socket.socket() as sock:
        cfg = load_config(root / "config.toml")
        if (
            not cfg.agent.dry_run
            or cfg.agent.auto_capture_screen
            or cfg.agent.allow_slow_bash
        ):
            raise RuntimeError("测试要求演练模式，禁用自动截屏和命令行")
        cfg.llm.base_url = require_bridge()
        cfg.llm.model = GPT
        cfg.context.runs_dir = output
        cfg.llm.bridge_preferences_file = str(Path(output) / "effort.json")
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(create_app(cfg), log_level="error"))
        job = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(15):
                while not server.started and not job.done():
                    await asyncio.sleep(0.05)
            require(server.started, "本地演练服务未在 15 秒内启动")
            await verify(sock.getsockname()[1], audio)
        finally:
            server.should_exit = True
            await job


if __name__ == "__main__":
    asyncio.run(main())
