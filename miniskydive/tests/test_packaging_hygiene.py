"""Guard release helpers against private files, asset drift and missing notices."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest


MINI_ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


@pytest.fixture(autouse=True)
def isolated_build_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("SKYDIVE_BUILD_CACHE", str(tmp_path / "build-cache"))
    monkeypatch.delenv("SKYDIVE_BUILD_TMP", raising=False)


def helper(script, *args, check=True):
    return subprocess.run(
        ["bash", "-euc", "source scripts/package_assets.sh\n" + script, "bash", *args],
        cwd=MINI_ROOT,
        capture_output=True,
        text=True,
        check=check,
    )


def test_platform_builders_use_one_pinned_manifest():
    manifest = (MINI_ROOT / "scripts/package_assets.sh").read_text()
    for path in (
        "windows/package_windows.sh",
        "linux/package_linux.sh",
        "app/scripts/package_dmg.sh",
        "android/package_apk.sh",
    ):
        source = (MINI_ROOT / path).read_text()
        assert 'source "$ROOT/scripts/package_assets.sh"' in source
        assert "fetch_pinned " in source and "stage_assets " in source
        assert not re.search(r"[0-9a-f]{64}", source)
        assert not re.search(
            r"releases/latest|/resolve/main/|/raw/main/", manifest + source
        )


def test_config_template_and_fallback_key(tmp_path):
    dest = tmp_path / "output"
    dest.mkdir()
    config = tmp_path / "config.example.toml"
    shutil.copy(MINI_ROOT / config.name, config)
    (tmp_path / "config.toml").write_text('[llm]\napi_key_value = "private"')
    stage = 'ROOT="$1"\nstage_config "$2"'
    helper(stage, tmp_path, dest)
    output = dest / "config.toml"
    assert output.read_bytes() == config.read_bytes()
    raw = tomllib.loads(output.read_text())
    assert raw["server"]["host"] == "127.0.0.1" and raw["agent"]["dry_run"] is True
    config.write_text('llm."fallback_api_key_value" = "private"')
    assert helper(stage, tmp_path, dest, check=False).returncode != 0
    assert "private" not in output.read_text()


@pytest.mark.skipif(shutil.which("rsync") is None, reason="needs rsync")
def test_release_stagers_exclude_private_files(tmp_path):
    root, dest = tmp_path / "work tree", tmp_path / "release"
    dest.mkdir()
    root.mkdir()
    for name in ("README.md", "pyproject.toml"):
        shutil.copy(MINI_ROOT / name, root)
    shutil.copytree(MINI_ROOT / "plugin", root / "plugin")
    for name in (
        "src/skydive_agent/config.py",
        "src/skydive_agent/api/effort.html",
        "src/skydive_agent/.env.production",
        "src/skydive_agent/.venv/helper.py",
        "src/skydive_agent/credentials.json",
        "plugin/nested/settings.json",
        "plugin/.env",
        "plugin/key.pem",
        "plugin/bridge.local.json",
    ):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    helper(
        'ROOT="$1"\nstage_sources "$2" plugin\nassert_clean_package "$2"', root, dest
    )
    assert (dest / "src/skydive_agent/api/effort.html").is_file()
    assert (dest / "src/skydive_agent/config.py").is_file()
    assert (dest / "plugin/skydive-computer-use/plugin.json").is_file()
    (dest / "plugin/bridge-production.json").touch()
    result = helper('assert_clean_package "$1"', dest, check=False)
    assert result.returncode and "bridge-production.json" in result.stderr


@pytest.mark.skipif(
    not all(map(shutil.which, ("curl", "shasum"))), reason="needs release tools"
)
def test_fetch_checked_rejects_changed_cache_and_corrupt_download(tmp_path):
    payload = tmp_path / "payload.bin"
    payload.write_bytes(b"expected bytes")
    cache = tmp_path / "cached file.bin"
    digest = hashlib.sha256(payload.read_bytes()).hexdigest()

    def fetch():
        return helper(
            'fetch_checked "$@"',
            str(cache),
            payload.as_uri(),
            digest,
            check=False,
        )

    assert fetch().returncode == 0
    assert cache.read_bytes() == payload.read_bytes()
    cache.write_bytes(b"corrupt")
    assert fetch().returncode != 0
    cache.unlink()
    payload.write_bytes(b"invalid")
    assert fetch().returncode != 0
    assert list(tmp_path.iterdir()) == [payload]


def test_packaged_licenses_match_the_source(tmp_path):
    helper(
        """
        ROOT="$PWD"
        fetch_checked() { printf 'fake VAD' > "$1"; }
        SKYDIVE_BUNDLE_SENSEVOICE=0 stage_assets "$1/package"
        """,
        tmp_path,
    )
    package = tmp_path / "package"
    for source in [
        MINI_ROOT / "LICENSE",
        MINI_ROOT / "THIRD_PARTY_NOTICES.md",
        *(MINI_ROOT / "licenses").glob("*-*.txt"),
        *(MINI_ROOT / "licenses").glob("*-*.md"),
    ]:
        assert (
            package / source.relative_to(MINI_ROOT)
        ).read_bytes() == source.read_bytes()


def test_package_scan_prunes_installed_python(tmp_path):
    vendor = tmp_path / "release/backend/python"
    vendor.mkdir(parents=True)
    (vendor / "cacert.pem").write_text("public CA")
    helper(
        'assert_clean_package "$1/release" "$1/release/backend/python"',
        tmp_path,
    )


def test_work_dir_does_not_fall_back_to_public_tmp(tmp_path):
    env = os.environ.copy()
    for key in ("HOME", "XDG_CACHE_HOME", "TMPDIR", "SKYDIVE_BUILD_TMP"):
        env.pop(key, None)
    env["SKYDIVE_BUILD_CACHE"] = str(tmp_path / "cache")
    result = subprocess.run(
        ["bash", "-euc", "source scripts/package_assets.sh\nmake_work_dir release", "bash"],
        cwd=MINI_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    work = Path(result.stdout.strip())
    assert work.parent == tmp_path / "cache" / "tmp"
    assert work.is_dir()
    shutil.rmtree(work)


def test_linux_bootstrap_recovers_partial_runtime_and_preserves_index(tmp_path):
    source = (MINI_ROOT / "linux/package_linux.sh").read_text()
    bootstrap = source.split("<<'SH'\n", 1)[1].split("\nSH\n", 1)[0] + "\n"
    package = tmp_path / "package"
    runtime = package / "runtime"
    runtime.mkdir(parents=True)
    script = runtime / "bootstrap.sh"
    script.write_text(bootstrap)

    venv_py = package / ".venv/bin/python"
    venv_py.parent.mkdir(parents=True)
    venv_py.write_text(
        '#!/usr/bin/env bash\nroot="$(cd "$(dirname "$0")/../.." && pwd)"\n'
        'test -f "$root/import-ok"\n'
    )
    venv_py.chmod(0o755)
    uv = runtime / "uv"
    uv.write_text(
        "#!/usr/bin/env bash\nset -euo pipefail\nroot=\"$(cd \"$(dirname \"$0\")/..\" && pwd)\"\n"
        "printf '%s\\n' \"$*\" >> \"$root/uv-calls.log\"\n"
        "if [ \"$1\" = pip ]; then\n"
        "  if [ \"${FAIL_PIP:-0}\" = 1 ]; then exit 1; fi\n"
        "  case \" $* \" in *\" --index-url \"*) exit 1 ;; esac\n"
        "  printf '%s' \"${UV_DEFAULT_INDEX:-}\" > \"$root/fallback-index\"\n"
        "  : > \"$root/import-ok\"\n"
        "fi\n"
        "exit 0\n"
    )
    uv.chmod(0o755)
    stamp = package / ".venv/.miniskydive_linux_ready"
    stamp.write_text("stale")

    env = os.environ.copy()
    for key in ("HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "TMPDIR"):
        env.pop(key, None)
    env["UV_DEFAULT_INDEX"] = "https://packages.example/simple"
    ok = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True)
    assert ok.returncode == 0, ok.stderr
    assert stamp.is_file()
    assert (package / "fallback-index").read_text() == env["UV_DEFAULT_INDEX"]
    calls = (package / "uv-calls.log").read_text().splitlines()
    assert any("venv --allow-existing" in call for call in calls)
    assert sum(call.startswith("pip ") for call in calls) == 2

    stamp.unlink()
    (package / "import-ok").unlink()
    env["FAIL_PIP"] = "1"
    failed = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True)
    assert failed.returncode != 0
    assert not stamp.exists()


def test_desktop_package_verification_checks_required_assets(tmp_path):
    package = tmp_path / "package"
    for name in (
        "config.toml",
        "LICENSE",
        "README.md",
        "UPSTREAMS.md",
        "THIRD_PARTY_NOTICES.md",
        "licenses/PortAudio-LICENSE.txt",
        "licenses/Go-LICENSE.txt",
        "models/silero_vad.onnx",
    ):
        path = package / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("present")
    assert helper(
        'SKYDIVE_BUNDLE_SENSEVOICE=0 verify_desktop_package "$1"',
        package,
        check=False,
    ).returncode == 0
    assert helper('verify_desktop_package "$1"', package, check=False).returncode != 0
    model = package / "models/sensevoice"
    model.mkdir(parents=True)
    for name in ("model.int8.onnx", "tokens.txt"):
        (model / name).write_text("model")
    assert helper('verify_desktop_package "$1"', package).returncode == 0
    (package / "config.toml").unlink()
    assert helper('verify_desktop_package "$1"', package, check=False).returncode != 0
