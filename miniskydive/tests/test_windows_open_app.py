"""Regression tests for Windows app launching and batch script output."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from skydive_agent.actions import windows_executor as win_mod
from skydive_agent.actions.parser import ActionCommand, parse_action_line
from skydive_agent.actions.windows_executor import WindowsExecutor
from skydive_agent.types import ScreenFrame


REPO_ROOT = Path(__file__).resolve().parents[1]


def test_windows_open_app_uses_startfile_and_rejects_shell_metacharacters(monkeypatch):
    started: list[str] = []
    spawn = AsyncMock(side_effect=AssertionError("open_app must not invoke cmd.exe"))

    monkeypatch.setattr(win_mod, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(
        os, "startfile", lambda path: started.append(str(path)), raising=False
    )
    monkeypatch.setattr(win_mod.shutil, "which", lambda _cmd: None)
    monkeypatch.setattr(win_mod, "_find_windows_shortcut", lambda _name: None)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)

    executor = WindowsExecutor(app_open_wait_ms=0, coord_space="pixel")
    frame = ScreenFrame(jpeg_bytes=b"", width=320, height=180, seq=1)

    async def _run() -> None:
        for line in ('open_app "WeChat"', 'open_app "ms-settings:privacy-microphone"'):
            cmd = parse_action_line(line)
            assert cmd is not None
            result = await executor.execute(cmd, frame)
            assert result.ok, result.error

        for bad_name in (
            "notepad & calc",
            "chrome | whoami",
            "app;del /q *",
            "foo>bar",
            "line1\nline2",
        ):
            cmd = ActionCommand(
                verb="open_app", args={"text": bad_name}, raw=f"open_app {bad_name}"
            )
            result = await executor.execute(cmd, frame)
            assert not result.ok
            assert "Unsafe Windows application" in (result.error or "")

        monkeypatch.delattr(os, "startfile")
        result = await executor.execute(parse_action_line('open_app "WeChat"'), frame)
        assert not result.ok
        assert "os.startfile unavailable" in (result.error or "")

    asyncio.run(_run())
    assert started == ["WeChat", "ms-settings:privacy-microphone"]
    spawn.assert_not_called()


def test_windows_batch_scripts_do_not_redirect_echo_output():
    bat_files = sorted((REPO_ROOT / "windows").glob("*.bat"))
    assert len(bat_files) >= 3
    for bat in bat_files:
        for lineno, raw_line in enumerate(
            bat.read_text(encoding="utf-8").splitlines(), 1
        ):
            stripped = raw_line.strip()
            if stripped.lower().startswith("echo "):
                cleaned = stripped.replace("^>", "")
                assert ">" not in cleaned, (
                    f"{bat.name}:{lineno} has unescaped '>' in echo: {raw_line!r}"
                )
