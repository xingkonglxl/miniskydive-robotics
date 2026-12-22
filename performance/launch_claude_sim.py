"""Start interactive Claude Code with only the bundled simulator MCP tools."""

import argparse
import json
import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory

from claude_sim_mcp import (
    ALL_SCENES,
    MAX_BATCHES,
    MAX_TRIAL_MS,
    TOOLS,
    VIEWS,
    server_config,
)
from numeric_bench import DUAL_SCENES

REQUESTED_MODEL = "claude-opus-5-6"


def task(scene, view="metric"):
    guide = (
        "看俯视网格与夹爪两指相对目标的位置；一格50mm，网格刻度已是相对红十字的位移，"
        "左/下为负、右/上为正，别再取反或重复减当前坐标。"
        "抓取前确认两指跨在目标两侧；已跨住可直接下降闭合，不必把红十字移到物体中心。"
        "夹住后按物体中心到目标中心估算位移，并用侧视图估计高度；"
        "靠近后从全景核对是否偏移。"
        if view == "metric" and scene not in DUAL_SCENES
        else "根据工具的方向提示、最新相机图像和读数判断位移。"
    )
    return (
        f'只用 single_arm。先 reset(scene="{scene}")。目标：{ALL_SCENES[scene].rstrip("。")}。'
        "只依据最新截图、工具方向提示和返回读数自行决定动作，不用其他工具或物体坐标。"
        f"{guide}"
        "看清后合并XYZ接近，按物体可见高度估计夹持Z，水平已对齐时勿横移。"
        "抓取必须显式close；读数为80mm左右表示尚未夹住，不能直接试提。"
        "相邻安全动作可合并，如闭合与试提、张开与退开。夹取前、试提后、释放前、最后均看图核对。空抓时复查水平和高度。"
        "一次大幅升降若回执提示未到位，只看新图核对实际位置，勿假设本批已完整执行；"
        "如两指已在目标两侧，可直接原地闭合；否则先抬起再对准，避免在低位横移推挤。"
        "若回执提示读数已变化而拒绝动作，按返回的新图继续下一批，勿仅因此停止。"
        "每批直接调用act，用最新frame，steps中可放1–3个增量或开合字符串，勿解释过程。"
        f"最多 {MAX_BATCHES} 批或 elapsed_ms 达 {MAX_TRIAL_MS} 即停止，勿 reset 重试。"
        "最后只简报成败、批数、最后 elapsed_ms。"
    )


def resolve_executable(command, label):
    found = shutil.which(os.path.expanduser(command))
    if not found:
        raise FileNotFoundError(f"找不到可执行的 {label}")
    return str(Path(found).resolve())


def claude_argv(binary, effort, session, config, fast):
    argv = [
        binary,
        "--model",
        REQUESTED_MODEL,
        "--effort",
        effort,
        "--session-id",
        session,
        "--no-chrome",
        "--tools",
        "",
        "--strict-mcp-config",
        "--mcp-config",
        json.dumps(config),
        "--allowedTools",
        *(f"mcp__single_arm__{name}" for name in TOOLS),
    ]
    if fast:
        argv.extend(["--settings", json.dumps({"fastMode": True})])
    return argv


def prepare_workdir(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if path.is_symlink() or not path.is_dir() or info.st_uid != os.getuid():
        raise PermissionError("工作目录不是当前用户拥有的普通目录")
    if info.st_mode & 0o077:
        raise PermissionError("工作目录应仅当前用户可访问，请先确认权限为 0700")


def validate_paths(workdir, record_dir):
    if record_dir is None:
        return
    work = workdir.resolve()
    record = record_dir.expanduser().resolve()
    if work == record or work in record.parents or record in work.parents:
        raise ValueError("记录目录必须与专用工作目录互相独立")
    if record.exists():
        raise ValueError("记录目录必须是新路径")


def session_log_path(session, workdir, projects_root=None):
    if projects_root is None:
        config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
        projects_root = config.expanduser() / "projects"
    slug = re.sub(r"[^A-Za-z0-9]", "-", str(workdir.resolve()))
    return projects_root / slug / f"{session}.jsonl"


def summarize_session(path):
    """Only retain distinct main-session metadata, not messages or fragment counts."""
    info = {"models": set(), "efforts": set(), "speeds": set()}
    with path.open(encoding="utf-8", errors="replace") as log:
        for line in log:
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if (
                not isinstance(item, dict)
                or item.get("type") != "assistant"
                or item.get("isSidechain")
            ):
                continue
            msg = item.get("message")
            if not isinstance(msg, dict) or msg.get("model") == "<synthetic>":
                continue
            usage = msg.get("usage")
            fields = {
                "models": msg.get("model"),
                "efforts": item.get("effort"),
                "speeds": usage.get("speed") if isinstance(usage, dict) else None,
            }
            for key, value in fields.items():
                if isinstance(value, str) and value and value.isprintable():
                    info[key].add(value)
    return info


def report_session(path, fast_requested):
    try:
        info = summarize_session(path)
    except OSError:
        print("\n未能从本机会话核验实际模型与速度档；启动参数仅表示请求。", flush=True)
        return

    def values(key):
        return "、".join(sorted(info[key])) or "未记录"

    print(
        f"\n实际模型记录：{values('models')} · 思考强度 {values('efforts')} · 速度档 {values('speeds')}",
        flush=True,
    )
    if info["models"] and info["models"] != {REQUESTED_MODEL}:
        print(
            "注意：实际记录与请求的 Opus 5.6 不一致，请按实际模型区分结果。", flush=True
        )
    if fast_requested and info["speeds"] != {"fast"}:
        print("注意：已请求 Fast，但会话记录不能确认全程使用 fast。", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", choices=ALL_SCENES)
    parser.add_argument("--effort", choices=("low", "medium", "high"))
    parser.add_argument(
        "--view", choices=VIEWS, default="metric", help="单臂视图，双臂始终使用 raw"
    )
    parser.add_argument("--record-dir", type=Path)
    parser.add_argument(
        "--workdir", type=Path, default=Path("/private/tmp/claude-sim-run")
    )
    parser.add_argument("--print-command", action="store_true")
    parser.add_argument("--fast", action="store_true", help="Request session Fast mode")
    parser.add_argument(
        "--claude", default="claude", help="Claude Code executable name or path"
    )
    args = parser.parse_args()
    try:
        binary = resolve_executable(args.claude, "Claude Code")
    except FileNotFoundError:
        parser.error("请先安装 Claude Code，并确认 claude 在 PATH 中。")
    scene = args.scene
    if not scene:
        for n, label in enumerate(ALL_SCENES.values(), 1):
            print(f"{n:2}   {label}")
        choice = input("选择场景 [1]：").strip() or "1"
        if choice not in {str(i) for i in range(1, len(ALL_SCENES) + 1)}:
            parser.error("场景编号无效")
        scene = list(ALL_SCENES)[int(choice) - 1]
    effort = (
        args.effort or input("思考强度 low / medium / high [low]：").strip() or "low"
    )
    if effort not in ("low", "medium", "high"):
        parser.error("思考强度无效")
    view = "raw" if scene in DUAL_SCENES else args.view
    workdir = args.workdir.expanduser().absolute()
    try:
        validate_paths(workdir, args.record_dir)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    session = str(uuid.uuid4())
    if args.print_command:
        config = {
            "mcpServers": {
                "single_arm": server_config(
                    args.record_dir, view=args.view, limit_trial=True
                )
            }
        }
        argv = claude_argv(binary, effort, session, config, args.fast)
        print(
            json.dumps(
                {
                    "cwd": str(workdir),
                    "claude_argv": argv,
                    "prompt": task(scene, view),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return
    print(
        f"请求 Opus 5.6 · {effort} · {scene} · 视图 {view} · 会话 {session}",
        flush=True,
    )
    if args.record_dir:
        print(f"动作回执记录：{args.record_dir.expanduser().absolute()}", flush=True)
    print(
        "已请求 Fast；是否生效由组织和渠道决定，以会话实际模型与回执为准。"
        if args.fast
        else "本次为标准请求；需要尝试 Fast 可加 --fast，或在会话内输入 /fast。",
        flush=True,
    )
    try:
        prepare_workdir(workdir)
    except OSError as exc:
        parser.error(f"专用仿真工作目录不可用：{exc}")
    script = Path(__file__).with_name("launch_claude_cli.exp")
    try:
        expect = resolve_executable("expect", "expect")
    except FileNotFoundError:
        parser.error("缺少 expect，无法等待本地 MCP 就绪后发送任务。")
    with TemporaryDirectory(prefix="claude-sim-ready-") as ready_dir:
        ready_file = Path(ready_dir) / "mcp-ready"
        config = {
            "mcpServers": {
                "single_arm": server_config(
                    args.record_dir,
                    ready_file=ready_file,
                    view=args.view,
                    limit_trial=True,
                )
            }
        }
        argv = claude_argv(binary, effort, session, config, args.fast)
        env = os.environ.copy()
        env["CLAUDE_SIM_READY_FILE"] = str(ready_file)
        result = subprocess.run(
            [expect, "-f", str(script), task(scene, view), *argv],
            cwd=workdir,
            env=env,
            check=False,
        )
    report_session(session_log_path(session, workdir), args.fast)
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
