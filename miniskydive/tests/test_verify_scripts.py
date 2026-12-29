import asyncio
import importlib
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def verify_models(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(ROOT))
    monkeypatch.setenv("SKYDIVE_BRIDGE_CONFIG", str(tmp_path / "missing.json"))
    for key in (
        "SKYDIVE_API_TOKEN",
        "SKYDIVE_LLM_API_KEY",
        "SKYDIVE_DS_LLM_API_KEY",
        "OPENAI_API_KEY",
    ):
        monkeypatch.delenv(key, raising=False)
    sys.modules.pop("verify_models", None)
    return importlib.import_module("verify_models")


def install_stub(verify, monkeypatch, *, action, review, receipts):
    created = []

    class StubLLM:
        def __init__(self, cfg):
            self.cfg = cfg
            self.bridge_speed = SimpleNamespace(receipts=dict(receipts))
            self.last_ttft_ms = 1.0
            self.review_messages = []
            created.append(self)

        async def stream_fast_action(self, messages):
            yield action

        async def reflect_low_thinking(self, messages):
            self.review_messages = messages
            return SimpleNamespace(content=json.dumps(review), elapsed_ms=2.0)

        async def aclose(self):
            pass

    monkeypatch.setattr(verify, "bridge_config", lambda: SimpleNamespace(model=""))
    monkeypatch.setattr(verify, "UnifiedDualModeLLM", StubLLM)
    return created


@pytest.mark.parametrize(
    ("action", "review", "xy", "hit", "reflect_ok", "receipts", "status"),
    [
        (
            "click 130 80\n",
            {"task_completed": True, "should_continue": False, "next_action_plan": ""},
            [130, 80],
            True,
            True,
            {"action": True, "review": True},
            "verified",
        ),
        (
            "click 500 260\n",
            {"task_completed": True, "should_continue": False, "next_action_plan": ""},
            [500, 260],
            False,
            False,
            {"action": True, "review": True},
            "verified",
        ),
        (
            "click 130 80\n",
            {"task_completed": True, "should_continue": False, "next_action_plan": ""},
            [130, 80],
            True,
            True,
            {"action": True},
            "unverified",
        ),
        (
            "click 130 80\n",
            {"task_completed": True, "should_continue": False, "next_action_plan": ""},
            [130, 80],
            True,
            True,
            {"action": False},
            "mismatch",
        ),
    ],
)
def test_checks_click_review_and_receipts(
    verify_models,
    monkeypatch,
    capsys,
    action,
    review,
    xy,
    hit,
    reflect_ok,
    receipts,
    status,
):
    model = verify_models.MODELS[0]
    receipt = {"response_model": model}
    selected = {
        phase: receipt if ok else {"response_model": "different-model"}
        for phase, ok in receipts.items()
    }
    created = install_stub(
        verify_models,
        monkeypatch,
        action=action,
        review=review,
        receipts=selected,
    )

    out = asyncio.run(verify_models.test(model, 0))

    assert capsys.readouterr().out
    assert out["xy"] == xy
    assert out["hit"] is hit
    assert out["reflect_ok"] is reflect_ok
    assert out["response"] == action
    assert out["receipts"] == selected
    assert out["model_verified"] is (status == "verified")
    assert out["receipt_status"] == status
    assert created[0].cfg.model == model
    messages = created[0].review_messages
    review_text = json.dumps(messages, ensure_ascii=False)
    assert action.strip() in messages[-2]["content"]
    assert "命中" not in review_text
    assert "已完成" not in review_text
    assert messages[1]["content"][1]["image_url"]["url"].startswith(
        "data:image/jpeg;base64,"
    )
    assert messages[-1]["content"][1]["image_url"]["url"].startswith(
        "data:image/jpeg;base64,"
    )


@pytest.mark.parametrize(
    "action",
    ["click 130 80\nclick 500 260", "click 130 80 right", "click 130\n80"],
)
def test_requires_exactly_one_plain_click(verify_models, monkeypatch, action):
    model = verify_models.MODELS[0]
    install_stub(
        verify_models,
        monkeypatch,
        action=action,
        review={"task_completed": True, "should_continue": False, "next_action_plan": ""},
        receipts={phase: {"response_model": model} for phase in ("action", "review")},
    )

    out = asyncio.run(verify_models.test(model, 0))

    assert not out["hit"]
    with pytest.raises(RuntimeError):
        verify_models.ensure_success([out])


def test_receipt_model_allows_deepseek_alias_and_rejects_other_models(
    verify_models, monkeypatch
):
    monkeypatch.setattr(verify_models, "DEEPSEEK", "deepseek-request")
    monkeypatch.setattr(verify_models, "DEEPSEEK_RECEIPT", "deepseek-receipt")

    assert verify_models.receipt_model(
        {"response_model": "deepseek-receipt"}, "deepseek-request"
    )
    assert (
        verify_models.receipt_model({"response_model": "other"}, "deepseek-request")
        is False
    )
    assert verify_models.receipt_model({}, "deepseek-request") is None
    assert verify_models.receipt_model(None, "deepseek-request") is None


def test_models_main_fails_without_external_service(
    verify_models, monkeypatch, tmp_path
):
    async def failed(model, index):
        return {
            "model": model,
            "hit": False,
            "reflect_ok": False,
            "model_verified": False,
        }

    monkeypatch.setattr(verify_models, "APP", tmp_path / "miniskydive")
    monkeypatch.setattr(verify_models, "MODELS", ("failed-model",))
    monkeypatch.setattr(verify_models, "test", failed)

    with pytest.raises(RuntimeError, match="failed-model"):
        asyncio.run(verify_models.main())
    saved = json.loads((tmp_path / "model-test.json").read_text())
    assert saved == [
        {
            "model": "failed-model",
            "hit": False,
            "reflect_ok": False,
            "model_verified": False,
        }
    ]


@pytest.fixture
def verify_installed(verify_models):
    sys.modules.pop("verify_installed", None)
    return importlib.import_module("verify_installed")


def test_verify_response_validation_without_external_services(
    verify_models, verify_installed
):
    verify_models.ensure_success(
        [
            {
                "model": "models-ok",
                "hit": True,
                "reflect_ok": True,
                "model_verified": True,
            }
        ]
    )
    verify_installed.ensure_results(
        [
            {
                "model": "installed-ok",
                "hit": True,
                "correct_zh": True,
                "actions": ["click"],
                "state": "done",
            }
        ]
    )
    with pytest.raises(RuntimeError, match="models-bad"):
        verify_models.ensure_success(
            [
                {
                    "model": "models-bad",
                    "hit": False,
                    "reflect_ok": False,
                    "model_verified": False,
                }
            ]
        )
    with pytest.raises(RuntimeError, match="installed-bad"):
        verify_installed.ensure_results([{"model": "installed-bad", "actions": []}])

    response = SimpleNamespace(status_code=200, json=lambda: {"model": "other"})
    with pytest.raises(RuntimeError, match="回执不一致"):
        verify_installed.validate_switch_response(response, "expected")
    verify_installed.validate_switch_response(
        SimpleNamespace(
            status_code=200, json=lambda: {"model": "expected"}
        ),
        "expected",
    )
    with pytest.raises(RuntimeError, match="HTTP 503"):
        verify_installed.validate_switch_response(
            SimpleNamespace(status_code=503, json=lambda: {}), "expected"
        )
    assert verify_installed.provider_matches("deepseek:gpt", "gpt")
    assert verify_installed.provider_matches("deepseek:other:gpt", "other:gpt")
    assert not verify_installed.provider_matches("deepseek:other:gpt", "gpt")
    assert not verify_installed.provider_matches("deepseek:gpt-other", "gpt")
    assert not verify_installed.provider_matches(":gpt", "gpt")
    assert not verify_installed.provider_matches("gpt", "gpt")


def test_verify_failure_checks_survive_python_optimize():
    snippets = [
        (
            "verify_models",
            "verify_models.ensure_success([{'model':'opt-models','hit':False}])",
            "opt-models",
        ),
        (
            "verify_installed",
            "verify_installed.ensure_results([{'model':'opt-installed','actions':[]}])",
            "opt-installed",
        ),
    ]
    for module, call, expected in snippets:
        result = subprocess.run(
            [sys.executable, "-O", "-c", f"import {module}; {call}"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert result.returncode != 0
        assert expected in result.stderr


def test_card_supports_pillow_without_size_argument(verify_installed, monkeypatch):
    assert verify_installed.card(True, 0).startswith(b"\xff\xd8")
    original = verify_installed.ImageFont.load_default
    calls = []

    def old_signature(*, size=None):
        calls.append(size)
        if size is not None:
            raise TypeError(
                "load_default() got an unexpected keyword argument 'size'"
            )
        return original()

    monkeypatch.setattr(verify_installed.ImageFont, "load_default", old_signature)
    assert verify_installed.card(False, 1).startswith(b"\xff\xd8")
    assert calls == [27, None]


def test_tcp_report_requires_finite_gripper_measurement(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "performance"))
    sys.modules.pop("tcp_report", None)
    tcp_report = importlib.import_module("tcp_report")

    with pytest.raises(ValueError, match="Missing gripperMm in xyz-1 final state"):
        tcp_report.measured_gripper({}, "xyz-1", "final")
    for invalid in (True, "NaN", "Infinity", "-Infinity"):
        with pytest.raises(ValueError, match="Invalid gripperMm"):
            tcp_report.measured_gripper({"gripperMm": invalid}, "xyz-1", "initial")
    assert tcp_report.measured_gripper({"gripperMm": "79.5"}, "xyz-1", "final") == 79.5
