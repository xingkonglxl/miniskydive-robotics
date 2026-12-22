import pytest

from skydive_agent.actions.desktop_shortcuts import match_desktop_shortcut
from skydive_agent.actions.parser import match_instant_partial_prep, parse_action_line


@pytest.mark.parametrize(("text", "app"), [
    ("打开飞书", "Lark"),
    ("切换到飞书。", "Lark"),
    ("请帮我打开一下计算器！", "Calculator"),
    ("打开浏览器", "Google Chrome"),
    ("切到谷歌浏览器", "Google Chrome"),
    ("打开访达", "Finder"),
    ("回到微信", "WeChat"),
    ("启动备忘录", "Notes"),
    ("打开系统设置", "System Settings"),
    ("打开终端", "Terminal"),
    ("打开日历", "Calendar"),
    ("打开邮件", "Mail"),
    ("打开无边记", "Freeform"),
    (" 帮我打开　safari. ", "Safari"),
    ("切换到 VS Code", "Visual Studio Code"),
    ("打开 FEISHU", "Lark"),
])
def test_complete_request_has_same_identity_as_early_open(text, app):
    cmd = match_desktop_shortcut(text)
    assert cmd is not None
    assert cmd.verb == "open_app"
    assert cmd.args == {"text": app}
    parsed = parse_action_line(cmd.raw)
    assert parsed and (parsed.verb, parsed.args) == (cmd.verb, cmd.args)
    partial = match_instant_partial_prep(text)
    assert partial and partial.raw.lower() == cmd.raw.lower()


@pytest.mark.parametrize("text", [
    "", "飞书", "打开", "请帮我打开", "open Lark", "打开设置", "打开任意程序",
    "不要打开飞书", "不需要切换到飞书", "如果有消息就打开飞书", "打开飞书的话",
    "打开飞书吗", "打开飞书？", "打开飞书?", "怎么打开飞书", "告诉我如何打开飞书",
    "打开飞书并发送消息", "打开飞书然后打开浏览器", "打开飞书或微信", "打开飞书、微信",
    "打开飞书。打开微信", "打开飞书\n打开微信", "打开\n飞书", "打开飞书会议", "打开飞书设置",
    "“打开飞书”", "打开「飞书」", '打开"飞书"', "打开'飞书'", "打开‘飞书’",
    "打开/Applications/Lark.app", "打开飞书.app", "打开../飞书", "打开飞书; echo hi",
    "打开`飞书`", "打开$(飞书)", "打开飞书 | cat", "打开飞书 # 备注", "打开飞书\x00",
    "打开https://example.org", "打开飞书.cn", "打开浏览器 https://example.org",
    "打开百度", "打开飞书网页版", "打开飞\u200b书", "打开Ｆｅｉｓｈｕ",
    "点击打开飞书", "点击飞书", "滚动", "向下滚动", "清除标注", "关闭飞书",
])
def test_ambiguous_or_unsupported_requests_are_not_shortcuts(text):
    assert match_desktop_shortcut(text) is None
