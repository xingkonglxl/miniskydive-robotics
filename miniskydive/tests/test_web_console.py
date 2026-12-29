# Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
import json
import shutil
import subprocess

import pytest

from skydive_agent.api.console_ui import CONSOLE_HTML


def _run_console(body: str) -> list:
    if shutil.which("node") is None:
        pytest.skip("needs Node.js to run the page script")
    handler = CONSOLE_HTML.split("ws.onmessage = ", 1)[1].split("ws.onclose", 1)[0].strip().rstrip(";")
    script = f"""
const statusText = {{}}, statusDot = {{}}, stopBtn = {{style: {{}}}};
const logs = [];
const addLog = (role, text) => logs.push([role, text]);
const showCaption = () => {{}};
const handle = {handler};
{body}
console.log(JSON.stringify(logs));
"""
    out = subprocess.run(["node", "-"], input=script, capture_output=True, text=True, encoding="utf-8", timeout=20)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_console_stop_stays_available_during_working_phases() -> None:
    rows = _run_console(
        """
function update(label, detail) {
  const msg = {type: "computer.label.updated", data: {label, detail}};
  handle({data: JSON.stringify(msg)});
  return [statusText.textContent, statusDot.className, stopBtn.style.display];
}
logs.push(...["Action", "Planning", "Search", "Tool"].map(detail => update("Working", detail)));
logs.push(update("Paused"), update("Listening"));
""",
    )
    assert rows == [
        ["ACTION", "dot working", ""],
        ["PLANNING", "dot working", ""],
        ["SEARCH", "dot working", ""],
        ["TOOL", "dot working", ""],
        ["PAUSED", "dot paused", "none"],
        ["LISTENING", "dot", "none"],
    ]


def test_console_logs_only_the_final_user_transcript() -> None:
    events = [
        {"type": "live.transcript", "data": {"role": "user", "text": "open the", "final": False}},
        {"type": "live.transcript", "data": {"role": "assistant", "text": "Opening", "final": True}},
        {"type": "live.transcript", "data": {"role": "user", "text": "open the browser", "final": True}},
        {"type": "say", "data": {"text": "Opening"}},
    ]
    rows = _run_console(f"for (const event of {json.dumps(events)}) handle({{data: JSON.stringify(event)}});")
    assert rows == [["user", "open the browser"], ["say", "Opening"]]
