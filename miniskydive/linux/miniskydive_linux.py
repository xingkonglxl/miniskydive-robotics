# Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
"""MiniSkydive Native Linux (X11 / Wayland) Floating Companion, HUD Captions & Virtual Agent Cursor.

Zero Electron / zero heavy Qt dependency — runs on standard Python (`tkinter` + `websockets` + `sounddevice`):
  - Compositor-safe click-through Virtual Agent Cursor & floating HUD caption/ink overlay (works on Ubuntu GNOME
    Wayland/X11, KDE Plasma, XFCE, tiling WMs, and headless Xvfb without opaque-black fullscreen artifacts)
  - Draggable dark floating bar (`LISTENING` / `WORKING` / `PAUSED` / `OFFLINE`, Live Mic, Text bar, `■ Stop`, `⚙`, `✕`)
  - Full `/v1/session` client: 24 kHz PipeWire/PulseAudio/ALSA mic streaming (released immediately when paused),
    change-gated screen streaming, on-demand `media.frame.request` (`fresh_frame`), and `LinuxExecutor` dispatch
  - Supports HTTP VLM, OpenAI Realtime WebSocket API, and Gemini Live WebSocket API configuration out of the box
"""
from __future__ import annotations

import asyncio
import ctypes
import io
import json
import os
import queue
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from skydive_agent.actions.linux_executor import (
    LinuxExecutor,
    capture_linux_screen,
    get_linux_primary_bounds,
)
from skydive_agent.llm.realtime_bridge import ensure_loopback_no_proxy as _ensure_loopback_no_proxy
from skydive_agent.actions.client_safety import (
    ClientTransportMixin,
    DEFAULT_HTTP_PROTOCOL,
    LLM_PROTOCOL_CHOICES,
    NO_PROXY_OPENER as _NO_PROXY_OPENER,
    build_settings_payload,
    desktop_argument_parser,
    llm_settings_scope,
    load_settings,
    load_settings_dialog_state,
    save_settings,
    sync_protocol_defaults,
)
from skydive_agent.api.skydive_session import resample_pcm16
from skydive_agent.audio.mic import enqueue_audio_chunk
from skydive_agent.media_protocol import MEDIA_HEADER, FramePublisher


def _detect_dpi_scale(root: Any) -> float:
    for env_k in ("GDK_SCALE", "QT_SCALE_FACTOR"):
        if val := os.environ.get(env_k, "").strip():
            try:
                f = float(val)
                if 0.75 <= f <= 3.5:
                    return max(1.0, f)
            except ValueError:
                pass
    try:
        fpix = getattr(root, "winfo_fpixels", None)
        if callable(fpix):
            dpi = float(fpix("1i"))
            if dpi > 40.0:
                return max(1.0, min(3.0, dpi / 96.0))
    except Exception:
        pass
    return 1.0


def _linux_settings_path() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".config")
    return base / "miniskydive" / "settings.json"


def _load_saved_linux_settings() -> dict[str, Any]:
    return load_settings(_linux_settings_path())


def _save_linux_settings(data: dict[str, Any]) -> None:
    try:
        save_settings(_linux_settings_path(), data)
    except Exception as exc:
        print(f"[LINUX-SETTINGS] Persist warning: {exc}", flush=True)


def _compute_masked_screen_diff(prev_gray: np.ndarray | None, gray: np.ndarray) -> float:
    if prev_gray is None or prev_gray.shape != gray.shape:
        return 1.0
    h, w = gray.shape
    mask = np.ones((h, w), dtype=bool)
    mask[0, :] = False  # top GNOME/KDE panel clock strip
    mask[max(1, int(h * 0.92)) :, :] = False  # bottom dock/panel
    mask[max(1, int(h * 0.76)) :, int(w * 0.20) : int(w * 0.80)] = False  # floating bar & caption zone
    changed = (np.abs(gray - prev_gray) >= 14) & mask
    return float(np.sum(changed)) / float(max(1, int(np.sum(mask))))


def _set_x11_borderless_managed(xid: int) -> None:
    """Remove titlebar/borders via EWMH/Motif `_MOTIF_WM_HINTS` while keeping WM keyboard focus & IME input on Ubuntu/Linux."""
    if not sys.platform.startswith("linux") or not xid or not os.environ.get("DISPLAY"):
        return
    try:
        x11 = ctypes.cdll.LoadLibrary("libX11.so.6")
        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        x11.XFlush.argtypes = [ctypes.c_void_p]
        x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        x11.XInternAtom.restype = ctypes.c_ulong
        x11.XChangeProperty.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_int,
        ]
        x11.XQueryTree.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)),
            ctypes.POINTER(ctypes.c_uint),
        ]
        x11.XQueryTree.restype = ctypes.c_int
        x11.XFree.argtypes = [ctypes.c_void_p]
        dpy = x11.XOpenDisplay(None)
        if not dpy:
            return
        try:
            atom = x11.XInternAtom(dpy, b"_MOTIF_WM_HINTS", 0)
            if not atom:
                return
            # flags=2 (MWM_HINTS_DECORATIONS), functions=0, decorations=0, input_mode=0, status=0
            hints = (ctypes.c_ulong * 5)(2, 0, 0, 0, 0)
            chain = [int(xid)]
            cur = int(xid)
            for _ in range(4):
                rw = ctypes.c_ulong(0)
                pw = ctypes.c_ulong(0)
                ch = ctypes.POINTER(ctypes.c_ulong)()
                nc = ctypes.c_uint(0)
                if not x11.XQueryTree(dpy, cur, ctypes.byref(rw), ctypes.byref(pw), ctypes.byref(ch), ctypes.byref(nc)):
                    break
                if ch:
                    x11.XFree(ch)
                pval = int(pw.value)
                if not pval or pval == int(rw.value) or pval in chain:
                    break
                chain.append(pval)
                cur = pval
            # PropModeReplace = 0, format = 32, nelements = 5
            for target_xid in chain:
                x11.XChangeProperty(dpy, target_xid, atom, atom, 32, 0, ctypes.byref(hints), 5)
            x11.XFlush(dpy)
        finally:
            x11.XCloseDisplay(dpy)
    except Exception:
        pass


def _try_make_x11_window_click_through(xid: int) -> None:
    """Apply empty XShape input region (`ShapeInput = 2`) on X11 (including outer Tk wrapper window) so overlay widgets never intercept clicks."""
    if not sys.platform.startswith("linux") or not xid or not os.environ.get("DISPLAY"):
        return
    try:
        x11 = ctypes.cdll.LoadLibrary("libX11.so.6")
        xext = ctypes.cdll.LoadLibrary("libXext.so.6")
        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        x11.XFlush.argtypes = [ctypes.c_void_p]
        x11.XQueryTree.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)),
            ctypes.POINTER(ctypes.c_uint),
        ]
        x11.XQueryTree.restype = ctypes.c_int
        x11.XFree.argtypes = [ctypes.c_void_p]
        xext.XShapeCombineRectangles.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
        ]
        dpy = x11.XOpenDisplay(None)
        if dpy:
            try:
                chain = [int(xid)]
                cur = int(xid)
                for _ in range(6):
                    rw = ctypes.c_ulong(0)
                    pw = ctypes.c_ulong(0)
                    ch = ctypes.POINTER(ctypes.c_ulong)()
                    nc = ctypes.c_uint(0)
                    if not x11.XQueryTree(dpy, cur, ctypes.byref(rw), ctypes.byref(pw), ctypes.byref(ch), ctypes.byref(nc)):
                        break
                    if ch:
                        x11.XFree(ch)
                    pval = int(pw.value)
                    if not pval or pval == int(rw.value) or pval in chain:
                        break
                    chain.append(pval)
                    cur = pval
                for target_xid in chain:
                    # destKind=2 (ShapeInput), op=0 (ShapeSet), n_rects=0 -> 100% click-through
                    xext.XShapeCombineRectangles(dpy, target_xid, 2, 0, 0, None, 0, 0, 0)
                x11.XFlush(dpy)
            finally:
                x11.XCloseDisplay(dpy)
    except Exception:
        pass


class MiniSkydiveLinuxClient(ClientTransportMixin):
    _settings_log_prefix = "[LINUX-SETTINGS]"

    def __init__(
        self,
        ws_url: str,
        *,
        max_edge: int = 1280,
        tk_module: Any = None,
        owns_backend: bool = False,
        fresh_backend: bool = False,
        target: str | None = None,
        virtual_cursor: bool = True,
        live: bool = False,
    ) -> None:
        if tk_module is None:
            import tkinter as tk_mod

            self.tk = tk_mod
        else:
            self.tk = tk_module
        self.ws_url = ws_url
        self.max_edge = max_edge
        self.owns_backend = bool(owns_backend)
        self.fresh_backend = bool(fresh_backend)
        self.launch_target = target
        saved = _load_saved_linux_settings()
        self.virtual_cursor_enabled = bool(saved.get("virtual_cursor", virtual_cursor))
        self.ui_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.out_queue: asyncio.Queue[tuple[str, Any]] | None = None
        self.net_loop: asyncio.AbstractEventLoop | None = None
        self._live_state_event: asyncio.Event | None = None
        self.stop_flag = threading.Event()

        self.live_on = True
        self.drive_consent = bool(live)
        self.task_active = False
        self.status_label = "Connecting"
        self.executor = LinuxExecutor(coord_space="pixel")

        self.origin_x, self.origin_y, self.screen_w, self.screen_h = get_linux_primary_bounds()
        self.root = self.tk.Tk()
        self.root.title("MiniSkydive")
        # IMPORTANT on Ubuntu/GNOME/KDE/Wayland: NEVER use `overrideredirect(True)` on the interactive Floating Bar!
        # Window managers deny keyboard focus & IME input to `overrideredirect` windows, making the text box un-typeable.
        # Instead keep `self.root` WM-managed and strip borders via `_MOTIF_WM_HINTS` (decorations=0) + `-topmost`.
        self.root.attributes("-topmost", True)
        if callable(getattr(self.root, "resizable", None)):
            self.root.resizable(False, False)
        self.root.configure(bg="#111622")
        self.dpi_scale = _detect_dpi_scale(self.root)

        self._drag_origin = (0, 0)
        self._build_floating_bar()
        self._layout_floating_bar()
        self.root.update_idletasks()
        if self.root.winfo_id():
            _set_x11_borderless_managed(int(self.root.winfo_id()))
            if callable(getattr(self.root, "after", None)):
                self.root.after(120, lambda: _set_x11_borderless_managed(int(self.root.winfo_id())))
        self._build_hud_overlays()

        self._caption_expiry: float = 0.0
        self._cursor_expiry: float = 0.0
        self._cursor_pos: tuple[float, float] = (self.screen_w * 0.5, self.screen_h * 0.5)
        self._cursor_target: tuple[float, float] = self._cursor_pos
        self._cursor_visible: bool = False

    def _sp(self, px: int) -> int:
        return max(1, int(round(px * self.dpi_scale)))

    def _layout_floating_bar(self) -> None:
        self.root.update_idletasks()
        req_w = int(getattr(self.bar_frame, "winfo_reqwidth", lambda: 0)() or 0)
        req_h = int(getattr(self.bar_frame, "winfo_reqheight", lambda: 0)() or 0)
        max_w = max(360, self.screen_w - self._sp(32))
        bar_w = min(max_w, max(self._sp(660), req_w + self._sp(180)))
        bar_h = max(self._sp(54), req_h + self._sp(8))
        bx = self.origin_x + max(16, (self.screen_w - bar_w) // 2)
        by = self.origin_y + max(32, self.screen_h - bar_h - self._sp(64))
        self.root.geometry(f"{bar_w}x{bar_h}+{bx}+{by}")

    def _build_floating_bar(self) -> None:
        tk = self.tk
        sp = self._sp
        bar = tk.Frame(self.root, bg="#111622", highlightthickness=1, highlightbackground="#2A3548")
        bar.pack(fill="both", expand=True)
        bar.bind("<ButtonPress-1>", self._on_drag_start)
        bar.bind("<B1-Motion>", self._on_drag_move)
        self.bar_frame = bar

        self.dot_lbl = tk.Label(bar, text="●", fg="#34D399", bg="#111622", font=("Sans", 12, "bold"))
        self.dot_lbl.pack(side="left", padx=(sp(12), sp(4)))
        self.dot_lbl.bind("<ButtonPress-1>", self._on_drag_start)
        self.dot_lbl.bind("<B1-Motion>", self._on_drag_move)

        self._build_status_labels(bar, "Sans")

        # Outside-in right-pack order: [● LISTENING] [entry] [■ Stop] [🎙 Mic ON] [⚙] [✕]
        self.clear_btn = tk.Button(
            bar,
            text="✕",
            command=self._quit_app,
            bg="#1E293B",
            fg="#FDA4AF",
            activebackground="#334155",
            relief="flat",
            font=("Sans", 9, "bold"),
            padx=sp(8),
        )
        self.clear_btn.pack(side="right", padx=(sp(4), sp(12)), pady=sp(9))

        self.settings_btn = tk.Button(
            bar,
            text="⚙",
            command=self._open_settings_dialog,
            bg="#1E293B",
            fg="#E2E8F0",
            activebackground="#334155",
            relief="flat",
            font=("Sans", 10),
            padx=sp(8),
        )
        self.settings_btn.pack(side="right", padx=(sp(4), sp(2)), pady=sp(9))

        self.mic_btn = tk.Button(
            bar,
            text="● Mic ON",
            command=self._toggle_mic,
            bg="#1D4ED8",
            fg="#FFFFFF",
            activebackground="#2563EB",
            relief="flat",
            font=("Sans", 9, "bold"),
            padx=sp(9),
        )
        self.mic_btn.pack(side="right", padx=(sp(6), sp(2)), pady=sp(9))

        self.stop_btn = tk.Button(
            bar,
            text="■ Stop",
            command=self._on_stop_clicked,
            bg="#EF4444",
            fg="#FFFFFF",
            activebackground="#DC2626",
            relief="flat",
            font=("Sans", 9, "bold"),
            padx=sp(8),
        )

        self.entry = tk.Entry(
            bar,
            bg="#1B2335",
            fg="#F8FAFC",
            insertbackground="#38BDF8",
            relief="flat",
            font=("Sans", 10),
        )
        self.entry.pack(side="left", fill="x", expand=True, padx=sp(6), pady=sp(10), ipady=sp(4))
        self.entry.bind("<Button-1>", self._focus_entry)
        self._bind_entry_shortcuts(self.entry)
        self.entry.bind("<Return>", self._on_submit_text)
        self.entry.bind("<Escape>", lambda _e: self._on_stop_clicked())

    @staticmethod
    def _bind_entry_shortcuts(ent: Any) -> None:
        """Bind standard Ctrl+A (Select All) & Ctrl+V (CLIPBOARD paste) on Linux Tkinter Entry widgets."""
        def _select_all(_e: Any = None) -> str:
            if callable(getattr(ent, "select_range", None)):
                ent.select_range(0, "end")
            if callable(getattr(ent, "icursor", None)):
                ent.icursor("end")
            return "break"

        def _paste_clip(_e: Any = None) -> str:
            try:
                txt = ent.clipboard_get()
            except Exception:
                return "break"
            if txt:
                try:
                    ent.delete("sel.first", "sel.last")
                except Exception:
                    pass
                ent.insert("insert", txt)
            return "break"

        ent.bind("<Control-a>", _select_all)
        ent.bind("<Control-A>", _select_all)
        ent.bind("<Control-v>", _paste_clip)
        ent.bind("<Control-V>", _paste_clip)

    def _focus_entry(self, _event: Any = None) -> None:
        if callable(getattr(self.root, "focus_force", None)):
            try:
                self.root.focus_force()
            except Exception:
                pass
        if callable(getattr(self.entry, "focus_set", None)):
            try:
                self.entry.focus_set()
            except Exception:
                pass

    def _build_hud_overlays(self) -> None:
        """Build compositor-independent floating Caption Platter and Virtual Agent Cursor windows."""
        tk = self.tk
        sp = self._sp

        # 1. Floating Caption Platter (above Floating Bar)
        cap_win = tk.Toplevel(self.root)
        cap_win.overrideredirect(True)
        cap_win.attributes("-topmost", True)
        cap_win.configure(bg="#0F172A", highlightthickness=1, highlightbackground="#38BDF8")
        self.caption_lbl = tk.Label(
            cap_win,
            text="",
            fg="#F8FAFC",
            bg="#0F172A",
            font=("Sans", 11, "bold"),
            wraplength=min(sp(720), max(300, self.screen_w - sp(120))),
            justify="center",
            padx=sp(18),
            pady=sp(10),
        )
        self.caption_lbl.pack()
        cap_win.update_idletasks()
        _try_make_x11_window_click_through(cap_win.winfo_id())
        if callable(getattr(cap_win, "withdraw", None)):
            cap_win.withdraw()
        self.caption_win = cap_win

        # 2. Virtual Agent Cursor badge (offset +6,+6 from click point & XShape click-through on X11)
        cur_win = tk.Toplevel(self.root)
        cur_win.overrideredirect(True)
        cur_win.attributes("-topmost", True)
        cur_win.configure(bg="#0284C7", highlightthickness=1, highlightbackground="#38BDF8")
        self.cursor_lbl = tk.Label(
            cur_win,
            text="↖ AI",
            fg="#FFFFFF",
            bg="#0284C7",
            font=("Sans", 8, "bold"),
            padx=sp(5),
            pady=sp(2),
        )
        self.cursor_lbl.pack()
        cur_win.update_idletasks()
        _try_make_x11_window_click_through(cur_win.winfo_id())
        if callable(getattr(cur_win, "withdraw", None)):
            cur_win.withdraw()
        self.cursor_win = cur_win

    def _on_drag_start(self, event: Any) -> None:
        self._drag_origin = (event.x_root - self.root.winfo_x(), event.y_root - self.root.winfo_y())

    def _on_drag_move(self, event: Any) -> None:
        nx = event.x_root - self._drag_origin[0]
        ny = event.y_root - self._drag_origin[1]
        self.root.geometry(f"+{nx}+{ny}")

    def _on_stop_clicked(self) -> None:
        self._hide_caption()
        self._post_net("json", {"type": "computer.input.nack", "data": {"scope": "user"}})

    def _wake_live_event(self) -> None:
        ev = self._live_state_event
        loop = self.net_loop
        if ev is not None and loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(ev.set)
            except Exception:
                pass

    def _apply_status_badge(self, lbl: str) -> None:
        self.status_label = lbl
        self.state_lbl.configure(text=lbl.upper()[:12])
        low = lbl.lower()
        is_work = low in ("working", "action", "thinking", "planning", "search", "tool")
        if is_work:
            dot_col = "#38BDF8"
        elif low in ("offline", "reconnecting"):
            dot_col = "#EF4444"
        elif low in ("paused", "idle"):
            dot_col = "#94A3B8"
        else:
            dot_col = "#34D399"
        self.dot_lbl.configure(fg=dot_col)
        if is_work and not self.task_active:
            self.task_active = True
            self.stop_btn.pack(side="right", before=self.entry, padx=(self._sp(4), self._sp(2)), pady=self._sp(9))
        elif not is_work and self.task_active:
            self.task_active = False
            self.stop_btn.pack_forget()

    def _apply_live_state(self, on: bool, *, status_hint: str | None = None) -> None:
        self.live_on = bool(on)
        self.mic_btn.configure(
            text="● Mic ON" if self.live_on else "○ Mic OFF",
            bg="#1D4ED8" if self.live_on else "#334155",
        )
        if status_hint and not self.task_active:
            self._apply_status_badge(status_hint)
        self._wake_live_event()

    def _toggle_mic(self) -> None:
        new_on = not self.live_on
        self._apply_live_state(new_on, status_hint="Listening" if new_on else "Paused")
        self._post_net("json", {"type": "live.start" if new_on else "live.stop", "data": {}})

    def _quit_app(self) -> None:
        self.stop_flag.set()
        self._wake_live_event()
        self._request_owned_backend_shutdown()
        self.root.destroy()

    def _show_caption(self, text: str, ttl_ms: int = 6500) -> None:
        clean = text.strip()
        if not clean:
            self._hide_caption()
            return
        self.caption_lbl.configure(text=clean)
        self.caption_win.update_idletasks()
        cw = max(180, int(getattr(self.caption_win, "winfo_reqwidth", lambda: 280)() or 280))
        ch = max(36, int(getattr(self.caption_win, "winfo_reqheight", lambda: 44)() or 44))
        cx = self.origin_x + max(16, (self.screen_w - cw) // 2)
        cy = self.origin_y + max(24, self.screen_h - ch - self._sp(136))
        self.caption_win.geometry(f"{cw}x{ch}+{cx}+{cy}")
        if callable(getattr(self.caption_win, "deiconify", None)):
            self.caption_win.deiconify()
        if self.caption_win.winfo_id():
            _try_make_x11_window_click_through(int(self.caption_win.winfo_id()))
        self._caption_expiry = time.monotonic() + max(2.0, min(20.0, ttl_ms / 1000.0))

    def _hide_caption(self) -> None:
        self._caption_expiry = 0.0
        if callable(getattr(self.caption_win, "withdraw", None)):
            self.caption_win.withdraw()

    def _move_virtual_cursor(self, px: int, py: int, verb: str = "move") -> None:
        if not self.virtual_cursor_enabled:
            return
        tx = float(max(0, min(self.screen_w - 1, int(px))))
        ty = float(max(0, min(self.screen_h - 1, int(py))))
        self._cursor_target = (tx, ty)
        badge_txt = "↖ AI ●" if verb in ("click", "double_click", "right_click", "drag") else "↖ AI"
        badge_bg = "#0EA5E9" if verb in ("click", "double_click", "right_click") else "#0284C7"
        self.cursor_lbl.configure(text=badge_txt, bg=badge_bg)
        self.cursor_win.configure(bg=badge_bg)
        self._cursor_expiry = time.monotonic() + 3.5
        if not self._cursor_visible:
            self._cursor_visible = True
            if callable(getattr(self.cursor_win, "deiconify", None)):
                self.cursor_win.deiconify()
            if self.cursor_win.winfo_id():
                _try_make_x11_window_click_through(int(self.cursor_win.winfo_id()))
        self._render_virtual_cursor_step()

    def _render_virtual_cursor_step(self) -> None:
        if not self._cursor_visible:
            return
        cx, cy = self._cursor_pos
        tx, ty = self._cursor_target
        nx = cx + (tx - cx) * 0.42
        ny = cy + (ty - cy) * 0.42
        if abs(tx - nx) < 1.0 and abs(ty - ny) < 1.0:
            nx, ny = tx, ty
        self._cursor_pos = (nx, ny)
        # Offset by (+6, +6) so the badge never covers the exact pixel under the pointer
        gx = self.origin_x + int(round(nx)) + 6
        gy = self.origin_y + int(round(ny)) + 6
        self.cursor_win.geometry(f"+{gx}+{gy}")

    def _open_settings_dialog(self) -> None:
        tk = self.tk
        sp = self._sp
        http_base = self._http_base()
        cfg_data, dev_data, backend_reachable = load_settings_dialog_state(
            http_base,
            saved_loader=_load_saved_linux_settings,
            default_target="linux",
            opener=_NO_PROXY_OPENER,
        )

        win = tk.Toplevel(self.root)
        win.title("MiniSkydive Settings (Linux)")
        win.configure(bg="#111622")
        win.attributes("-topmost", True)

        def add_field(label_txt: str, initial: str, *, secret: bool = False) -> Any:
            tk.Label(win, text=label_txt, fg="#94A3B8", bg="#111622", font=("Sans", 9, "bold"), anchor="w").pack(fill="x", padx=sp(18), pady=(sp(10), sp(2)))
            ent = tk.Entry(win, bg="#1B2335", fg="#F8FAFC", insertbackground="#38BDF8", relief="flat", font=("Sans", 10), show="•" if secret else "")
            ent.pack(fill="x", padx=sp(18), ipady=sp(4))
            self._bind_entry_shortcuts(ent)
            if initial:
                ent.insert(0, initial)
            return ent

        llm_sec = cfg_data.get("llm") or {}
        asr_sec = cfg_data.get("asr") or {}
        dialect_var = tk.StringVar(value=str(llm_sec.get("dialect") or "deepseek"))
        tk.Label(win, text="Protocol / API Mode", fg="#94A3B8", bg="#111622", font=("Sans", 9, "bold"), anchor="w").pack(fill="x", padx=sp(18), pady=(sp(10), sp(2)))
        dial_row = tk.Frame(win, bg="#111622")
        dial_row.pack(fill="x", padx=sp(18))

        def _on_dialect_selected() -> None:
            sync_protocol_defaults(dialect_var.get(), (url_e, mod_e))

        for label, dialect in LLM_PROTOCOL_CHOICES:
            tk.Radiobutton(
                dial_row, text=label, variable=dialect_var, value=dialect, command=_on_dialect_selected,
                bg="#111622", fg="#F8FAFC", selectcolor="#1E293B",
            ).pack(side="left", padx=(0, sp(10)))

        initial_llm_url = str(llm_sec.get("base_url") or cfg_data.get("url") or DEFAULT_HTTP_PROTOCOL[0])
        initial_llm_model = str(llm_sec.get("model") or cfg_data.get("model") or "")
        initial_llm_scope = llm_settings_scope(dialect_var.get(), initial_llm_url, initial_llm_model)
        url_e = add_field("API Base URL / Realtime WS URL", initial_llm_url)
        mod_e = add_field("Model ID (e.g. VLM, gpt-4o-realtime-preview, gemini-2.0-flash-live)", initial_llm_model)
        key_e = add_field("API Key (blank: keep for same service)", "", secret=True)

        asr_mode_var = tk.StringVar(value=str(asr_sec.get("mode") or "local"))
        tk.Label(win, text="Speech Recognition (ASR)", fg="#94A3B8", bg="#111622", font=("Sans", 9, "bold"), anchor="w").pack(fill="x", padx=sp(18), pady=(sp(10), sp(2)))
        asr_row = tk.Frame(win, bg="#111622")
        asr_row.pack(fill="x", padx=sp(18))
        tk.Radiobutton(asr_row, text="Local SenseVoice", variable=asr_mode_var, value="local", bg="#111622", fg="#F8FAFC", selectcolor="#1E293B").pack(side="left")
        tk.Radiobutton(asr_row, text="Remote ASR API", variable=asr_mode_var, value="http", bg="#111622", fg="#F8FAFC", selectcolor="#1E293B").pack(side="left", padx=12)
        initial_asr_endpoint = str(asr_sec.get("endpoint") or "")
        asr_key_e = add_field("Remote ASR API Key (optional)", "", secret=True)
        asr_endpoint_e = add_field("Remote ASR Endpoint", initial_asr_endpoint)

        tgt_var = tk.StringVar(value="android" if dev_data.get("configured_target") == "android" else "linux")
        tk.Label(win, text="Control Target & Virtual Cursor", fg="#94A3B8", bg="#111622", font=("Sans", 9, "bold"), anchor="w").pack(fill="x", padx=sp(18), pady=(sp(10), sp(2)))
        tgt_row = tk.Frame(win, bg="#111622")
        tgt_row.pack(fill="x", padx=sp(18))
        tk.Radiobutton(tgt_row, text="■ Linux Desktop", variable=tgt_var, value="linux", bg="#111622", fg="#F8FAFC", selectcolor="#1E293B").pack(side="left")
        tk.Radiobutton(tgt_row, text="◆ Android Phone (ADB)", variable=tgt_var, value="android", bg="#111622", fg="#F8FAFC", selectcolor="#1E293B").pack(side="left", padx=12)

        vcur_var = tk.StringVar(value="1" if self.virtual_cursor_enabled else "0")
        vcur_row = tk.Frame(win, bg="#111622")
        vcur_row.pack(fill="x", padx=sp(18), pady=(sp(6), 0))
        tk.Radiobutton(vcur_row, text="↖ Virtual AI Cursor ON", variable=vcur_var, value="1", bg="#111622", fg="#38BDF8", selectcolor="#1E293B").pack(side="left")
        tk.Radiobutton(vcur_row, text="Virtual Cursor OFF", variable=vcur_var, value="0", bg="#111622", fg="#94A3B8", selectcolor="#1E293B").pack(side="left", padx=12)

        status_notice_lbl = tk.Label(
            win,
            text="" if backend_reachable else f"⚠ Local runtime is offline ({http_base}). Settings will be saved locally.",
            fg="#FCA5A5",
            bg="#111622",
            font=("Sans", 8, "bold"),
            anchor="w",
            justify="left",
            wraplength=sp(460),
        )
        status_notice_lbl.pack(fill="x", padx=sp(18), pady=(sp(8), 0))

        btn_row = tk.Frame(win, bg="#111622")
        btn_row.pack(fill="x", padx=sp(18), pady=sp(14))

        def save_all() -> None:
            virtual_cursor = vcur_var.get() == "1"
            payload, error = build_settings_payload(
                dialect=dialect_var.get(),
                url=url_e.get(),
                model=mod_e.get(),
                virtual_cursor=virtual_cursor,
                asr_mode=asr_mode_var.get(),
                api_key=key_e.get(),
                asr_key=asr_key_e.get(),
                asr_endpoint=asr_endpoint_e.get(),
                initial_llm_scope=initial_llm_scope,
            )
            if payload is None:
                status_notice_lbl.configure(text=error or "Settings could not be saved.")
                return
            self.virtual_cursor_enabled = virtual_cursor
            if not self.virtual_cursor_enabled and self._cursor_visible:
                self._cursor_visible = False
                if callable(getattr(self.cursor_win, "withdraw", None)):
                    self.cursor_win.withdraw()
            _save_linux_settings({**payload, "device_target": tgt_var.get()})
            ok, err_msg = self._push_settings_to_backend(payload, tgt_var.get())
            if ok:
                win.destroy()
            else:
                status_notice_lbl.configure(text=f"⚠ {err_msg}")

        tk.Button(btn_row, text="Open Web Mirror", command=lambda: webbrowser.open(f"{http_base}/console"), bg="#1E293B", fg="#E2E8F0", relief="flat", padx=sp(10), pady=sp(5)).pack(side="left")
        tk.Button(btn_row, text="Save & Apply", command=save_all, bg="#0284C7", fg="#FFFFFF", relief="flat", font=("Sans", 9, "bold"), padx=sp(14), pady=sp(5)).pack(side="right")
        tk.Button(btn_row, text="Close", command=win.destroy, bg="#1E293B", fg="#CBD5E1", relief="flat", padx=sp(10), pady=sp(5)).pack(side="right", padx=(0, sp(8)))

        win.update_idletasks()
        req_w = int(getattr(win, "winfo_reqwidth", lambda: 0)() or 0)
        req_h = int(getattr(win, "winfo_reqheight", lambda: 0)() or 0)
        dlg_w = min(max(400, self.screen_w - sp(40)), max(sp(540), req_w + sp(24)))
        dlg_h = min(max(400, self.screen_h - sp(40)), max(sp(480), req_h + sp(20)))
        dx = self.origin_x + max(20, (self.screen_w - dlg_w) // 2)
        dy = self.origin_y + max(20, (self.screen_h - dlg_h) // 2)
        win.geometry(f"{dlg_w}x{dlg_h}+{dx}+{dy}")
        if callable(getattr(win, "lift", None)):
            win.lift()

    def _ui_tick(self) -> None:
        now = time.monotonic()
        while True:
            try:
                kind, payload = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            if kind == "status":
                self._apply_status_badge(str(payload))
            elif kind == "mode":
                self.mode_lbl.configure(text=payload)
            elif kind == "live_state":
                if isinstance(payload, dict):
                    self._apply_live_state(bool(payload.get("on", False)), status_hint=payload.get("status_hint"))
                else:
                    self._apply_live_state(bool(payload), status_hint="Listening" if payload else "Paused")
            elif kind == "say":
                self._show_caption(str(payload), 7000)
            elif kind == "ink":
                shape = str(payload.get("shape", "")).lower()
                if shape == "clear":
                    self._hide_caption()
                elif shape in ("caption", "label"):
                    txt = str((payload.get("params") or {}).get("text", "")).strip()
                    if txt:
                        self._show_caption(txt, int(payload.get("ttl_ms") or 7000))
            elif kind == "cursor":
                self._move_virtual_cursor(int(payload[0]), int(payload[1]), str(payload[2]))

        if self._caption_expiry > 0 and now >= self._caption_expiry:
            self._hide_caption()

        if self._cursor_visible:
            if now >= self._cursor_expiry:
                self._cursor_visible = False
                if callable(getattr(self.cursor_win, "withdraw", None)):
                    self.cursor_win.withdraw()
            else:
                self._render_virtual_cursor_step()

        if not self.stop_flag.is_set():
            self.root.after(35, self._ui_tick)

    def _settings_path(self) -> Path:
        return _linux_settings_path()

    async def _network_main(self) -> None:
        import websockets

        _ensure_loopback_no_proxy()
        self.net_loop = asyncio.get_running_loop()
        self._live_state_event = asyncio.Event()
        t0 = time.monotonic()

        while not self.stop_flag.is_set():
            try:
                await asyncio.to_thread(self._hydrate_saved_settings_to_backend)
                async with websockets.connect(self.ws_url, max_size=24 * 1024 * 1024) as ws:
                    self.ui_queue.put(("status", "Listening" if self.live_on else "Paused"))
                    await ws.send(
                        json.dumps(
                            {
                                "type": "session.create",
                                "id": "linux_init",
                                "ts": 0.0,
                                "data": {
                                    "client": "MiniSkydive-Linux/0.1",
                                    "mode": "drive" if self.drive_consent else "dry-run",
                                    "modes": ["drive", "dry-run"],
                                    "drive_consent": self.drive_consent,
                                    "live": bool(self.live_on),
                                    "capabilities": ["fresh_frame", "virtual_cursor"],
                                    "displays": [
                                        {
                                            "id": 1,
                                            "width_pt": self.screen_w,
                                            "height_pt": self.screen_h,
                                            "scale": 1.0,
                                            "origin": [self.origin_x, self.origin_y],
                                        }
                                    ],
                                },
                            }
                        )
                    )
                    if self.live_on:
                        await ws.send(json.dumps({"type": "live.start", "id": "linux_live", "ts": 0.0, "data": {}}))
                    else:
                        await ws.send(json.dumps({"type": "live.stop", "id": "linux_live_stop", "ts": 0.0, "data": {}}))

                    frames = FramePublisher(ws, t0)
                    out_queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
                    self.out_queue = out_queue

                    async def sender_loop() -> None:
                        while not self.stop_flag.is_set():
                            kind, payload = await out_queue.get()
                            if kind == "json":
                                await ws.send(json.dumps(payload))
                            elif kind == "bytes":
                                await ws.send(payload)

                    async def screen_loop() -> None:
                        prev_gray: np.ndarray | None = None
                        last_emit = 0.0
                        while not self.stop_flag.is_set():
                            if not self.live_on and frames.latest is not None:
                                prev_gray = None
                                assert self._live_state_event is not None
                                self._live_state_event.clear()
                                if not self.live_on and not self.stop_flag.is_set():
                                    try:
                                        await asyncio.wait_for(self._live_state_event.wait(), timeout=0.5)
                                    except TimeoutError:
                                        pass
                                continue
                            await asyncio.sleep(0.26)
                            try:
                                frame = await asyncio.to_thread(
                                    capture_linux_screen,
                                    max_edge=self.max_edge,
                                    jpeg_quality=58,
                                    seq=0,
                                )
                            except Exception:
                                continue
                            with Image.open(io.BytesIO(frame.jpeg_bytes)) as im:
                                gray = np.asarray(im.convert("L").resize((64, 36)), dtype=np.int16)
                            now = time.monotonic()
                            if not self.live_on:
                                ratio = 0.0
                            else:
                                ratio = _compute_masked_screen_diff(prev_gray, gray)
                                if prev_gray is not None and ratio < 0.005 and (now - last_emit) < 2.0:
                                    continue
                            prev_gray = gray
                            last_emit = now
                            await frames.publish(
                                frame,
                                "media.frame.meta",
                                display=1,
                                width=frame.width,
                                height=frame.height,
                                change_ratio=round(ratio, 4),
                            )

                    async def mic_loop() -> None:
                        try:
                            import sounddevice as sd
                        except ImportError:
                            return
                        loop = asyncio.get_running_loop()
                        aud_seq = 0
                        candidate_rates: list[int] = [24000]
                        try:
                            dev_info = sd.query_devices(kind="input")
                            if isinstance(dev_info, dict) and dev_info.get("default_samplerate"):
                                dr = int(round(float(dev_info["default_samplerate"])))
                                if dr > 0 and dr not in candidate_rates:
                                    candidate_rates.append(dr)
                        except Exception:
                            pass
                        for r_fb in (48000, 44100, 16000):
                            if r_fb not in candidate_rates:
                                candidate_rates.append(r_fb)

                        warned = False
                        while not self.stop_flag.is_set():
                            if not self.live_on:
                                assert self._live_state_event is not None
                                self._live_state_event.clear()
                                if not self.live_on and not self.stop_flag.is_set():
                                    try:
                                        await asyncio.wait_for(self._live_state_event.wait(), timeout=0.5)
                                    except TimeoutError:
                                        pass
                                continue

                            audio_q: asyncio.Queue[bytes] = asyncio.Queue(maxsize=48)

                            def cb(indata: Any, _frames: int, _time_info: Any, _status: Any) -> None:
                                if self.live_on and not self.stop_flag.is_set():
                                    try:
                                        loop.call_soon_threadsafe(enqueue_audio_chunk, audio_q, bytes(indata))
                                    except Exception:
                                        pass

                            opened_rate: int | None = None
                            last_exc: Exception | None = None
                            for rate_try in candidate_rates:
                                if not self.live_on or self.stop_flag.is_set():
                                    break
                                try:
                                    blk = max(256, int(round(rate_try * 0.04)))
                                    with sd.RawInputStream(samplerate=rate_try, blocksize=blk, channels=1, dtype="int16", callback=cb):
                                        opened_rate = rate_try
                                        warned = False
                                        while self.live_on and not self.stop_flag.is_set():
                                            try:
                                                pcm = await asyncio.wait_for(audio_q.get(), timeout=0.12)
                                            except TimeoutError:
                                                continue
                                            if not self.live_on:
                                                break
                                            if opened_rate != 24000:
                                                pcm = resample_pcm16(pcm, opened_rate, 24000)
                                            aud_seq += 1
                                            await ws.send(MEDIA_HEADER.pack(2, time.monotonic() - t0, aud_seq) + pcm)
                                    break
                                except asyncio.CancelledError:
                                    raise
                                except Exception as exc:
                                    last_exc = exc
                            if opened_rate is None and self.live_on and not self.stop_flag.is_set():
                                if not warned:
                                    warned = True
                                    print(f"[LINUX-AUDIO] Microphone stream unavailable: {last_exc}", flush=True)
                                await asyncio.sleep(2.0)

                    tasks = [
                        asyncio.create_task(sender_loop()),
                        asyncio.create_task(screen_loop()),
                        asyncio.create_task(mic_loop()),
                    ]
                    try:
                        async for raw in ws:
                            if not isinstance(raw, str):
                                continue
                            msg = json.loads(raw)
                            etype = msg.get("type", "")
                            d = msg.get("data") or {}
                            if etype == "session.created":
                                self._set_session(d)
                            elif etype == "live.state":
                                on_val = bool(d.get("on", False))
                                self.live_on = on_val
                                if self._live_state_event is not None:
                                    self._live_state_event.set()
                                self.ui_queue.put(("live_state", {"on": on_val, "status_hint": "Listening" if on_val else "Paused"}))
                            elif etype == "computer.label.updated":
                                lbl = d.get("detail") or d.get("label") or ("Listening" if self.live_on else "Paused")
                                if not self.live_on and str(lbl).lower() in ("idle", "listening"):
                                    lbl = "Paused"
                                self.ui_queue.put(("status", lbl))
                            elif etype == "live.activity":
                                if d.get("active"):
                                    self.ui_queue.put(("status", "Hearing"))
                            elif etype == "live.transcript":
                                t_txt = str(d.get("text") or "").strip()
                                if t_txt:
                                    self.ui_queue.put(("say", f"🎙 {t_txt}"))
                            elif etype == "ink.draw":
                                self.ui_queue.put(("ink", d))
                            elif etype == "say":
                                self.ui_queue.put(("say", d.get("text", "")))
                            elif etype == "cursor.move":
                                nx_val = d.get("nx")
                                ny_val = d.get("ny")
                                if isinstance(nx_val, (int, float)) and isinstance(ny_val, (int, float)):
                                    cx = int(float(nx_val) * self.screen_w)
                                    cy = int(float(ny_val) * self.screen_h)
                                    self.ui_queue.put(("cursor", (cx, cy, str(d.get("verb") or "move"))))
                            elif etype == "error":
                                err_msg = str(d.get("message") or "").strip()
                                if err_msg:
                                    self.ui_queue.put(("say", err_msg[:180]))
                            elif etype == "media.frame.request":
                                req_id = d.get("request_id", "")
                                try:
                                    fresh = await asyncio.to_thread(
                                        capture_linux_screen,
                                        max_edge=self.max_edge,
                                        jpeg_quality=58,
                                        seq=0,
                                    )
                                    await frames.publish(
                                        fresh, "media.frame.result", request_id=req_id, ok=True
                                    )
                                except Exception:
                                    await ws.send(
                                        json.dumps({"type": "media.frame.result", "data": {"request_id": req_id, "ok": False}})
                                    )
                            elif etype == "computer.commands":
                                results = []
                                for item in d.get("cmds") or []:
                                    results.append(await self._handle_computer_command(item, frames.latest))
                                await ws.send(json.dumps({"type": "computer.command.results", "data": {"results": results}}))
                    finally:
                        self.out_queue = None
                        self._set_session(None)
                        for t in tasks:
                            t.cancel()
                        await asyncio.gather(*tasks, return_exceptions=True)
            except Exception:
                pass
            if not self.stop_flag.is_set():
                self.ui_queue.put(("status", "Reconnecting"))
                await asyncio.sleep(1.5)

    def run(self) -> None:
        net_thread = threading.Thread(target=lambda: asyncio.run(self._network_main()), daemon=True)
        net_thread.start()
        self.root.after(35, self._ui_tick)
        self.root.mainloop()
        self.stop_flag.set()


class _HeadlessLinuxTkStub:
    """Minimal UI stub when `python3-tk` is absent on headless Linux servers (falls back to Web Console)."""

    class _Widget:
        def __init__(self, *_a: Any, **_kw: Any) -> None:
            self._text = str(_kw.get("text", ""))
            self.config_kwargs: dict[str, Any] = dict(_kw)

        def pack(self, *_a: Any, **_kw: Any) -> None: pass
        def pack_forget(self) -> None: pass
        def bind(self, *_a: Any, **_kw: Any) -> None: pass
        def configure(self, **_kw: Any) -> None:
            self.config_kwargs.update(_kw)
            if "text" in _kw:
                self._text = str(_kw["text"])
        def title(self, *_a: Any) -> None: pass
        def overrideredirect(self, *_a: Any) -> None: pass
        def attributes(self, *_a: Any) -> None: pass
        def geometry(self, g: str = "") -> None:
            self.config_kwargs["geometry"] = g
        def update_idletasks(self) -> None: pass
        def withdraw(self) -> None:
            self.config_kwargs["visible"] = False
        def deiconify(self) -> None:
            self.config_kwargs["visible"] = True
        def winfo_id(self) -> int: return 0
        def winfo_x(self) -> int: return 0
        def winfo_y(self) -> int: return 0
        def insert(self, *_a: Any) -> None:
            if len(_a) >= 2:
                self._text = str(_a[1])
        def get(self) -> str: return self._text
        def delete(self, *_a: Any) -> None: self._text = ""

    class StringVar:
        def __init__(self, value: str = "") -> None: self._v = value
        def get(self) -> str: return self._v
        def set(self, v: str) -> None: self._v = v

    class Tk(_Widget):
        def __init__(self) -> None:
            super().__init__()
            self._stopped = False

        def after(self, ms: int, fn: Any) -> None:
            if not self._stopped:
                t = threading.Timer(ms / 1000.0, fn)
                t.daemon = True
                t.start()

        def mainloop(self) -> None:
            while not self._stopped:
                time.sleep(0.2)

        def destroy(self) -> None:
            self._stopped = True

    Toplevel = Frame = Label = Entry = Button = Radiobutton = Canvas = _Widget


def _load_tk_or_fallback(http_console_url: str) -> Any:
    try:
        import tkinter as tk

        return tk, False
    except Exception as exc:
        print(f"[LINUX-UI] tkinter unavailable ({exc}); opening Web Console at {http_console_url}", flush=True)
        try:
            webbrowser.open(http_console_url)
        except Exception:
            pass
        return _HeadlessLinuxTkStub, True


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    ap = desktop_argument_parser("Linux")
    ap.add_argument("--no-virtual-cursor", action="store_true")
    args = ap.parse_args()
    http_console = args.url.replace("wss://", "https://").replace("ws://", "http://").split("/v1/")[0] + "/console"
    tk_mod, _ = _load_tk_or_fallback(http_console)
    MiniSkydiveLinuxClient(
        args.url,
        max_edge=args.max_edge,
        tk_module=tk_mod,
        owns_backend=args.owns_backend,
        fresh_backend=args.fresh_backend,
        target=args.target,
        virtual_cursor=not args.no_virtual_cursor,
        live=args.live,
    ).run()


if __name__ == "__main__":
    main()
