"""Pinned SenseVoiceSmall assets for local ASR and offline installers (stdlib only)."""

from __future__ import annotations

import hashlib
import http.client
import os
import shutil
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

_REPO = "csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
_REVISION = "2365baeacb507f821a0c8120fcee3d484dba7a07"
_SHA256 = {
    "tokens.txt": "f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc",
    "model.int8.onnx": "c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51",
}


def default_local_asr_dir() -> Path:
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / "Skydive-Agent"
    elif sys.platform == "win32":
        base = (
            Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
            / "MiniSkydive"
        )
    else:
        base = Path.home() / ".cache" / "skydive-agent"
    return base / "models" / "sensevoice"


def _verify(path: Path) -> None:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != _SHA256[path.name]:
        raise RuntimeError(
            f"SenseVoice SHA-256 mismatch: {path}. Remove or restore the file."
        )


def _download(dst: Path) -> None:
    with tempfile.TemporaryDirectory(dir=dst.parent) as staging:
        tmp = Path(staging) / dst.name
        for host in ("hf-mirror.com", "huggingface.co"):
            url = f"https://{host}/{_REPO}/resolve/{_REVISION}/{dst.name}"
            try:
                print(f"[ASR] Downloading {dst.name} from {host} ...", flush=True)
                deadline = time.monotonic() + 600
                request = urllib.request.Request(
                    url, headers={"User-Agent": "MiniSkydive/0.2"}
                )
                with (
                    urllib.request.urlopen(request, timeout=15) as resp,
                    tmp.open("wb") as out,
                ):
                    while chunk := resp.read(256 * 1024):
                        if time.monotonic() > deadline:
                            raise TimeoutError(f"Timed out downloading {dst.name}")
                        out.write(chunk)
                _verify(tmp)
                tmp.replace(dst)
                return
            except (OSError, RuntimeError, http.client.HTTPException) as exc:
                last_error = exc
        raise RuntimeError(
            f"Failed to download {dst.name}: {last_error}"
        ) from last_error


def ensure_sensevoice_model(model_dir: Path, *, auto_download: bool = True) -> Path:
    """Validate cached assets and atomically install any missing files."""
    for name in _SHA256:
        path = model_dir / name
        if auto_download and (not path.is_file() or not path.stat().st_size):
            model_dir.mkdir(parents=True, exist_ok=True)
            _download(path)
        else:
            _verify(path)
    return model_dir


if __name__ == "__main__":
    cache, destination = map(Path, sys.argv[1:])
    local = default_local_asr_dir()
    source = local if all((local / name).is_file() for name in _SHA256) else cache
    ensure_sensevoice_model(source, auto_download=source == cache)
    destination.mkdir(parents=True, exist_ok=True)
    for name in _SHA256:
        shutil.copyfile(source / name, destination / name)
