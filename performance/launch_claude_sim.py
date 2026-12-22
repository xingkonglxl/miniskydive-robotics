"""Start interactive Claude Code with only the bundled simulator MCP tools."""

import argparse
import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory

from claude_sim_mcp import ALL_SCENES, TOOLS, server_config


def task(scene):
    return (
        f'只用 single_arm。先 reset(scene="{scene}")。目标：{ALL_SCENES[scene].rstrip("。")}。'
        "只依据最新截图、工具方向提示和返回读数自行决定动作，不用其他工具或物体坐标。"
        "不确定位置时先用较小增量并看图纠偏，避免让末端或机械臂穿过物体。"
        "抓取、搬运、放置等关键变化后检查图像和读数；空抓或碰偏后基于新图调整。"
        "每批用最新 frame，可把适合连续执行的 1–3 小步合并到 act。"
        "最多 15 批或 elapsed_ms 达 150000 即停止，勿 reset 重试。"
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
        "claude-opus-5-6",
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", choices=ALL_SCENES)
    parser.add_argument("--effort", choices=("low", "medium", "high"))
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
    workdir = args.workdir.expanduser().absolute()
    try:
        validate_paths(workdir, args.record_dir)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    session = str(uuid.uuid4())
    if args.print_command:
        config = {"mcpServers": {"single_arm": server_config(args.record_dir)}}
        argv = claude_argv(binary, effort, session, config, args.fast)
        print(
            json.dumps(
                {
                    "cwd": str(workdir),
                    "claude_argv": argv,
                    "prompt": task(scene),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return
    print(f"请求 Opus 5.6 · {effort} · {scene} · 会话 {session}", flush=True)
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
                "single_arm": server_config(args.record_dir, ready_file=ready_file)
            }
        }
        argv = claude_argv(binary, effort, session, config, args.fast)
        env = os.environ.copy()
        env["CLAUDE_SIM_READY_FILE"] = str(ready_file)
        result = subprocess.run(
            [expect, "-f", str(script), task(scene), *argv],
            cwd=workdir,
            env=env,
            check=False,
        )
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
