"""Build the offline simulator ZIP in the working directory (standard library only)."""

import argparse
import json
import re
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urljoin, urlsplit
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
ROOT = "MiniSkydive-Simulator"
DEFAULT_ZIP = Path(f"{ROOT}.zip")
ASSETS = {
    "": "index.html",
    "assets": "food.js github.svg panda-assets.js panda-star.webp star.svg wood.js",
    "demos": "index.html index.js",
    "dual": "index.html physics.js simulation.js style.css tasks.js ui.js view.js",
    "licenses": (
        "RoboTwin-LICENSE.txt food.txt mujoco-LICENSE.txt mujoco-NOTICE.txt "
        "mujoco-THIRD_PARTY_NOTICES.txt octicons.txt panda-LICENSE.txt "
        "panda-NOTICE.txt three.txt wood.txt"
    ),
    "src": (
        "bridge.js catalog.js controls.css focus.css gizmo.js input.js kinematics.js kitchen.js "
        "instruction.js physics.js props.js robot-shapes.js scene.js simulation.js style.css "
        "tabletop.js tcp.css tcp.js ui.js welcome.css welcome.js xyz.js"
    ),
    "vendor": "mujoco.js three.min.js",
}
# Reject common accidental local configuration, even in a permitted source file.
PRIVATE = re.compile(
    rb"(?:/Users/|/home/(?!web_user\b)[^/\s'\"]+/|"
    rb"/private/(?:var|tmp)/|[A-Za-z]:\\Users\\|"
    rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    rb"\b(?:github_pat_|gh[pousr]_|sk-(?:proj-)?)[A-Za-z0-9_-]{20,}|"
    rb"\b(?:ANTHROPIC|OPENAI|DEEPSEEK)_(?:API_KEY|AUTH_TOKEN)\b|"
    rb"\bBearer\s+[A-Za-z0-9._-]{16,})"
)


class References(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.page = page
        self.paths = set()

    def handle_starttag(self, tag, attrs):
        for attr, value in attrs:
            if attr not in {"href", "src"} or not value:
                continue
            target = urlsplit(urljoin(self.page, value))
            if not target.scheme and not target.netloc:
                self.paths.add(target.path)


def read_manifest(path, name):
    """Read a static window assignment without executing JavaScript."""
    if path.is_symlink() or not path.is_file():
        raise SystemExit(f"Missing or unsafe manifest: {name}")
    text = path.read_text(encoding="utf-8").strip()
    prefix = f"window.{name} = "
    if not text.startswith(prefix) or not text.endswith(";"):
        raise SystemExit(f"Invalid manifest: {name}")
    return json.loads(text[len(prefix) : -1])


def demo_files(index):
    """Different recordings can share a scene, but not a media filename."""
    catalog = read_manifest(HERE.parent / "web/src/catalog.js", "RobotScenes")
    scenes = {row["id"] for mode in ("single", "dual") for row in catalog[mode]}
    demos = read_manifest(index, "RobotDemos")
    if not isinstance(demos, list):
        raise SystemExit("Expected a list of videos")
    seen = set()
    for demo in demos:
        scene = demo.get("id") if isinstance(demo, dict) else None
        if not isinstance(scene, str) or scene not in scenes:
            raise SystemExit(f"Unknown video scene ID: {scene}")
        clip = demo.get("clip", scene)
        # The same archive must also extract on Windows (no device names).
        if (
            not isinstance(clip, str)
            or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", clip)
            or re.fullmatch(r"con|prn|aux|nul|(?:com|lpt)[0-9]", clip)
        ):
            raise SystemExit("Invalid video filename")
        if clip in seen:
            raise SystemExit(f"Duplicate video filename: {clip}")
        seen.add(clip)
        yield f"{clip}.jpg"
        yield f"{clip}.mp4"


def files():
    yield f"{ROOT}/index.html", HERE / "launcher.html"
    yield f"{ROOT}/LICENSE.txt", HERE.parent / "LICENSE"
    yield f"{ROOT}/LICENSE-APACHE.txt", REPO / "LICENSE"
    yield f"{ROOT}/UPSTREAMS.md", REPO / "UPSTREAMS.md"
    for folder, names in ASSETS.items():
        directory = HERE.parent / "web" / folder
        if directory.is_symlink():
            raise SystemExit("Refusing symlink under web/")
        filenames = names.split()
        if folder == "demos":
            filenames.extend(demo_files(directory / "index.js"))
        for name in filenames:
            path = directory / name
            yield f"{ROOT}/{path.relative_to(HERE.parent).as_posix()}", path


def write_files(archive):
    digests = {}
    references = set()
    for name, path in files():
        if path.is_symlink() or not path.is_file():
            raise SystemExit(f"Missing or unsafe file: {name}")
        data = path.read_bytes()
        if not data or PRIVATE.search(data):
            raise SystemExit(f"Empty or potentially private content: {name}")
        if name.endswith(".html"):
            parser = References(name)
            parser.feed(data.decode("utf-8"))
            parser.close()
            references.update(parser.paths)
        # Fixed timestamps, permissions and ordering keep builds reproducible.
        entry = ZipInfo(name, (2026, 1, 1, 0, 0, 0))
        entry.create_system = 3
        entry.external_attr = 0o100644 << 16
        archive.writestr(entry, data, compress_type=ZIP_DEFLATED, compresslevel=9)
        digests[name] = sha256(data).digest()
    missing = references.difference(digests)
    if missing:
        raise SystemExit(
            f"Local HTML dependencies missing from manifest: {sorted(missing)}"
        )
    return digests


def build(output):
    if output.is_symlink() or output.suffix.lower() != ".zip":
        raise SystemExit("Output must be a .zip file, not a symlink")
    with TemporaryDirectory(dir=output.parent) as temp:
        target = Path(temp) / "bundle.zip"
        with ZipFile(target, "w") as archive:
            digests = write_files(archive)
        with ZipFile(target) as archive:
            if archive.namelist() != list(digests):
                raise SystemExit("ZIP manifest mismatch")
            for name, digest in digests.items():
                if sha256(archive.read(name)).digest() != digest:
                    raise SystemExit(f"ZIP content mismatch: {name}")
        target.replace(output)
    print(f"{output}  {len(digests)} files  {output.stat().st_size} bytes")
    print("sha256", sha256(output.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_ZIP)
    build(parser.parse_args().output)
