#!/usr/bin/env python3
"""Smoke-check the generated model-comparison report in local headless Chrome."""

from __future__ import annotations

import argparse
from pathlib import Path


def check(source: Path) -> None:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise SystemExit("check_html.py requires the playwright package") from exc

    if not source.is_file():
        raise FileNotFoundError(f"Report not found: {source}")

    errors: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 920}, locale="zh-CN")
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.set_default_timeout(5000)
            page.goto(source.resolve().as_uri())

            assert page.locator("#mainTable tbody tr").count() == 8
            assert page.locator("#chooser option").count() == 15
            assert page.locator("#levels tbody tr").count() == 9

            page.locator("#mainTable button").nth(3).click()
            assert page.locator("#outcome").inner_text() == "超时"
            page.locator("#photo").evaluate("async e=>await e.decode()")
            page.locator("#start").click()
            assert page.locator("#caption").inner_text() == "初始画面"
            page.locator("#next").click()
            assert "01" in page.locator("#caption").inner_text()

            for index in range(15):
                page.select_option("#chooser", str(index))
                page.locator("#photo").evaluate("async e=>await e.decode()")
                assert page.locator("#photo").evaluate("e=>e.naturalWidth>0")

            page.evaluate("document.querySelectorAll('details').forEach(x=>x.open=true)")
            for width in (1280, 900, 768, 390, 320):
                page.set_viewport_size({"width": width, "height": 844})
                scroll_width = page.evaluate("document.documentElement.scrollWidth")
                assert scroll_width <= width, (width, scroll_width)
        finally:
            browser.close()

    assert not errors, f"Browser page errors: {errors}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        type=Path,
        default=Path(__file__).with_name("report.html"),
        help="Generated model-comparison HTML report",
    )
    args = parser.parse_args()
    check(args.input)
    print(f"checked {args.input}")


if __name__ == "__main__":
    main()
