"""A fresh install without the optional Silero package must still start."""

from __future__ import annotations

import pytest

from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.audio import vad as vad_mod
from skydive_agent.audio.asr import MockASR
from skydive_agent.config import AppConfig, ContextConfig, VADConfig


def test_silero_backend_falls_back_to_energy_when_model_missing(
    tmp_path, monkeypatch, capsys
):
    def missing(_explicit=""):
        raise FileNotFoundError(
            "silero_vad not installed; run `pip install --no-deps silero-vad`"
        )

    monkeypatch.setattr(vad_mod, "_locate_silero_onnx", missing)
    v = vad_mod.make_vad(VADConfig(backend="silero"))
    assert v.backend_name == "energy"
    assert "pip install --no-deps silero-vad" in capsys.readouterr().err
    cfg = AppConfig(
        vad=VADConfig(backend="silero"),
        context=ContextConfig(
            runs_dir=str(tmp_path / "runs"),
            persistent_desktop_memory=False,
            restore_recent_memory=False,
        ),
    )
    # Initialization only; this regression never invokes the model.
    rt = SkyDiveRuntime(cfg, llm=object(), asr=MockASR("x"))  # type: ignore[arg-type]
    assert rt.vad.backend_name == "energy"
    assert rt.history.runs_root.is_relative_to(tmp_path)


@pytest.mark.parametrize("backend", ["silero", "auto"])
def test_invalid_silero_sample_rate_is_not_hidden_by_fallback(backend):
    with pytest.raises(ValueError, match="8000 or 16000"):
        vad_mod.make_vad(VADConfig(backend=backend, sample_rate=0))


def test_silero_backend_is_used_when_installed():
    try:
        vad_mod._locate_silero_onnx()
        import numpy  # noqa: F401
        import onnxruntime  # noqa: F401
    except FileNotFoundError:
        pytest.skip("silero-vad not installed in this environment")
    except ImportError:
        pytest.skip("Silero ONNX dependencies not installed in this environment")
    assert vad_mod.make_vad(VADConfig(backend="silero")).backend_name == "silero"
