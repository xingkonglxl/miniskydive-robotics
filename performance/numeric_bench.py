#!/usr/bin/env python3
"""Benchmark MiniSkydive against the local simulator with axis, button, or numeric controls.

The benchmark keeps the production MiniSkydive runtime and the existing
sim_bench/loop_bench measurement format. It serves the incremental web app from
localhost, enters focus mode, and applies an action policy tailored to the
selected control mode. Numeric mode permits only visible editor/gripper controls
and a tightly restricted sequence of numeric typing and Enter/Backspace keys.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
DEFAULT_WEB_ROOT = PROJECT / "skydive-in-robotics" / "web"

SCENES = {
    "spatial03": "将桌面中央的黑碗放到白盘上",
    "spatial06": "将白色烤盅上的黑碗放到白盘上",
    "block": "把红色积木放进红色方框内",
    "can": "将黄色饮料罐放入蓝绿色收纳篮",
    "ring": "将蓝色圆环套到橙色立柱上",
    "stack": "将红色 A 积木叠在蓝色 B 积木上",
    "serve": "将篮中的黄色饮料罐直立放在紫色圆杯垫上",
}

DUAL_SCENES = {
    "lift_pot": "两只夹爪分别夹住两侧锅柄，一起将锅水平抬离桌面。",
    "stack_blocks_two": "把红色积木放在桌面标记内，再将绿色积木叠在红色积木上，松开双爪。",
    "sort_blocks_two": "左右臂各抓一块积木，把红色单点块、绿色双点块分别放入同色标记内，松开双爪。",
}
DUAL_TARGETS = (
    "#leftXYZ, #rightXYZ, #sync, #world, #tool, .panel form button,"
    "button[data-motion$='-open'], button[data-motion$='-close']"
)

NUMERIC_TYPE_RE = re.compile(r"^[0-9+\-−., ]{1,80}$")
NUMERIC_KEYS = {
    "enter": "Enter",
    "backspace": "Backspace",
}
NUMERIC_TARGET_SELECTOR = (
    "#tcpEditor button, #tcpEditor input, "
    "#tcpEditor label[for='tcpVector'], #padClose, #padOpen"
)

# Only read-only hit testing. The model's own screenshot coordinates drive every
# click, matching sim_bench's browser-only safety boundary.
NUMERIC_TARGET_JS = """({x, y, selector}) => {
  const hit = document.elementFromPoint(x, y);
  const target = hit?.closest?.(selector);
  if (!target) return {ok:false, reason:'not a visible numeric simulator control'};
  const style = getComputedStyle(target);
  const rect = target.getBoundingClientRect();
  const apiVisible = typeof target.checkVisibility === 'function'
    ? target.checkVisibility({
        checkOpacity:true, checkVisibilityCSS:true,
        opacityProperty:true, visibilityProperty:true
      })
    : true;
  const visible = apiVisible && !target.hidden && !target.disabled &&
    style.display !== 'none' && style.visibility !== 'hidden' &&
    Number(style.opacity) > 0 && rect.width > 0 && rect.height > 0 &&
    rect.left <= x && x <= rect.right && rect.top <= y && y <= rect.bottom;
  if (!visible) return {ok:false, reason:'control is not visible or enabled'};
  const tag = target.tagName.toLowerCase();
  return {
    ok:true,
    kind: tag === 'input' ? 'input' : tag === 'label' ? 'label' : 'button',
    id: target.id || target.dataset.motion || '',
    text: (target.getAttribute('aria-label') || target.title ||
           target.textContent || target.value || '').trim().slice(0, 80),
  };
}"""

NUMERIC_FOCUS_JS = """selector => {
  const field = document.activeElement;
  if (!field?.matches(selector)) {
    return {ok:false, reason:'XYZ input is not focused'};
  }
  const style = getComputedStyle(field);
  const rect = field.getBoundingClientRect();
  const apiVisible = typeof field.checkVisibility === 'function'
    ? field.checkVisibility({
        checkOpacity:true, checkVisibilityCSS:true,
        opacityProperty:true, visibilityProperty:true
      })
    : true;
  const visible = apiVisible && !field.hidden && !field.disabled && !field.readOnly &&
    style.display !== 'none' && style.visibility !== 'hidden' &&
    Number(style.opacity) > 0 && rect.width > 0 && rect.height > 0;
  return visible
    ? {ok:true, id:field.id}
    : {ok:false, reason:'XYZ input is not visible or editable'};
}"""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Local MiniSkydive simulator benchmark (axis/button/numeric)"
    )
    parser.add_argument("--code-root", type=Path, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--scene", choices=[*SCENES, *DUAL_SCENES], default="spatial03")
    parser.add_argument("--sim-prompt", action="store_true")
    parser.add_argument(
        "--compact-ui", action="store_true", help="Use the numeric-only layout"
    )
    parser.add_argument(
        "--model",
        choices=(
            "gpt-6.3-astra",
            "deepseek-v4-flash",
            "claude-opus-5-6",
            "claude-sonnet-5-6",
        ),
        default="gpt-6.3-astra",
    )
    parser.add_argument(
        "--effort",
        choices=("low", "high", "max", "medium", "xhigh", "default"),
        default="low",
    )
    parser.add_argument(
        "--control", choices=("axis", "button", "numeric"), required=True
    )
    parser.add_argument("--max-steps", type=int, default=28)
    parser.add_argument("--max-seconds", type=float, default=180.0)
    parser.add_argument("--out-dir", type=Path, required=True)
    xyz = parser.add_mutually_exclusive_group()
    xyz.add_argument(
        "--batch-xyz",
        action="store_true",
        help="Group short moves between visual checks",
    )
    xyz.add_argument(
        "--group-xyz",
        action="store_true",
        help="Ask for one complete numeric move per visual decision",
    )
    xyz.add_argument(
        "--target-xyz",
        action="store_true",
        help="Ask the model to select absolute base coordinates",
    )
    parser.add_argument("--web-root", type=Path, default=DEFAULT_WEB_ROOT)
    parser.add_argument(
        "--claude-fast",
        action=argparse.BooleanOptionalAction,
        help="Request Claude Code fastMode independently of effort (default: on for all Claude levels)",
    )
    args = parser.parse_args(argv)
    if (
        args.target_xyz or args.group_xyz or args.batch_xyz or args.compact_ui
    ) and args.control != "numeric":
        parser.error("XYZ options and --compact-ui require --control numeric")
    if args.scene in DUAL_SCENES and (
        args.control != "numeric"
        or args.compact_ui
        or args.target_xyz
        or args.group_xyz
        or args.batch_xyz
    ):
        parser.error(
            "dual scenes require --control numeric without single-arm layout or XYZ options"
        )
    if args.model.startswith("claude-"):
        if args.effort not in ("low", "medium", "high"):
            parser.error("Claude 5.6 benchmark supports low, medium, high")
        if args.claude_fast is None:
            args.claude_fast = True
    elif args.claude_fast is not None:
        parser.error("--claude-fast requires a Claude model")
    return args


def control_instructions(control: str) -> str:
    common = (
        "运行环境：当前是独立无头 Chrome 中的机器人仿真网页，截图只包含这个模拟器，"
        "通常左图为主视角、右图为腕部视角。仅使用画面下方当前控制台中的可见控件，"
        "不要切换控制模式。可以使用适合当前模式的点击、拖拽、输入、按键、等待、"
        "noop 和 done；不要打开应用、浏览器地址、终端、剪贴板，也不要使用脚本。"
        "每次依据最新截图判断与操作；松开夹爪并退开，确认指定物体稳定在目标位置后再结束。"
    )
    instructions = {
        "axis": (
            "当前控制为 axis（拖拽）：在下方“末端平移”和“末端旋转”区，沿彩色 "
            "X/Y/Z 箭头或 Roll/Pitch/Yaw 圆环的轴线拖动；夹爪使用“闭合”或“张开”"
            "按钮。不要使用按钮键区或数值输入框。"
        ),
        "button": (
            "当前控制为 button（按钮）：在下方“末端增量控制”或关节/夹爪按键区，"
            "先选平移或旋转步长，再点击对应轴的加/减按钮（可以重复点击同一按钮）；"
            "夹爪使用“闭合”或“张开”。不要拖拽，不要切换模式。"
        ),
        "numeric": (
            "当前控制为 numeric（数值，基座系，单位 mm）：主操作区为画面下方"
            "“基座坐标”面板。平移时先用左键点击 XYZ 输入框（#tcpVector）使其获得焦点，"
            "再只输入按 X、Y、Z 排列的三个数值，例如 10 -5 0（允许空格、逗号、小数点"
            "和正负号），最后按 Enter 应用。输入框默认处于“增量”模式（成功后会自动"
            "清空），也可点击“目标”后输入基座系绝对坐标。为减少模型往返，可以在同一轮"
            "按顺序输出三个命令："
            'click X Y（坐标落在 XYZ 输入框内）、type "10 -5 0"、press Enter，'
            "页面会依次执行。只有 XYZ 输入框已聚焦时才可输入这些字符或按 "
            "Enter/Backspace。不要拖拽；除“基座坐标”面板内的可见控件和“闭合”"
            "“张开”两个夹爪按钮外，不要点击其他控件，也不要切换模式。"
        ),
        "target": (
            "本轮请先在基座坐标卡点击“目标”，之后只用目标 XYZ 绝对位置（基座系，毫米）平移。"
            "进入目标模式后输入框会自动选中三个当前值，回车移动后再次自动全选回填值。"
            "每次按 X Y Z 顺序输入三个用空格分隔的绝对坐标，小数与负号均可；"
            "输入及 press Enter 一次输出，每条指令独占一行。只有失焦时才需要点击输入框。"
            "每轮只移动一次，移动后重新看图；闭合和张开夹爪分开执行。"
            "仅操作基座坐标输入区和夹爪按钮，不使用拖拽和单轴微调。"
        ),
    }
    return f"{common}\n{instructions[control]}"


class _LocalHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 32


class _QuietStaticHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return None


def make_worker_class(
    bench: Any,
    web_root: Path,
    *,
    scene: str = "spatial03",
    compact_ui: bool = False,
    focus_ui: bool = True,
) -> type[Any]:
    """Build a BrowserWorker subclass bound to one local web-app root."""

    dual = scene in DUAL_SCENES

    class LocalWebWorker(bench.BrowserWorker):
        def __init__(self, out_dir: Path, control: str, log: Any) -> None:
            super().__init__(out_dir, control, log)
            self.web_root = web_root
            self.base_url = ""
            self._server: ThreadingHTTPServer | None = None
            self._server_thread: threading.Thread | None = None

        def start(self) -> None:
            handler = partial(_QuietStaticHandler, directory=str(self.web_root))
            try:
                server = _LocalHTTPServer(("127.0.0.1", 0), handler)
            except OSError as exc:
                raise RuntimeError(f"无法启动本地 Web 服务: {exc}") from exc
            self._server = server
            self.base_url = f"http://127.0.0.1:{server.server_port}/"
            thread = threading.Thread(
                target=server.serve_forever,
                kwargs={"poll_interval": 0.05},
                name="numeric-web-server",
                daemon=True,
            )
            self._server_thread = thread
            thread.start()
            try:
                super().start()
            except BaseException:
                self._stop_server()
                raise

        def _stop_server(self) -> None:
            server, thread = self._server, self._server_thread
            self._server = None
            self._server_thread = None
            if server is not None:
                try:
                    server.shutdown()
                finally:
                    server.server_close()
            if thread is not None and thread.is_alive():
                thread.join(5)

        def close(self) -> None:
            try:
                super().close()
            finally:
                self._stop_server()

        def _navigation_url(self) -> str:
            if dual:
                return f"{self.base_url}dual/index.html?task={scene}"
            page_url = f"{self.base_url}index.html"
            if compact_ui:
                return page_url + "?control=numeric#sim"
            if self.control in ("axis", "numeric"):
                # URLSearchParams reads location.search, so the query must
                # precede the fragment for the simulator to preselect axis.
                return page_url + "?control=axis#sim"
            return page_url + "#sim"

        def _serve(self, route: Any) -> None:
            if route.request.url.startswith(
                self.base_url
            ) or route.request.url.startswith(("data:", "blob:")):
                route.continue_()
            else:
                route.abort()

        def _setup_page(self, page: Any) -> None:
            page.route("**/*", self._serve)
            requested_url = self._navigation_url()
            page.goto(requested_url, wait_until="domcontentloaded", timeout=50000)
            page.wait_for_function(
                'typeof window.skydive?.getState === "function"',
                timeout=50000,
            )
            if dual:
                page.locator("#busy").wait_for(state="hidden")
                for side in ("left", "right"):
                    page.locator(f"#{side}XYZ").wait_for(state="visible")
                self._wait_stable(page)
                state = page.evaluate("window.skydive.getState()")
                if (
                    state["sceneId"] != scene
                    or state["instruction"] != DUAL_SCENES[scene]
                ):
                    raise RuntimeError("双臂任务不匹配")
                self._setup_info = dict(
                    url=page.url,
                    scene=state,
                    motion_mode="dual",
                    focus_mode=False,
                    numeric_input_visible=True,
                )
                self._save_setup(state)
                return
            if page.locator("#dismissFocusTip").is_visible():
                page.locator("#dismissFocusTip").click(timeout=5000)

            if page.evaluate("window.skydive.getState().sceneId") != scene:
                page.locator("#sceneChoice").click()
                page.locator(f'#sceneList button[data-id="{scene}"]').click()
                page.wait_for_function(
                    "id => window.skydive.getState().sceneId === id", arg=scene
                )

            if self.control in ("axis", "numeric"):
                if not page.evaluate("document.body.classList.contains('axis-mode')"):
                    page.locator("#axisMode").click(timeout=5000)
            elif page.locator("#buttonMode").get_attribute("aria-pressed") != "true":
                page.locator("#buttonMode").click(timeout=5000)

            if focus_ui:
                page.locator("#focusMode").click(timeout=5000)
                page.wait_for_function(
                    "() => document.body.classList.contains('focus-mode') && "
                    "location.hash === '#focus'",
                    timeout=10000,
                )
            self._wait_stable(page, 4500)

            state = page.evaluate("window.skydive.getState()")
            if (
                state.get("sceneId") != scene
                or state.get("instruction") != SCENES[scene]
            ):
                raise RuntimeError(f"页面初始场景异常: {state.get('sceneId')}")
            axis_mode = page.evaluate("document.body.classList.contains('axis-mode')")
            if compact_ui and not page.evaluate(
                "document.body.classList.contains('numeric-mode')"
            ):
                raise RuntimeError("精简数值模式未激活")
            focus_mode = page.evaluate("document.body.classList.contains('focus-mode')")
            numeric_visible = page.locator("#tcpVector").is_visible()
            if self.control in ("axis", "numeric") and not axis_mode:
                raise RuntimeError("拖拽/数值模式未激活 axis-mode")
            if self.control == "button" and axis_mode:
                raise RuntimeError("按钮模式意外进入了 axis-mode")
            if self.control == "numeric" and not numeric_visible:
                raise RuntimeError("数值模式未显示 #tcpVector 输入框")
            if focus_mode != focus_ui:
                raise RuntimeError("界面焦点模式与请求不一致")

            self._setup_info = {
                "url": page.url,
                "requested_url": requested_url,
                "web_root": str(self.web_root),
                "control": self.control,
                "motion_mode": "axis" if axis_mode else "button",
                "viewport": dict(bench.VIEWPORT),
                "device_scale_factor": bench.DSF,
                "focus_mode": focus_mode,
                "axis_mode": axis_mode,
                "button_mode": not axis_mode,
                "numeric_input_visible": numeric_visible,
                "query_control": parse_qs(urlparse(page.url).query).get(
                    "control", [None]
                )[0],
                "scene": state,
                "initial_revision": state.get("revision"),
                "action_policy": (
                    "numeric_visible_ui_only"
                    if self.control == "numeric"
                    else "simulator_visible_ui_only"
                ),
            }
            self._save_setup(state)

        def _save_setup(self, state):
            (self.out_dir / "initial_get_state.json").write_text(
                json.dumps(state, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            self.log.write("page_ready", **self._setup_info)

        def _click_target(self, page: Any, x: int, y: int) -> dict:
            if self.control != "numeric":
                return super()._click_target(page, x, y)
            info = page.evaluate(
                NUMERIC_TARGET_JS,
                {
                    "x": x,
                    "y": y,
                    "selector": DUAL_TARGETS if dual else NUMERIC_TARGET_SELECTOR,
                },
            )
            if not info.get("ok"):
                raise bench.BlockedAction(
                    "web_numeric_control_not_allowed: " + str(info.get("reason"))
                )
            return info

        def _dispatch(
            self, page: Any, verb: str, args: dict, frame: Any
        ) -> dict | None:
            if self.control != "numeric" or verb not in ("type", "press"):
                return super()._dispatch(page, verb, args, frame)
            if verb == "type":
                text = args.get("text")
                if not isinstance(text, str) or not NUMERIC_TYPE_RE.fullmatch(text):
                    raise bench.BlockedAction(
                        "web_policy_type_rejected: only numeric, space, sign, dot and comma characters are allowed"
                    )
            else:
                keys = args.get("keys")
                if isinstance(keys, str):
                    keys = [keys]
                key = None
                if isinstance(keys, (list, tuple)) and len(keys) == 1:
                    key = NUMERIC_KEYS.get(str(keys[0]).strip().lower())
                if key is None:
                    raise bench.BlockedAction(
                        "web_policy_press_rejected: only Enter or Backspace is allowed"
                    )
            focus = page.evaluate(
                NUMERIC_FOCUS_JS, "#leftXYZ, #rightXYZ" if dual else "#tcpVector"
            )
            if not focus.get("ok"):
                reason = focus.get("reason") or "#tcpVector is not focused"
                raise bench.BlockedAction(f"web_policy_{verb}_focus_required: {reason}")
            if verb == "type":
                page.keyboard.type(text)
                return {"kind": "input", "id": focus["id"], "text": text}
            page.keyboard.press(key)
            self._wait_stable(page, 4500 if key == "Enter" else 500)
            if key == "Enter":
                error = page.locator("#message" if dual else "#tcpHint.error")
                if error.is_visible():
                    raise bench.BlockedAction(error.inner_text()[:120])
            return {"kind": "input", "id": focus["id"], "key": key}

    return LocalWebWorker


async def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    code_root = args.code_root.expanduser().resolve()
    web_root = args.web_root.expanduser().resolve()
    out_dir = args.out_dir.expanduser().resolve()
    if not (web_root / "index.html").is_file():
        raise RuntimeError(f"本地仿真网页不存在: {web_root / 'index.html'}")

    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    sys.path.insert(0, str(code_root))
    import skydive_agent.agent.runtime as runtime_mod
    import skydive_agent.llm.client as client_mod

    if not Path(runtime_mod.__file__).resolve().is_relative_to(code_root):
        raise RuntimeError(
            f"wrong runtime import: {runtime_mod.__file__} not under {code_root}"
        )

    sys.path.insert(0, str(HERE))
    import loop_bench
    import sim_bench as bench
    from skydive_agent.llm import company_responses

    if not Path(company_responses.__file__).resolve().is_relative_to(code_root):
        raise RuntimeError(
            "wrong company_responses import: "
            f"{company_responses.__file__} not under {code_root}"
        )

    wire_counts = loop_bench.observe_sent_images(company_responses)
    bench.VIEWPORT.update(width=1280, height=828)
    if args.scene in DUAL_SCENES:
        goal = DUAL_SCENES[args.scene]
        finish_rule = (
            "对比抬锅前后的锅体位置、锅底与阴影间隙、双爪开度和高度。"
            "确认水平悬空即保持夹紧并结束，不要放下或重抓。"
            if args.scene == "lift_pot"
            else "放置后松开双爪并退开，从终图确认积木稳定在目标位置后再结束。"
        )
        instructions = (
            "只用仿真页可见的 XYZ 增量框、夹爪、同步与坐标系控件。"
            "默认使用两臂共用的世界系：画面向右 +X，向远处 +Y，上升 +Z。"
            '平移一轮连发三行：click x y 选对应输入框，type "0 0 5" 输入增量毫米，press Enter。'
            "相邻独立动作可同轮执行；开启同步后，操作一侧会带动另一侧。"
            f"抓取前和抬起后均须看新图。{finish_rule}不读取源码、物体状态或调用其他应用。"
        )
    else:
        goal = SCENES[args.scene]
        instructions = control_instructions(
            "target" if args.target_xyz else args.control
        )
    if args.batch_xyz:
        instructions += (
            "\n只用增量，输入框有蓝边且为空时直接 type 和 press Enter。标准俯视抓取，"
            "腕部画面向上为基座 +X，向左为 +Y。按最新图像估计位移，合并 XYZ。"
            "一轮可输出多条命令，每条独占一行；短距离无碰撞运动可以连做。"
            "例如闭合后垂直提起再看图，确认抓牢后平移再下降，张开后垂直退回再看图。"
            "抓取前、提起后、释放前和最终须看图确认；若没抓到，根据实际偏差调整。"
        )
    if args.compact_ui and args.batch_xyz:
        instructions += (
            " 这个界面启动和点击夹爪后自动聚焦增量框，看到蓝色边框直接输入。"
            "一次接近可同时水平对齐与下降到物体上方，注意周围遮挡；"
            "在目标上方再垂直下放，接触即停。保持易倒物体直立。"
        )
    if args.group_xyz:
        instructions += (
            "\n每轮平移请一次输出完整的点击输入框、输入 XYZ 增量、按回车三条指令，每条单独一行。"
            "输入框已聚焦且为空时可省略点击。每轮只移动一次，移动后重新看图；"
            "闭合和张开夹爪分开执行。"
        )

    bench.BrowserWorker = make_worker_class(
        bench, web_root, scene=args.scene, compact_ui=args.compact_ui
    )
    bench_control = "axis" if args.control == "numeric" else args.control
    cli = None
    if args.model.startswith("claude-"):
        from claude_cli_bench import ClaudeCLI

        cli = ClaudeCLI(args.model, args.effort, args.claude_fast, out_dir)
        bench.MODELS.add(args.model)
        bench.EFFORTS[args.model] = {"low", "medium", "high"}
    bench_args = bench.parse_args(
        [
            "--model",
            args.model,
            "--effort",
            args.effort,
            "--control",
            bench_control,
            "--max-steps",
            str(args.max_steps),
            "--max-seconds",
            str(args.max_seconds),
            "--out-dir",
            str(out_dir),
        ]
    )
    bench_args.sim_prompt = args.sim_prompt
    bench_args.control = args.control

    rc, result = await bench.run_case(
        bench_args, llm=cli, goal=goal, instructions=instructions
    )
    timing = loop_bench.diagnostics_timing(out_dir / "diagnostics.log")
    setup = result.get("page_setup") or {}
    summary = {
        "label": args.label,
        "code_root": str(code_root),
        "web_root": str(web_root),
        "imports": {
            "runtime": str(Path(runtime_mod.__file__).resolve()),
            "client": str(Path(client_mod.__file__).resolve()),
            "company_responses": str(Path(company_responses.__file__).resolve()),
        },
        "model": args.model,
        "effort": args.effort,
        "control": args.control,
        "scene": args.scene,
        "compact_ui": args.compact_ui,
        "sim_prompt": args.sim_prompt,
        "prompt_mode": next(
            (
                name
                for name, enabled in [
                    ("target", args.target_xyz),
                    ("batch-xyz", args.batch_xyz),
                    ("group-xyz", args.group_xyz),
                ]
                if enabled
            ),
            "default",
        ),
        "mac_buttons": False,
        "web_url": setup.get("url"),
        "motion_mode": setup.get("motion_mode"),
        "focus_mode": setup.get("focus_mode"),
        "numeric_input_visible": setup.get("numeric_input_visible"),
        "exit_code": rc,
        "duration_s": result.get("duration_s"),
        "status": (result.get("runtime_result") or {}).get("status"),
        "metrics": result.get("metrics") or {},
        "final_state": result.get("final_state") or {},
        "model_reported_done": result.get("model_reported_done"),
        "timing": timing,
        "sent_images_per_call": wire_counts,
    }
    if cli:
        summary.update(
            transport="claude-code-cli",
            fast_requested=args.claude_fast,
            claude_calls=cli.calls,
            clock="includes CLI startup per request",
        )
        if not cli.calls or any(not c["ok"] for c in cli.calls):
            rc = summary["exit_code"] = rc or 2
    (out_dir / "loop_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return rc


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
