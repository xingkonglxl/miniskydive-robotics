"""Strict, complete desktop requests; never use this matcher on partial speech."""
from __future__ import annotations

import re

from ..types import ActionCommand
from .executor import resolve_app_name

# These names refer to applications, not URLs, arbitrary paths, or in-app controls.
# Keep the allowlist narrower than the executor's free-form alias resolver.
_OPEN_APP = re.compile(
    r"(?:请)?(?:帮我)?(?:打开(?:一下)?|启动|切换到|切到|回到)[ 　]*"
    r"(?P<app>飞书|微信|计算器|浏览器|谷歌浏览器|访达|备忘录|终端|系统设置|日历|邮件|无边记"
    r"|Chrome|Safari|Finder|Lark|Feishu|WeChat|VS ?Code)[。！.!]?",
    re.ASCII | re.IGNORECASE,
)


def match_desktop_shortcut(text: str) -> ActionCommand | None:
    """Return a single canonical macOS app launch, or defer the entire request."""
    match = _OPEN_APP.fullmatch(text.strip(" 　"))
    if not match:
        return None
    app = resolve_app_name(match["app"])
    return ActionCommand(verb="open_app", args={"text": app}, raw=f'open_app "{app}"')


def is_frontmost(app: str) -> bool:
    """Verify a known launch locally. Leave uncertain matches to visual review."""
    try:
        from AppKit import NSWorkspace

        active = NSWorkspace.sharedWorkspace().frontmostApplication()
        if active is None or active.isTerminated() or not active.isActive():
            return False
        bundle = active.bundleURL()
        return bool(bundle and str(bundle.lastPathComponent()).casefold() == f"{app}.app".casefold())
    except Exception:
        return False
