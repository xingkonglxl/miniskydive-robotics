"""Restart the user's installed idle instance, keeping settings unless --gpt is requested."""

import argparse
import json
import os
import signal
import subprocess as sp
import time
import urllib.request as ur
from pathlib import Path

app = Path.home() / "Applications/MiniSkydive.app"
gui = str(app / "Contents/MacOS/MiniSkydive")
root = Path(__file__).resolve().parents[1] / "miniskydive"
backend = str(root / ".venv/bin/python")


def ps(pid):
    return sp.run(
        ["/bin/ps", "-p", str(pid), "-o", "comm="], capture_output=True, text=True
    ).stdout.strip()


def quit_idle(pid, expected):
    if ps(pid) != expected:
        return
    os.kill(pid, signal.SIGTERM)
    for _ in range(85):
        if ps(pid) != expected:
            return
        time.sleep(0.1)
    raise RuntimeError("未能正常退出，请检查进程状态")


def get(path):
    with ur.urlopen("http://127.0.0.1:8790/" + path, timeout=2) as f:
        return json.load(f)


def listener():
    return int(
        sp.check_output(
            ["/usr/sbin/lsof", "-nP", "-iTCP:8790", "-sTCP:LISTEN", "-t"], text=True
        ).strip()
    )


def reload_idle(use_gpt):
    pids = sp.check_output(
        ["/usr/bin/pgrep", "-x", "MiniSkydive"], text=True
    ).splitlines()
    (g,) = [int(pid) for pid in pids if ps(pid) == gui]
    b = listener()
    args = sp.check_output(["/bin/ps", "-p", str(b), "-o", "args="], text=True)
    if (
        ps(b) != backend
        or "skydive_agent.cli serve" not in args
        or str(root / "config.toml") not in args
    ):
        raise RuntimeError("无法确认服务为本仓库安装版")
    sessions = get("v1/sessions")["sessions"]
    if len(sessions) != 2 or any(
        s["state"] != "idle" or s.get("live") for s in sessions
    ):
        raise RuntimeError("会话仍在活动，取消重启")
    prior = get("health")["model"]
    selected = prior
    if use_gpt:
        info = get("v1/effort")
        if not info["active_model"]:
            raise RuntimeError("当前未使用本地模型桥接")
        selected = next(m["id"] for m in info["models"] if m["name"] == "GPT")
    (prev,) = [s for s in sessions if s["kind"] == "app"]
    print("reloading idle app", g, b, prior, prev["mode"], flush=True)
    quit_idle(g, gui)
    quit_idle(b, backend)
    if selected != prior:
        sp.run(
            [
                "/usr/bin/defaults",
                "write",
                "ai.miniskydive.app",
                "ms.saved.bridgeProfile",
                "-string",
                "GPT",
            ],
            check=True,
        )
    sp.run(["/usr/bin/open", str(app)], check=True)
    for _ in range(100):
        time.sleep(0.25)
        try:
            apps = [s for s in get("v1/sessions")["sessions"] if s["kind"] == "app"]
            if not apps or not apps[0].get("has_frame"):
                continue
            s = apps[0]
            info = get("v1/effort")
            print(
                "new backend",
                listener(),
                {k: s[k] for k in ("state", "mode", "live", "frame_seq", "display_id")},
                info,
                flush=True,
            )
            assert get("health")["model"] == selected and prev["mode"] == s["mode"]
            break
        except OSError:
            pass
    else:
        raise RuntimeError("未收到新会话画面")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--gpt", action="store_true", help="Select bridge GPT before relaunching"
    )
    reload_idle(parser.parse_args().gpt)
