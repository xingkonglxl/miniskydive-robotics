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
import re
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import parse_qs, urlencode, urlparse

import loop_bench

PROJECT = Path(__file__).resolve().parents[1]
DEFAULT_WEB_ROOT = PROJECT / "skydive-in-robotics" / "web"

CLAUDE_MODELS = ("claude-opus-5-6", "claude-sonnet-5-6")
GOAL_MAX_LENGTH = 300


def normalize_goal(value: str) -> str:
    """Validate a user-supplied goal without deriving actions from its wording."""
    if not isinstance(value, str):
        raise ValueError("目标必须是文本")
    if re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]", value):
        raise ValueError("目标只能包含单行可见文本")
    goal = " ".join(value.split())
    if not goal:
        raise ValueError("目标不能为空")
    if len(goal) > GOAL_MAX_LENGTH:
        raise ValueError(f"目标不能超过 {GOAL_MAX_LENGTH} 个字符")
    return goal


def finish_instruction(keep_closed: bool | None) -> str:
    """Describe a completion policy independently of any scene or object."""
    if keep_closed is True:
        return "目标达成后保持夹紧，不要主动松开或重抓。"
    if keep_closed is False:
        return "若有夹持，释放前看图确认目标到位，再松开并退开。"
    return (
        "结束时依据当前目标语义判断是否保持夹紧或松开退开，不要沿用先前目标的完成假设。"
    )


class SceneCatalog(NamedTuple):
    """Scene instructions split by arm type, plus scenes that finish while holding."""

    single: dict[str, str]
    dual: dict[str, str]
    hold: set[str]


def resolve_goal(
    scene: str,
    goal: str | None = None,
    hold: bool | None = None,
    *,
    catalog: SceneCatalog | None = None,
) -> tuple[str, bool | None]:
    """Resolve a goal and its completion policy without changing the layout."""
    scenes = DEFAULT_CATALOG if catalog is None else catalog
    defaults = scenes.dual if scene in scenes.dual else scenes.single
    if scene not in defaults:
        raise ValueError(f"未知场景: {scene}")
    current = defaults[scene] if goal is None else normalize_goal(goal)
    if hold is not None and not isinstance(hold, bool):
        raise ValueError("hold must be a boolean or None")
    if goal is None and hold is None:
        hold = scene in scenes.hold
    return current, hold


def load_scenes(
    path: Path = DEFAULT_WEB_ROOT / "src" / "catalog.js",
) -> SceneCatalog:
    """Extract only the instructions and completion policy; never run catalog code."""
    if not path.is_file():
        raise ValueError(f"场景目录文件不存在: {path}")
    source = path.read_text(encoding="utf-8").strip()
    prefix = "window.RobotScenes = "
    if not source.startswith(prefix) or not source.endswith(";"):
        raise ValueError(f"场景目录格式错误: {path}")
    catalog = json.loads(source[len(prefix) : -1])
    if not isinstance(catalog, dict):
        raise ValueError(f"场景目录根节点必须是对象: {path}")
    single, dual, held = {}, {}, set()
    for arm, scenes in (("single", single), ("dual", dual)):
        rows = catalog.get(arm)
        if not isinstance(rows, list) or not rows:
            raise ValueError(f"场景目录 {arm} 必须是非空数组")
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError(f"场景条目必须是对象: {arm}")
            scene, instruction = row.get("id"), row.get("instruction")
            if not isinstance(scene, str) or not re.fullmatch(
                r"[a-z][a-z0-9_]{0,63}", scene
            ):
                raise ValueError(f"非法场景 ID: {scene}")
            if scene in single or scene in dual:
                raise ValueError(f"重复场景 ID: {scene}")
            if not isinstance(instruction, str) or not instruction.strip():
                raise ValueError(f"场景指令为空: {scene}")
            if not isinstance(row.get("hold", False), bool):
                raise ValueError(f"场景 {scene} 的 hold 必须是布尔值")
            scenes[scene] = instruction
            if row.get("hold"):
                held.add(scene)
    return SceneCatalog(single, dual, held)


DEFAULT_CATALOG = load_scenes()
SCENES, DUAL_SCENES, HOLD_SCENES = DEFAULT_CATALOG


def catalog_for_web_root(web_root: Path) -> SceneCatalog:
    """Use a custom page's catalog, or reuse the bundled catalog without reparsing it."""
    if web_root == DEFAULT_WEB_ROOT:
        return DEFAULT_CATALOG
    return load_scenes(web_root / "src" / "catalog.js")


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
    parser = loop_bench.case_parser(numeric=True)
    parser.add_argument("--scene", metavar="ID", default="spatial03")
    parser.add_argument(
        "--goal",
        type=normalize_goal,
        metavar="TEXT",
        help="覆盖当前布局的目标文本；不改变场景、物体坐标或机械臂初始位姿",
    )
    parser.add_argument("--sim-prompt", action="store_true")
    parser.add_argument(
        "--compact-ui", action="store_true", help="Use the numeric-only layout"
    )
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
    args.web_root = args.web_root.expanduser().resolve()
    try:
        args.catalog = catalog_for_web_root(args.web_root)
    except (OSError, ValueError) as exc:
        parser.error(f"无法读取 --web-root 场景目录: {exc}")
    if args.scene not in args.catalog.single and args.scene not in args.catalog.dual:
        parser.error(f"--scene {args.scene!r} 不在 --web-root 场景目录中")
    if (
        args.target_xyz or args.group_xyz or args.batch_xyz or args.compact_ui
    ) and args.control != "numeric":
        parser.error("XYZ options and --compact-ui require --control numeric")
    if args.scene in args.catalog.dual and (
        args.control != "numeric"
        or args.compact_ui
        or args.target_xyz
        or args.group_xyz
        or args.batch_xyz
    ):
        parser.error(
            "dual scenes require --control numeric without single-arm layout or XYZ options"
        )
    args.claude = args.model in CLAUDE_MODELS
    if args.claude:
        if args.effort not in ("low", "medium", "high"):
            parser.error("Claude 5.6 benchmark supports low, medium, high")
        if args.claude_fast is None:
            args.claude_fast = True
    elif args.claude_fast is not None:
        parser.error("--claude-fast requires a Claude model")
    loop_bench.prepare_case(parser, args)
    return args


def control_instructions(control: str) -> str:
    common = (
        "运行环境：当前是独立无头 Chrome 中的机器人仿真网页，截图只包含这个模拟器，"
        "通常左图为主视角、右图为腕部视角。仅使用画面下方当前控制台中的可见控件，"
        "不要切换控制模式。可以使用适合当前模式的点击、拖拽、输入、按键、等待、"
        "noop 和 done；不要打开应用、浏览器地址、终端、剪贴板，也不要使用脚本。"
        "每次依据最新截图判断与操作。"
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
    goal: str | None = None,
    compact_ui: bool = False,
    focus_ui: bool = True,
    catalog: SceneCatalog | None = None,
) -> type[Any]:
    """Build a BrowserWorker subclass bound to one local web-app root."""

    web_root = Path(web_root).expanduser().resolve()
    selected_catalog = catalog_for_web_root(web_root) if catalog is None else catalog
    dual = scene in selected_catalog.dual
    expected_goal, _ = resolve_goal(scene, goal, catalog=selected_catalog)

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
                return f"{self.base_url}dual/index.html?{urlencode({'task': scene})}"
            params = {"task": scene}
            if compact_ui:
                params["control"] = "numeric"
            elif self.control in ("axis", "numeric"):
                # URLSearchParams reads location.search, so the query must
                # precede the fragment for the simulator to preselect axis.
                params["control"] = "axis"
            return f"{self.base_url}index.html?{urlencode(params)}#sim"

        def _serve(self, route: Any) -> None:
            if route.request.url.startswith(
                self.base_url
            ) or route.request.url.startswith(("data:", "blob:")):
                route.continue_()
            else:
                route.abort()

        def _initial_state(self, page):
            state = page.evaluate(
                "goal => goal ? window.skydive.setInstruction(goal) : window.skydive.getState()",
                expected_goal if goal is not None else None,
            )
            if (
                state.get("sceneId") != scene
                or state.get("instruction") != expected_goal
            ):
                raise RuntimeError(f"页面初始场景或目标异常: {state.get('sceneId')}")
            return state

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
                state = self._initial_state(page)
                self._setup_info = dict(
                    url=page.url,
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

            state = self._initial_state(page)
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
                "motion_mode": "axis" if axis_mode else "button",
                "focus_mode": focus_mode,
                "axis_mode": axis_mode,
                "button_mode": not axis_mode,
                "numeric_input_visible": numeric_visible,
                "query_control": parse_qs(urlparse(page.url).query).get(
                    "control", [None]
                )[0],
                "initial_revision": state.get("revision"),
                "action_policy": (
                    "numeric_visible_ui_only"
                    if self.control == "numeric"
                    else "simulator_visible_ui_only"
                ),
            }
            self._save_setup(state)

        def _save_setup(self, state):
            self._setup_info.update(
                scene=state,
                goal=expected_goal,
                control=self.control,
                viewport=self.viewport,
                device_scale_factor=bench.DSF,
            )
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
    import sim_bench as bench

    catalog = args.catalog
    web_root = args.web_root
    if not (web_root / "index.html").is_file():
        raise RuntimeError(f"本地仿真网页不存在: {web_root / 'index.html'}")
    dual = args.scene in catalog.dual
    goal, keep_closed = resolve_goal(args.scene, args.goal, catalog=catalog)
    if dual:
        instructions = (
            "只用仿真页可见的 XYZ 增量框、夹爪、同步与坐标系控件。"
            "默认使用两臂共用的世界系：画面向右 +X，向远处 +Y，上升 +Z。"
            '平移一轮连发三行：click x y 选对应输入框，type "0 0 5" 输入增量毫米，press Enter。'
            "相邻独立动作可同轮执行；开启同步后，操作一侧会带动另一侧。"
            "若需抓取，抓取前和抬起后均须看新图。不读取源码、物体状态或调用其他应用。"
        )
    else:
        instructions = control_instructions(
            "target" if args.target_xyz else args.control
        )
    instructions += finish_instruction(keep_closed)
    if args.batch_xyz:
        instructions += (
            "\n只用增量，输入框有蓝边且为空时直接 type 和 press Enter。标准俯视抓取，"
            "腕部画面向上为基座 +X，向左为 +Y。按最新图像估计位移，合并 XYZ。"
            "一轮可输出多条命令，每条独占一行；短距离无碰撞运动可以连做。"
            "例如闭合后垂直提起再看图，确认抓牢后再平移；若没抓到，根据实际偏差调整。"
            "在抓取前、提起后、释放前等关键节点和结束时看图确认。"
        )
    if args.compact_ui and args.batch_xyz:
        instructions += (
            " 这个界面启动和点击夹爪后自动聚焦增量框，看到蓝色边框直接输入。"
            "一次接近可同时水平对齐与下降到物体上方，注意周围遮挡；"
            "需要放置时在目标上方垂直下放，接触即停。保持易倒物体直立。"
        )
    if args.group_xyz:
        instructions += (
            "\n每轮平移请一次输出完整的点击输入框、输入 XYZ 增量、按回车三条指令，每条单独一行。"
            "输入框已聚焦且为空时可省略点击。每轮只移动一次，移动后重新看图；"
            "闭合和张开夹爪分开执行。"
        )

    worker_factory = make_worker_class(
        bench,
        web_root,
        scene=args.scene,
        goal=args.goal,
        compact_ui=args.compact_ui,
        catalog=catalog,
    )
    cli = None
    if args.claude:
        from claude_cli_bench import ClaudeCLI

        cli = ClaudeCLI(args.model, args.effort, args.claude_fast, args.out_dir)
    summary, setup = await loop_bench.run_measured(
        bench,
        args,
        llm=cli,
        goal=goal,
        instructions=instructions,
        worker_factory=worker_factory,
    )
    summary.update(
        {
            "web_root": str(web_root),
            "scene": args.scene,
            "goal": goal,
            "keep_closed": keep_closed,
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
            "web_url": setup.get("url"),
            "motion_mode": setup.get("motion_mode"),
            "focus_mode": setup.get("focus_mode"),
            "numeric_input_visible": setup.get("numeric_input_visible"),
        }
    )
    if cli:
        summary.update(
            transport="claude-code-cli",
            fast_requested=args.claude_fast,
            claude_calls=cli.calls,
            clock="includes CLI startup per request",
        )
        if not cli.calls or any(not c["ok"] for c in cli.calls):
            summary["exit_code"] = summary["exit_code"] or 2
    return loop_bench.save_summary(args.out_dir, summary)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
