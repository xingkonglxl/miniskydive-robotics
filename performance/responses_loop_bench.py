#!/usr/bin/env python3
"""Run a controlled model loop against the bundled simulator.

Each response streams to an OpenAI-compatible Responses endpoint and invokes
only the local simulator MCP tools. Text receipts stay in history while image
history can be projected as adaptive, latest, or full. Adaptive starts with the
latest frame, adds key frames on explicit recall, and automatically attaches
the preceding frame when an action reports an execution issue. Timings keep
model, browser/tool, stable wait, screenshot, delayed verification, and close
phases separate.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter as now
from time import sleep

import httpx
from PIL import Image, ImageChops

from claude_sim_mcp import (
    ALL_SCENES,
    MAX_BATCHES,
    MAX_RECALLS,
    MAX_TRIAL_MS,
    Recorder,
    Simulator,
    VIEWS,
    dispatch,
    task,
)
from numeric_bench import DUAL_SCENES, normalize_goal, resolve_goal
from skydive_agent.config import LLMConfig
from skydive_agent.llm import responses_bridge as bridge


POLICIES = ("adaptive", "latest", "full")
VISIBLE_OUTPUT_DELTAS = {
    "response.output_text.delta",
    "response.function_call_arguments.delta",
}
GENERATED_DELTAS = VISIBLE_OUTPUT_DELTAS | {
    "response.reasoning_summary_text.delta",
    "response.reasoning_text.delta",
}


class TrialError(RuntimeError):
    """Controlled diagnostic, safe to include in local benchmark results."""


class History:
    """Retain text pairs; keep only the images required by the next request."""

    def __init__(self, prompt, policy):
        self.policy = policy
        self.items = [{"role": "user", "content": prompt}]
        self.details = {}
        self.wire = []
        self.images = []

    def describe(self, ref, payload):
        data = base64.b64decode(payload, validate=True)
        digest = hashlib.sha256(data).hexdigest()
        if ref not in self.details:
            with Image.open(io.BytesIO(data)) as image:
                size = list(image.size)
                image.verify()
            self.details[ref] = dict(
                frame=ref, size=size, byte_count=len(data), sha256=digest
            )
        elif self.details[ref]["sha256"] != digest:
            raise TrialError("image bytes changed for an existing frame")
        return self.details[ref]

    def add_tool_output(self, call, receipt, content):
        text = content[0]["text"]
        if "call_id" in call:
            self.items.extend(
                (
                    call,
                    {
                        "type": "function_call_output",
                        "call_id": call["call_id"],
                        "output": text,
                    },
                )
            )
        elif call["name"] == "observe":
            self.items.append(
                {
                    "role": "user",
                    "content": "画面有变化，旧决策已作废。最新观察：" + text,
                }
            )
        else:
            self.items[0]["content"] += "\n初始观察：" + text
        payloads = [block["data"] for block in content if block["type"] == "image"]
        if not payloads:
            # A text-only refusal does not invalidate the current image.
            if self.policy == "adaptive" and len(self.wire) > 1:
                self.images = self.images[-1:]
                self.wire = self.wire[-1:]
            return []
        refs = receipt.get("image_order", [receipt.get("frame")])
        if (
            not isinstance(refs, list)
            or len(refs) != len(payloads)
            or not all(refs)
            or refs[-1] != receipt.get("frame")
        ):
            raise TrialError("tool images do not end with the current frame")
        if self.policy != "full":
            self.images = []
            self.wire = []
        start = -1 if self.policy == "latest" else 0
        for ref, payload in zip(refs[start:], payloads[start:]):
            self.wire.append(self.describe(ref, payload))
            self.images.append(
                {
                    "type": "input_image",
                    "image_url": "data:image/jpeg;base64," + payload,
                }
            )
        return refs


def tools_payload(sim, policy):
    payload = []
    for tool in dispatch(sim, "tools/list", {})["tools"]:
        if tool["name"] in ("reset", "set_goal"):
            continue
        if tool["name"] == "recall" and policy != "adaptive":
            continue
        payload.append(
            {
                "type": "function",
                "name": tool["name"],
                "description": tool["description"],
                "strict": False,
                "parameters": tool["inputSchema"],
            }
        )
    return payload


def response_text(response):
    chunks = []
    for item in response.get("output", []):
        if item.get("type") != "message":
            continue
        for part in item.get("content", []):
            if part.get("type") in {"output_text", "text"} and part.get("text"):
                chunks.append(part["text"])
    return "\n".join(chunks)


def _error_text(exc):
    return str(exc) if isinstance(exc, TrialError) else type(exc).__name__


def read_response(streamed, record, started):
    if streamed.status_code != 200:
        raise TrialError(f"bridge HTTP {streamed.status_code}")
    record["headers_ms"] = round((now() - started) * 1000)
    response = None
    for line in streamed.iter_lines():
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload in {"", "[DONE]"}:
            continue
        event = json.loads(payload)
        elapsed = round((now() - started) * 1000)
        record.setdefault("first_event_ms", elapsed)
        kind = event.get("type")
        delta = event.get("delta")
        if delta and kind in GENERATED_DELTAS:
            record.setdefault("first_generated_ms", elapsed)
        if (
            delta
            and kind in VISIBLE_OUTPUT_DELTAS
            and record["first_output_ms"] is None
        ):
            record["first_output_ms"] = elapsed
        if delta and kind == "response.function_call_arguments.delta":
            record.setdefault("args_first_ms", elapsed)
        if kind == "response.function_call_arguments.done":
            record["args_done_ms"] = elapsed
        if kind == "response.completed":
            response = event.get("response")
            if not isinstance(response, dict):
                raise TrialError("model response payload is not an object")
            if response.get("error"):
                raise TrialError("model response contains error")
            status = response.get("status", "completed")
            if status != "completed":
                raise TrialError(f"model response status {status}")
            record["completed_ms"] = elapsed
            break
        if kind in ("response.failed", "response.incomplete", "error"):
            raise TrialError(f"model response {kind}")
        if event.get("error"):
            raise TrialError("model stream failed")
    return response


def model_request(client, args, history, tools, record):
    """Send the exact image sequence listed in the per-request audit metadata."""
    prep_started = now()
    started = None
    try:
        record.update(
            images=len(history.wire),
            wire_frames=[item["frame"] for item in history.wire],
            image_details=history.wire.copy(),
            bytes_total=sum(item["byte_count"] for item in history.wire),
            first_output_ms=None,
        )
        body = {
            "model": args.model,
            # Keep the actual vision input in user content. Some adapters only
            # detect images here, not inside a function_call_output.
            "input": [*history.items, {"role": "user", "content": history.images}],
            "tools": tools,
            "parallel_tool_calls": False,
            "stream": True,
            "store": False,
            "max_output_tokens": bridge.output_budget(
                LLMConfig(model=args.model, bridge_effort=args.effort)
            ),
        }
        if args.effort != "default":
            body["reasoning"] = {"effort": args.effort}
        if args.tier:
            body["service_tier"] = args.tier
        record["local_prep_ms"] = round((now() - prep_started) * 1000)
        started = now()
        record["started_at"] = datetime.now(timezone.utc).isoformat(
            timespec="milliseconds"
        )
        with client.stream(
            "POST",
            bridge.BASE + "/responses",
            json=body,
            headers={"Authorization": bridge._authorization()},
        ) as streamed:
            response = read_response(streamed, record, started)
        if response is None:
            raise TrialError("model response did not complete")
        usage = response.get("usage") or {}
        calls = [
            item
            for item in response.get("output", [])
            if item.get("type") == "function_call"
        ]
        record.update(
            actual_model=response.get("model"),
            actual_tier=response.get("service_tier"),
            effort=(response.get("reasoning") or {}).get("effort"),
            in_tokens=usage.get("input_tokens"),
            out_tokens=usage.get("output_tokens"),
            cached=(usage.get("input_tokens_details") or {}).get("cached_tokens"),
            thinking=(usage.get("output_tokens_details") or {}).get("reasoning_tokens"),
            output_types=[item.get("type") for item in response.get("output", [])],
            function_calls=len(calls),
        )
        actual = record["actual_model"]
        if actual != args.model and (args.model, actual) != (
            bridge.DEEPSEEK,
            bridge.DEEPSEEK_RECEIPT,
        ):
            record["model_mismatch"] = True
            raise TrialError("actual model differs from requested model")
        return response, calls
    except Exception as exc:
        record.update(failed=True, error=_error_text(exc))
        raise
    finally:
        ended = now()
        record["api_ms"] = round((ended - started) * 1000) if started is not None else 0
        if args.duplex and started is not None:
            record["_api"] = (started, ended)


def summarize(stats, wall_ms, batches, recalls, finish):
    models = [row for row in stats if row["kind"] == "model_request"]
    tools = [row for row in stats if row["kind"] == "tool"]
    tool_totals = Counter()
    for row in tools:
        tool_totals[row["tool"]] += row["tool_wall_ms"]
    api_total = sum(row["api_ms"] for row in models)
    first_values = [row.get("first_output_ms") for row in models]
    missing_first = sum(value is None for value in first_values)
    first_known = sum(value for value in first_values if value is not None)
    first_total = first_known if not missing_first else None
    tool_total = sum(row["tool_wall_ms"] for row in tools)
    capture_ms = sum(row.get("capture_ms") or 0 for row in tools)
    stable_ms = sum(row.get("stable_ms") or 0 for row in tools)
    setup_io_ms = 0
    mcp_wrap_ms = 0
    for row in tools:
        receipt = row.get("receipt_tool_ms")
        if receipt is None:
            mcp_wrap_ms += row["tool_wall_ms"]
            continue
        mcp_wrap_ms += max(0, row["tool_wall_ms"] - receipt)
        setup_io_ms += max(
            0,
            receipt - (row.get("capture_ms") or 0) - (row.get("stable_ms") or 0),
        )
    overlap = sum(row.get("overlap_ms", 0) for row in models)
    confirmation = sum(row.get("confirmation_ms", 0) for row in models)
    recheck = sum(row.get("recheck_ms", 0) for row in models)
    client_overhead = (
        wall_ms - api_total - tool_total - confirmation - recheck + overlap
    )
    local_prep = sum(row.get("local_prep_ms") or 0 for row in models)
    frames = [row for row in tools if row.get("trial_elapsed_ms") is not None]
    final = models[-1] if models else None
    final_ms = (
        final["api_ms"]
        if finish == "final_message" and final and final["function_calls"] == 0
        else None
    )
    return {
        "finish": finish,
        "requests": len(models),
        "speculations": sum("overlap_ms" in row for row in models),
        "discarded": sum(bool(row.get("discarded")) for row in models),
        "batches": batches,
        "recalls": recalls,
        "automatic_reviews": sum(1 for row in tools if row.get("auto_review")),
        "actual_models": sorted(
            {row["actual_model"] for row in models if row.get("actual_model")}
        ),
        "efforts": sorted({row["effort"] for row in models if row.get("effort")}),
        "tiers": sorted(
            {row["actual_tier"] for row in models if row.get("actual_tier")}
        ),
        "images_per_request": [row["images"] for row in models],
        "in_tokens": sum(row.get("in_tokens") or 0 for row in models),
        "out_tokens": sum(row.get("out_tokens") or 0 for row in models),
        "thinking_tokens": sum(row.get("thinking") or 0 for row in models),
        "cached_tokens": sum(row.get("cached") or 0 for row in models),
        "wire_image_bytes": sum(row.get("bytes_total") or 0 for row in models),
        "wall_ms": wall_ms,
        "first_frame_to_last_frame_ms": (
            frames[-1]["trial_elapsed_ms"] if frames else 0
        ),
        "stages_ms": {
            "model_api_total": api_total,
            "overlap": overlap,
            "confirmation": confirmation,
            "recheck": recheck,
            "model_time_to_first_output": first_total,
            "model_time_to_first_output_known_sum": first_known,
            "missing_first_output_requests": missing_first,
            "model_after_first_output": (
                api_total - first_total if first_total is not None else None
            ),
            "model_local_prep": local_prep,
            "final_response": final_ms,
            "tool_calls_total": tool_total,
            "reset": tool_totals["reset"],
            "set_goal": tool_totals["set_goal"],
            "act": tool_totals["act"],
            "recall": tool_totals["recall"],
            "observe": tool_totals["observe"],
            "robot_stable_wait": stable_ms + confirmation,
            "screenshot_capture": capture_ms + recheck,
            "reset_and_ui_setup": setup_io_ms,
            "receipt_to_tool_wrapper": mcp_wrap_ms,
            "other_client_overhead": max(0, client_overhead - local_prep),
        },
        "tool_counts": dict(Counter(row["tool"] for row in tools)),
    }


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument(
        "--scene", choices=ALL_SCENES, metavar="ID", default="spatial03"
    )
    parser.add_argument(
        "--goal",
        action="append",
        type=normalize_goal,
        metavar="TEXT",
        help="可重复指定目标，在同一张桌面连续执行；只在首次启动时初始化布局",
    )
    policy = parser.add_mutually_exclusive_group()
    policy.add_argument(
        "--keep-closed",
        dest="keep_closed",
        action="store_true",
        help=(
            "目标完成后保持夹紧；省略时仅目录中带 hold 的原始目标保持夹紧，"
            "自定义目标按目标语义判断"
        ),
    )
    policy.add_argument(
        "--release",
        dest="keep_closed",
        action="store_false",
        help="目标完成后松开并退开",
    )
    parser.set_defaults(keep_closed=None)
    parser.add_argument("--view", choices=VIEWS, default="compact")
    parser.add_argument("--model", choices=bridge.MODELS, default=bridge.GPT)
    parser.add_argument("--effort", default="low")
    parser.add_argument(
        "--duplex", action="store_true", help="让下一轮推理与批末 XYZ 稳定检查并行"
    )
    parser.add_argument("--tier", choices=("priority", "default", "auto"))
    parser.add_argument(
        "--history",
        choices=POLICIES,
        default="adaptive",
        help=(
            "adaptive: latest image plus optional recall (default); latest: "
            "latest image without recall; full: replay all images"
        ),
    )
    parser.add_argument("--ui-timeout", type=int, default=5000)
    parser.add_argument(
        "--ui-mode",
        choices=("full", "focus"),
        default="full",
        help="Show the complete simulator workbench (default) or focus mode",
    )
    args = parser.parse_args(argv)
    if args.goal and len(args.goal) > 1 and args.keep_closed is not None:
        parser.error("连续目标请在各自的目标中写明保持或放置要求")
    if args.effort not in bridge.EFFORTS[args.model]:
        parser.error(f"{args.model} 不支持推理强度 {args.effort}")
    if args.tier and args.model != bridge.GPT:
        parser.error(f"{args.model} 不支持 --tier")
    if not 1 <= args.ui_timeout <= 30_000:
        parser.error("--ui-timeout 必须在 1–30000 毫秒之间")
    if args.ui_mode == "focus" and args.scene in DUAL_SCENES:
        parser.error("双臂场景没有单臂焦点界面")
    return args


class Trial:
    """Own one scene trial, its tool state, timing records, and final verification."""

    def __init__(self, args, *, index=0, sim=None):
        self.args = args
        goals = args.goal or [None]
        custom = goals[index]
        self.goal, self.keep_closed = resolve_goal(args.scene, custom, args.keep_closed)
        self.root = args.out_dir.expanduser().absolute()
        if len(goals) > 1:
            self.root /= f"round-{index + 1:02d}"
        self.root.mkdir(parents=True, mode=0o700, exist_ok=False)
        self.sim = sim or Simulator(
            self.root,
            view=args.view,
            limit_trial=True,
            ui_timeout_ms=args.ui_timeout,
            auto_review=args.history == "adaptive",
            focus_ui=args.ui_mode == "focus",
            trial_scene=args.scene,
            initial_goal=custom,
            initial_hold=self.keep_closed,
            duplex=args.duplex,
        )
        self.sim.recorder = Recorder(self.root / "evidence")
        self.tools = tools_payload(self.sim, args.history)
        view = "raw" if args.scene in DUAL_SCENES else args.view
        self.history = History(
            task(
                args.scene,
                view,
                recall=args.history == "adaptive",
                goal=custom,
                hold=self.keep_closed,
                initialized=True,
            ),
            args.history,
        )
        self.stats = []
        self.started = now()
        self.last_observation_at = None
        self.finish = "error"
        self.error = None
        self.final_answer = ""

    def report(self, record):
        self.stats.append(record)
        line = json.dumps(record, ensure_ascii=False)
        print(line, flush=True)
        with (self.root / "stats.jsonl").open("a", encoding="utf-8") as stream:
            print(line, file=stream)

    def confirm(self, future, record):
        """Watch feedback while the model plans. No commands run until both finish."""
        sim = self.sim
        frame = sim.archive.current
        started = now()
        issue = sim.worker._call(sim.wait_stable)
        self.last_observation_at = now()
        record["_check"] = (started, self.last_observation_at)
        record["confirmation_ms"] = round((self.last_observation_at - started) * 1000)
        if issue:
            raise TrialError("robot did not settle")

        def changed(page):
            state = page.evaluate("window.skydive.getState()")
            if state["sceneId"] != sim.scene or state["instruction"] != sim.goal:
                raise TrialError("simulator scene or goal changed")
            return sim.pose_changed(page)

        while not future.done():
            if sim.worker._call(changed):
                return False
            wait([future], timeout=0.1)
        image, record["recheck_ms"] = sim.worker._call(sim.capture)
        if sim.archive.current is not frame or sim.worker._call(changed):
            return False
        if image == frame.image:
            return True
        # The dual view is a screenshot of the whole workbench. Compare its
        # three cameras, not the blinking input caret or rounding of XYZ text.
        box = None
        if sim.dual:
            box = sim.worker._call(
                lambda page: page.locator(".feeds").evaluate(
                    "el => {const r=el.getBoundingClientRect(); return [r.left,r.top,r.right,r.bottom]}"
                )
            )

        def thumbnail(data):
            with Image.open(io.BytesIO(data)) as im:
                return im.crop(box).convert("RGB").reduce(4)

        before, after = thumbnail(frame.image), thumbnail(image)
        if before.size != after.size:
            return False
        delta = ImageChops.difference(before, after).convert("L")
        # Tolerate isolated JPEG noise, not a moving object.
        return sum(delta.histogram()[24:]) <= 0.0003 * delta.width * delta.height

    def request_model(self, client, request_index):
        record = dict(
            kind="model_request",
            request_index=request_index,
            history_policy=self.args.history,
        )
        try:
            args = client, self.args, self.history, self.tools, record
            if not self.sim.pending_settle:
                return model_request(*args)
            with ThreadPoolExecutor(1) as pool:
                future = pool.submit(model_request, *args)
                valid = self.confirm(future, record)
                result = future.result()
            self.sim.pending_settle = {}
            record["discarded"] = not valid
            return result if valid else None
        finally:
            api = record.pop("_api", None)
            check = record.pop("_check", None)
            if api and check:
                overlap = min(api[1], check[1]) - max(api[0], check[0])
                record["overlap_ms"] = max(0, round(overlap * 1000))
            record["elapsed_ms"] = round((now() - self.started) * 1000)
            self.report(record)

    def run_tool(self, request_index, call, tool_args):
        tool_started = now()
        response = dispatch(
            self.sim,
            "tools/call",
            {"name": call["name"], "arguments": tool_args},
        )
        tool_finished = now()
        tool_wall_ms = round((tool_finished - tool_started) * 1000)
        content = response["content"]
        receipt_text = content[0]["text"]
        try:
            receipt = json.loads(receipt_text)
        except ValueError:
            receipt = {"text_error": receipt_text}
        refs = self.history.add_tool_output(call, receipt, content)
        auto_review = receipt.get("auto_review")
        if auto_review and auto_review.get("image_order") != refs:
            raise TrialError("automatic review image order differs from receipt")
        if refs and call["name"] != "recall":
            self.last_observation_at = tool_finished
        self.report(
            {
                "kind": "tool",
                "request_index": request_index,
                "elapsed_ms": round((tool_finished - self.started) * 1000),
                "tool": call["name"],
                "arguments": tool_args,
                "tool_wall_ms": tool_wall_ms,
                "receipt_tool_ms": receipt.get("tool_ms"),
                "capture_ms": receipt.get("capture_ms"),
                "stable_ms": round(self.sim.stable_ms) if refs else 0,
                "trial_elapsed_ms": receipt.get("elapsed_ms"),
                "is_error": bool(response.get("isError")),
                "receipt_error": receipt.get("error"),
                "receipt_text": (
                    receipt_text[:300] if "text_error" in receipt else None
                ),
                "frame": receipt.get("frame"),
                "frame_seq": receipt.get("frame_seq"),
                "image_order": refs,
                "batches": receipt.get("batches"),
                "recalls": receipt.get("recalls"),
                "reason": receipt.get("reason"),
                "goal": receipt.get("goal"),
                "goal_changed": bool(receipt.get("goal_changed")),
                "layout_reset": receipt.get("layout_reset"),
                "auto_review": bool(auto_review),
                "auto_review_order": (
                    auto_review.get("image_order") if auto_review else None
                ),
                "images_received": len(refs),
            }
        )
        if "call_id" not in call and (not refs or receipt.get("goal") != self.goal):
            raise TrialError("initial observation failed or returned the wrong goal")
        if self.sim.worker is None:
            self.finish = "simulator_closed"
            self.error = receipt_text
            return False
        if self.sim.batches >= MAX_BATCHES:
            self.finish = "max_batches"
            return False
        return True

    def loop(self, client):
        # Scene and objective belong to the caller, never to the model.
        if self.sim.worker is None:
            self.run_tool(None, {"name": "reset"}, {"scene": self.args.scene})
        else:
            self.run_tool(None, {"name": "set_goal"}, {"goal": self.goal})
        request_limit = MAX_BATCHES + MAX_RECALLS + 12
        for request_index in range(request_limit):
            if (
                self.sim.first_frame is not None
                and (now() - self.sim.first_frame) * 1000 >= MAX_TRIAL_MS
            ):
                self.finish = "max_trial_ms"
                break
            result = self.request_model(client, request_index)
            if result is None:
                if not self.run_tool(request_index, {"name": "observe"}, {}):
                    break
                continue
            response, calls = result
            if not calls:
                self.final_answer = response_text(response).strip()
                if not self.final_answer:
                    raise TrialError("model returned an empty final answer")
                self.finish = "final_message"
                break
            if len(calls) > 1:
                raise TrialError("parallel function calls are not accepted")
            function_call = calls[0]
            call = {
                "type": "function_call",
                "call_id": function_call["call_id"],
                "name": function_call["name"],
                "arguments": function_call["arguments"],
            }
            try:
                tool_args = json.loads(call["arguments"])
            except ValueError:
                raise TrialError("model returned invalid tool arguments") from None
            if call["name"] not in {tool["name"] for tool in self.tools}:
                raise TrialError("model requested a disabled tool")
            if not self.run_tool(request_index, call, tool_args):
                break
        else:
            self.finish = "request_limit"

    def verify(self):
        if not self.sim.worker:
            return {"captured": False}
        required_seconds = 4 if self.keep_closed else 2
        wait_seconds = 0.0
        if self.last_observation_at is not None:
            wait_seconds = max(
                0.0, required_seconds - (now() - self.last_observation_at)
            )
        verify_started = now()
        try:
            if wait_seconds:
                sleep(wait_seconds)
            wait_ms = round((now() - verify_started) * 1000)
            capture_started = now()
            captured = self.sim.worker.capture_named(str(self.root / "verified.jpg"))
            (self.root / "final_state.json").write_text(
                json.dumps(captured["state"], ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            return {
                "captured": True,
                "path": "verified.jpg",
                "bytes": captured["bytes"],
                "after_last_observation_ms": (
                    round((now() - self.last_observation_at) * 1000)
                    if self.last_observation_at is not None
                    else None
                ),
                "wait_ms": wait_ms,
                "capture_ms": round((now() - capture_started) * 1000),
                "elapsed_ms": round((now() - verify_started) * 1000),
            }
        except Exception as exc:
            return {
                "captured": False,
                "error": _error_text(exc),
                "elapsed_ms": round((now() - verify_started) * 1000),
            }

    def finish_and_summarize(self, *, last=True):
        try:
            try:
                with httpx.Client(
                    timeout=65, follow_redirects=False, trust_env=False
                ) as client:
                    self.loop(client)
            except Exception as exc:
                self.error = _error_text(exc)
            wall_ms = round((now() - self.started) * 1000)
            summary = summarize(
                self.stats, wall_ms, self.sim.batches, self.sim.recalls, self.finish
            )
            verification = self.verify()
            if verification.get("error") and not self.error:
                self.error = "verification failed: " + verification["error"]
        finally:
            close_started = now()
            try:
                if last or self.error or self.finish != "final_message":
                    self.sim.close()
            except Exception as exc:
                self.error = self.error or "browser close failed: " + _error_text(exc)
            close_ms = round((now() - close_started) * 1000)
        end_wall_ms = round((now() - self.started) * 1000)
        if self.final_answer:
            (self.root / "final_answer.txt").write_text(
                self.final_answer, encoding="utf-8"
            )
        summary.update(
            {
                "scene": self.args.scene,
                "goal": self.goal,
                "goal_source": "custom" if self.args.goal is not None else "catalog",
                "keep_closed": self.keep_closed,
                "view": self.sim.view,
                "requested_view": self.args.view,
                "requested_model": self.args.model,
                "requested_effort": self.args.effort,
                "requested_tier": self.args.tier,
                "history_policy": self.args.history,
                "duplex": self.args.duplex,
                "ui_timeout_ms": self.args.ui_timeout,
                "ui_mode": self.args.ui_mode,
                "close_ms": close_ms,
                "end_wall_ms": end_wall_ms,
                "verification": verification,
                "error": self.error,
            }
        )
        (self.root / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(json.dumps({"kind": "run_complete", **summary}, ensure_ascii=False))
        return 0 if not self.error and self.finish == "final_message" else 1


def main(argv=None):
    args = parse_args(argv)
    bridge.require_bridge()
    count = len(args.goal or [None])
    if count > 1:
        args.out_dir.expanduser().mkdir(mode=0o700, parents=True, exist_ok=False)
    sim = None
    try:
        for index in range(count):
            trial = Trial(args, index=index, sim=sim)
            sim = trial.sim
            if trial.finish_and_summarize(last=index + 1 == count):
                return 1
        return 0
    finally:
        if sim and sim.worker:
            sim.close()


if __name__ == "__main__":
    raise SystemExit(main())
