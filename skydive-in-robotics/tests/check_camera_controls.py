"""Offline single-arm camera checks. Run with Python Playwright and Chrome."""
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = (Path(__file__).resolve().parents[1] / "web/index.html").as_uri()


def drag(page, surface, button="left", shift=False):
    box = page.locator(surface).bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    if shift:
        page.keyboard.down("Shift")
    try:
        page.mouse.down(button=button)
        page.mouse.move(x + 50, y + 20, steps=4)
        page.mouse.up(button=button)
    finally:
        if shift:
            page.keyboard.up("Shift")


def check(page, focus):
    page.goto(URL + ("?control=axis#focus" if focus else "?control=axis#sim"))
    page.wait_for_function("!!window.skydive && document.body.classList.contains('axis-mode')")
    if page.is_visible("#dismissFocusTip"):
        page.click("#dismissFocusTip")
    assert page.is_visible("#recenter") == (not focus)
    page.click("#tcpTarget")
    field = page.locator("#tcpVector")
    x, y, z = map(float, field.input_value().split())
    target = f"{x + 5:.2f} {y:.2f} {z:.2f}"
    field.fill(target)

    # observe() renders the same 640 × 400 images regardless of layout and swap.
    home = page.evaluate("skydive.observe()")

    def main_view():
        frame = page.evaluate("skydive.observe()")
        assert frame["state"] == home["state"], "Camera gesture changed robot state"
        assert frame["wrist"] == home["wrist"], "Wrist image changed"
        return frame["main"]

    main = "#mainView"
    drag(page, main)
    rotated = main_view()
    assert rotated != home["main"], "Left drag did not rotate"
    page.dblclick(main)
    assert main_view() == home["main"], "Double-click did not reset"
    drag(page, main, button="right")
    panned = main_view()
    assert panned not in (rotated, home["main"]), "Right drag did not pan"
    page.dblclick(main)
    drag(page, main, shift=True)
    assert main_view() == panned, "Shift-left drag should match right drag"
    page.mouse.wheel(0, -300)
    page.evaluate("new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
    zoomed = main_view()
    assert zoomed != panned, "Wheel did not zoom"
    assert field.input_value() == target, "Camera gesture changed pending target"

    if not focus:
        page.click("#buttonMode")
        assert main_view() == zoomed
        drag(page, main)
        changed = main_view()
        assert changed != zoomed, "Button mode lost camera control"
        page.click("#axisMode")
        assert main_view() == changed, "Switching to drag mode reset the camera"
        page.click("#recenter")
        assert main_view() == home["main"]
        field.fill(target)
        page.click("#swap")
        assert page.get_attribute("#wristView", "aria-label") == "主视角"
        drag(page, "#wristView")
        assert main_view() == rotated
        drag(page, main)
        assert main_view() == rotated, "Wrist display responded to drag"
        assert field.input_value() == target
        page.click("#focusMode")
        page.wait_for_selector("body.focus-mode")
        assert main_view() == rotated
        page.dblclick("#wristView")
        assert main_view() == home["main"]
        page.click("#exitFocus")
        page.wait_for_selector("body:not(.focus-mode)")
        field.fill(target)
    else:
        # The focus layout hides the mode switch, but its handler must preserve
        # the same camera and interactive target when invoked directly.
        page.evaluate("document.getElementById('buttonMode').click()")
        assert main_view() == zoomed
        drag(page, main)
        changed = main_view()
        assert changed != zoomed, "Focus button mode lost camera control"
        page.evaluate("document.getElementById('axisMode').click()")
        assert main_view() == changed
        # Mode switching clears the editor and re-syncs target mode to the
        # unchanged robot position.
        page.wait_for_timeout(50)
        shown = map(float, field.input_value().split())
        assert all(abs(a - b) < 0.1 for a, b in zip(shown, (x, y, z)))
        field.fill(target)

    field.press("Enter")
    assert abs(page.evaluate("skydive.getState().tcp.positionMm[0]") - x - 5) < 0.1
    page.click("#tcpDelta")
    field.fill("-5 0 0")
    page.click("#tcpApply")
    assert abs(page.evaluate("skydive.getState().tcp.positionMm[0]") - x) < 0.1


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", args=["--enable-unsafe-swiftshader"])
        try:
            for focus in (False, True):
                page = browser.new_page(viewport={"width": 1280, "height": 828})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on(
                    "console",
                    lambda message: errors.append(message.text)
                    if message.type == "error"
                    else None,
                )
                check(page, focus)
                page.close()
                assert not errors, errors
                label = "#focus" if focus else "#sim"
                print("PASS", label, "camera gestures, robot state, TCP controls")
        finally:
            browser.close()
