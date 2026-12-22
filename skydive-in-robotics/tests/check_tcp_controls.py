"""Browser checks for the base-frame numeric TCP controls."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
from tempfile import gettempdir

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
URL = (ROOT / "web/index.html").as_uri() + "?control=axis#sim"
SHOTS = Path(os.environ.get("TCP_SHOTS", Path(gettempdir()) / "skydive-tcp-shots"))


def close(a: float, b: float, tol: float) -> bool:
    return abs(a - b) <= tol


async def position(page) -> list[float]:
    return await page.evaluate("window.skydive.getState().tcp.positionMm")


def check_xyz(actual, expected, tol=1.5):
    assert len(actual) == len(expected) == 3, (actual, expected)
    assert all(close(a, b, tol) for a, b in zip(actual, expected)), (actual, expected)


async def load_page(browser):
    page = await browser.new_page(
        viewport={"width": 1280, "height": 828},
        device_scale_factor=1,
        locale="zh-CN",
    )
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on(
        "console",
        lambda msg: errors.append(msg.text) if msg.type == "error" else None,
    )
    await page.goto(URL, wait_until="domcontentloaded", timeout=45000)
    await page.wait_for_function(
        "typeof window.skydive?.getState === 'function'", timeout=30000
    )
    await page.wait_for_timeout(600)
    if await page.locator("#dismissFocusTip").is_visible():
        await page.locator("#dismissFocusTip").click()
    return page, errors


async def layout_report(page) -> dict:
    return await page.evaluate(
        """() => {
          const rect = (el) => {
            const r = el.getBoundingClientRect();
            return { x: r.x, y: r.y, w: r.width, h: r.height,
                     right: r.right, bottom: r.bottom };
          };
          const visible = (el) => {
            const s = getComputedStyle(el);
            const r = el.getBoundingClientRect();
            return s.display !== 'none' && s.visibility !== 'hidden' &&
                   r.width > 2 && r.height > 2;
          };
          const panels = [...document.querySelectorAll('#gizmo > .panel')]
            .filter(visible).map(rect);
          const overlaps = [];
          for (let i = 0; i < panels.length; i++) {
            for (let j = i + 1; j < panels.length; j++) {
              const a = panels[i], b = panels[j];
              if (Math.min(a.right, b.right) - Math.max(a.x, b.x) > 2 &&
                  Math.min(a.bottom, b.bottom) - Math.max(a.y, b.y) > 2)
                overlaps.push([i, j]);
            }
          }
          const editor = document.querySelector('#tcpEditor');
          return {
            viewport: [innerWidth, innerHeight],
            bodyScrollWidth: document.body.scrollWidth,
            documentScrollWidth: document.documentElement.scrollWidth,
            bodyScrollHeight: document.body.scrollHeight,
            panels,
            overlaps,
            editor: rect(editor),
            visibleChildren: [...editor.children].filter(visible).map(e => ({
              cls: e.className || e.id, ...rect(e)
            }))
          };
        }"""
    )


async def check_numeric_layout(page):
    assert not await page.is_visible("#numericMode")
    await page.goto((ROOT / "web/index.html").as_uri() + "?control=numeric#focus")
    await page.wait_for_selector("#tcpVector:focus")
    field = page.locator("#tcpVector")
    start_x = await page.evaluate("skydive.getState().tcp.positionMm[0]")

    # A gripper action discards pending translation even with keyboard activation.
    for button, key in (("#padClose", "Enter"), ("#padOpen", None)):
        await page.keyboard.type("15 0 0")
        if key:
            await page.locator(button).press(key)
        else:
            await page.click(button)
        assert await page.is_visible("#tcpVector:focus")
        assert await field.input_value() == ""
    await page.keyboard.type("5 0 0")
    await page.keyboard.press("Enter")
    assert close(await page.evaluate("skydive.getState().tcp.positionMm[0]"), start_x + 5, 0.1)
    assert "已应用" in await page.inner_text("#tcpHint")

    # Controls must be usable without scrolling or clipping in either layout.
    for layout in ("focus", "sim"):
        if layout == "sim":
            await page.click("#exitFocus")
            await page.wait_for_selector("body:not(.focus-mode) #tcpVector:focus")
        for width, height in ((1280, 828), (768, 1024), (390, 844), (320, 650)):
            await page.set_viewport_size({"width": width, "height": height})
            report = await layout_report(page)
            assert not report["overlaps"], report
            assert report["documentScrollWidth"] <= width, report
            for name in (
                "tcpTarget",
                "tcpVector",
                "tcpApply",
                "tcpHint",
                "padClose",
                "padOpen",
                "padWidth",
            ):
                box = await page.locator("#" + name).bounding_box()
                assert box and box["y"] + box["height"] <= height, (layout, name, box)

    await page.set_viewport_size({"width": 1280, "height": 828})
    await page.click("#axisMode")
    assert await page.is_visible("#movePad")
    await page.click("#buttonMode")
    assert not await field.is_visible()
    await page.click("#numericMode")
    assert not await page.is_visible("#movePad")
    await page.click("#sceneChoice")
    await page.click('#sceneList button[data-id="ring"]')
    assert await page.is_visible("#tcpVector:focus")


async def check_numeric_gripper(page):
    await page.click("#sceneChoice")
    await page.click('#sceneList button[data-id="spatial03"]')
    await page.wait_for_function("skydive.getState().sceneId === 'spatial03'")
    assert await page.is_visible("#tcpVector:focus")

    # At the initial pose the jaws should be empty as soon as the click returns.
    await page.click("#padClose")
    assert await page.evaluate("skydive.getState().gripperMm") == 0
    await page.wait_for_timeout(400)
    assert await page.evaluate("skydive.getState().gripperMm") == 0
    await page.click("#padOpen")
    assert await page.evaluate("skydive.getState().gripperMm") == 80

    await page.locator("#tcpVector").fill("0 0 -200")
    await page.locator("#tcpVector").press("Enter")
    await page.click("#padClose")
    held = await page.evaluate("skydive.getState().gripperMm")
    assert 70 < held < 75, held
    await page.wait_for_timeout(400)
    settled = await page.evaluate("skydive.getState().gripperMm")
    assert close(settled, held, 0.05), (held, settled)

    # Off-centre contact must actually occur and then slip before the click returns.
    await page.click("#reset")
    await page.locator("#tcpVector").fill("-25 2 -180")
    await page.locator("#tcpVector").press("Enter")
    check_xyz(await position(page), [422.94, 2.0, 42.43], tol=0.15)
    trace, elapsed_ms = await page.locator("#padClose").evaluate(
        """button => {
          const trace = [];
          const stop = skydive.subscribe(state => trace.push(state.gripperMm));
          const start = performance.now();
          try {
            button.click();
            return [trace, performance.now() - start];
          } finally {
            stop();
          }
        }"""
    )
    assert trace and 50 < trace[0] < 75, trace
    assert trace[-1] < 0.5 and not await page.is_visible("#toast"), trace
    assert elapsed_ms < 3000, elapsed_ms
    await page.wait_for_timeout(400)
    later = await page.evaluate("skydive.getState().gripperMm")
    assert later < 0.5 and close(later, trace[-1], 0.2), (trace[-1], later)

    # Legacy axis and button modes retain the real-time jaw motion.
    for mode, button in (("#axisMode", "#padClose"), ("#buttonMode", "#closeGrip")):
        await page.click("#reset")
        await page.click(mode)
        await page.click(button)
        immediate = await page.evaluate("skydive.getState().gripperMm")
        assert immediate > 70, immediate
        await page.wait_for_function("skydive.getState().gripperMm < 1", timeout=2500)


async def main() -> int:
    SHOTS.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            channel="chrome",
            headless=True,
            args=[
                "--enable-unsafe-swiftshader",
                "--disable-background-timer-throttling",
                "--disable-renderer-backgrounding",
            ],
        )
        try:
            page, errors = await load_page(browser)
            assert await page.evaluate("document.body.classList.contains('axis-mode')")
            assert await page.locator("#tcpEditor").is_visible()
            initial = await page.evaluate("window.skydive.getState()")
            assert initial["sceneId"] == "spatial03"
            current = initial["tcp"]["positionMm"]
            for axis in range(3):
                text = await page.locator(
                    f"#tcpAxes .tcp-axis:nth-child({axis + 1}) .tcp-current strong"
                ).inner_text()
                assert close(float(text), current[axis], 0.05), (text, current)

            # Arbitrary signed three-axis delta.
            await page.locator("#tcpVector").fill("10 5 -4")
            await page.locator("#tcpVector").press("Enter")
            got = await position(page)
            want = [current[0] + 10, current[1] + 5, current[2] - 4]
            check_xyz(got, want)
            assert await page.locator("#tcpVector").input_value() == ""
            assert await page.evaluate("document.activeElement.id") == "tcpVector"
            assert "已应用" in await page.locator("#tcpHint").inner_text()

            # Target mode mirrors the live base-frame position and moves to absolute values.
            await page.locator("#tcpTarget").click()
            assert await page.locator("#tcpVectorLabel").inner_text() == "目标 XYZ"
            shown = [
                float(x)
                for x in (await page.locator("#tcpVector").input_value()).split()
            ]
            check_xyz(shown, got, 0.08)
            target = [got[0] + 8, got[1] - 6, got[2] + 3]
            await page.locator("#tcpVector").fill(
                " ".join(f"{value:.2f}" for value in target)
            )
            await page.locator("#tcpVector").press("Enter")
            after_target = await position(page)
            check_xyz(after_target, target)
            assert await page.locator("#tcpTarget").get_attribute("aria-pressed") == "true"

            # Quick single-axis nudge executes the selected step and keeps target synced.
            await page.locator(".tcp-steps").get_by_text("5", exact=True).click()
            await page.locator(
                "#tcpAxes .tcp-axis:nth-child(2) .tcp-nudge[data-sign='1']"
            ).click()
            after_nudge = await position(page)
            assert close(after_nudge[1], after_target[1] + 5, 1.2), (
                after_nudge,
                after_target,
            )
            shown_target = [
                float(x)
                for x in (await page.locator("#tcpVector").input_value()).split()
            ]
            check_xyz(shown_target, after_nudge, 0.1)

            # Dragging the X arrow still works and immediately re-synchronizes the
            # target field and the live current-coordinate readouts.
            grip = await page.locator('#movePad [data-handle="X"] [data-grip]').bounding_box()
            assert grip is not None
            sx, sy = grip["x"] + grip["width"] / 2, grip["y"] + grip["height"] / 2
            await page.mouse.move(sx, sy)
            await page.mouse.down()
            await page.mouse.move(sx + 5.2, sy + 3.0, steps=4)
            await page.mouse.up()
            await page.wait_for_function("""(start) => {
                const x = skydive.getState().tcp.positionMm[0];
                return Math.abs(x - start - 12) < 0.05;
            }""", arg=after_nudge[0], timeout=4000)
            await page.wait_for_timeout(120)
            dragged, shown_drag, live = await page.evaluate("""() => [
              skydive.getState().tcp.positionMm,
              document.querySelector('#tcpVector').value.trim().split(/ +/).map(Number),
              Array.from(document.querySelectorAll('.tcp-current strong'), el => Number(el.textContent))
            ]""")
            assert dragged[0] > after_nudge[0] + 3, (dragged, after_nudge)
            check_xyz(shown_drag, dragged, 0.01)
            check_xyz(live, dragged, 0.01)
            await page.wait_for_timeout(400)
            # Invalid text, oversize vector and table penetration all fail closed.
            before_bad = await position(page)
            await page.locator("#tcpDelta").click()
            for bad in ("abc", "1 2", "1,,2", "1 0 2 3", "1e2 0 0", "2000 0 0", "2001 0 0", "0 0 0"):
                await page.locator("#tcpVector").fill(bad)
                await page.locator("#tcpVector").press("Enter")
                assert await page.locator("#tcpHint.error").is_visible(), bad
                if bad == "2001 0 0":
                    assert await page.locator("#tcpHint").inner_text() == "单次位移不能超过 2000 mm"
                check_xyz(await position(page), before_bad, 0.01)
            await page.locator("#tcpTarget").click()
            pos = await position(page)
            await page.locator("#tcpVector").fill(f"{pos[0]} {pos[1]} -5")
            await page.locator("#tcpVector").press("Enter")
            assert await page.locator("#tcpHint.error").is_visible()

            # Clear does not move the arm.
            await page.locator("#tcpClear").click()
            assert await page.locator("#tcpVector").input_value() != ""
            check_xyz(await position(page), pos, 0.05)

            # Both desktop layouts keep the new panel inside the deck without overlap.
            for width, height, name in (
                (1280, 828, "axis-1280"),
                (1600, 900, "axis-1600"),
                (1024, 768, "axis-1024"),
                (940, 650, "compact"),
                (768, 940, "tablet"),
                (390, 844, "narrow"),
            ):
                await page.set_viewport_size({"width": width, "height": height})
                await page.wait_for_timeout(180)
                report = await layout_report(page)
                assert not report["overlaps"], (name, report)
                assert report["documentScrollWidth"] <= width + 1, (name, report)
                assert all(e["bottom"] <= report["editor"]["bottom"] + 1 for e in report["visibleChildren"]), (name, report)
                await page.screenshot(
                    path=str(SHOTS / f"{name}.jpg"), type="jpeg", quality=90
                )
            await page.set_viewport_size({"width": 1280, "height": 828})
            await page.locator("#focusMode").click()
            await page.wait_for_function(
                "document.body.classList.contains('focus-mode')"
            )
            await page.wait_for_timeout(250)
            focus_report = await layout_report(page)
            assert not focus_report["overlaps"], focus_report
            assert await page.locator("#tcpEditor").is_visible()
            assert await page.locator("#tcpTarget").is_visible()
            await page.screenshot(
                path=str(SHOTS / "axis-focus-1280.jpg"), type="jpeg", quality=92
            )
            await page.locator("#tcpDelta").click()
            await page.locator("#tcpVector").fill("1, 2, -3")
            await page.locator("#tcpVector").press("Escape")
            assert await page.locator("#tcpVector").input_value() == ""
            assert await page.locator("body.focus-mode").count()
            await page.locator("#exitFocus").click()
            await page.wait_for_function("location.hash === '#sim'")
            await page.locator("#buttonMode").click()
            await page.locator('[data-motion="Y-"]').click()
            await page.locator("#axisMode").click()
            assert await page.locator("#tcpEditor").is_visible()
            assert close(float(await page.locator(".tcp-current strong").nth(1).inner_text()), pos[1]-5, 0.05)
            await page.locator("#tcpVector").fill("+5，-2.5，0")
            await page.locator("#tcpApply").click()
            assert close(float(await page.locator(".tcp-current strong").nth(1).inner_text()), pos[1]-7.5, 0.05)
            await page.locator("#tcpVector").fill("0 0 -25")
            await page.locator("#reset").click()
            assert await page.locator("#tcpVector").input_value() == ""
            assert close(float(await page.locator(".tcp-current strong").first.inner_text()), current[0], 0.05)
            await check_numeric_layout(page)
            await check_numeric_gripper(page)
            assert not errors, errors
            print("PASS base-frame controls, safety, synchronization, focus, numeric layout and gripper timing")
        finally:
            await browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
