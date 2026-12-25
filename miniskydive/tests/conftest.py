"""Keep the test suite independent of the user's bridge and model aliases."""

import json
import os
import tempfile
from pathlib import Path

import pytest

def write_bridge_config(directory: Path) -> tuple[Path, dict[str, object]]:
    routes: dict[str, object] = {
        "port": 41001,
        "upstream_port": 41002,
        "gpt": "vision-a",
        "deepseek": "vision-b",
        # Deliberately absent: startup validation must never read the user's real token.
        "token_file": str(directory / "token"),
    }
    config = directory / "bridge.json"
    config.write_text(json.dumps(routes), encoding="utf-8")
    return config, routes


@pytest.fixture
def bridge_config_factory():
    return write_bridge_config


@pytest.fixture(autouse=True)
def isolate_local_api_allowlists(monkeypatch):
    # TestClient uses the synthetic Host "testserver". Isolate the suite from any
    # SKYDIVE_ALLOWED_* values inherited from the developer's shell.
    monkeypatch.setenv("SKYDIVE_ALLOWED_HOSTS", "testserver")
    monkeypatch.delenv("SKYDIVE_ALLOWED_ORIGINS", raising=False)


_TEST_BRIDGE_DIR = tempfile.TemporaryDirectory(prefix="miniskydive-bridge-test-")
_TEST_BRIDGE_CONFIG = write_bridge_config(Path(_TEST_BRIDGE_DIR.name))[0]
os.environ["SKYDIVE_BRIDGE_CONFIG"] = str(_TEST_BRIDGE_CONFIG)
