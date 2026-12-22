"""Exercise both XYZ editors against the offline dual-arm simulation in Chrome."""

from math import dist
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = (Path(__file__).resolve().parents[1] / "web/dual/index.html").as_uri()
SIDES = ("left", "right")


def state(page):
    return page.evaluate("skydive.getState()")


def apply(page, side, text, *, click=False):
    field = page.locator(f"#{side}XYZ")
    before = state(page)
    field.fill(text)
    if click:
        page.click(f".{side} .vector button")
    else:
        field.press("Enter")
    after = state(page)
    assert after["revision"] == before["revision"] + 1, (side, text)
    assert not field.input_value() and field.evaluate(
        "el => el === document.activeElement"
    )
    assert not page.is_visible("#message")
    for arm in SIDES:
        values = page.locator(f".{arm} .position output").inner_text().split()
        assert values[::2] == ["X", "Y", "Z"]
        xyz = [float(v) for v in values[1::2]]
        assert dist(xyz, after[arm]["tcp"]["positionMm"]) < 0.2
    return after


def displacement(before, after, side, target):
    start = before[side]["tcp"]["positionMm"]
    end = after[side]["tcp"]["positionMm"]
    assert dist([b - a for a, b in zip(start, end)], target) < 0.4


def check_motion(page):
    initial = state(page)
    first = apply(page, "left", "＋5，−2.5，0")
    displacement(initial, first, "left", [5, -2.5, 0])
    displacement(initial, first, "right", [0, 0, 0])
    second = apply(page, "right", "3 2 -6", click=True)
    displacement(first, second, "left", [0, 0, 0])
    displacement(first, second, "right", [3, 2, -6])
    page.fill("#rightXYZ", "42 0 0")
    page.click("#tool")
    assert not page.input_value("#rightXYZ")
    page.click("#sync")
    third = apply(page, "right", "10 0 0")
    displacement(second, third, "left", [10, 0, 0])
    displacement(second, third, "right", [-10, 0, 0])

    # On the second solve the right arm cannot extend another 300 mm towards
    # the centre. A rejected linked command must not commit the left arm.
    page.click("#world")
    for text in (
        "",
        "1 2",
        "1,,2",
        "0 0 0",
        "1e2 0 0",
        "NaN 0 0",
        "250 250 0",
        "-300 0 0",
    ):
        page.fill("#leftXYZ", text)
        page.press("#leftXYZ", "Enter")
        assert page.is_visible("#message"), text
        assert page.input_value("#leftXYZ") == text
        assert state(page)["revision"] == third["revision"], text
    page.press("#leftXYZ", "Escape")
    assert page.get_attribute("#sync", "aria-pressed") == "false"
    assert not page.input_value("#leftXYZ")


def check_lift(page):
    page.click("#reset")
    initial = state(page)
    page.click("#sync")
    lowered = apply(page, "left", "0 0 -120")
    for side in SIDES:
        displacement(initial, lowered, side, [0, 0, -120])
    page.click('[data-motion="right-close"]')
    page.wait_for_function(
        "n => skydive.getState().revision > n", arg=lowered["revision"]
    )
    apply(page, "right", "0 0 120")
    page.wait_for_timeout(800)
    lifted = state(page)
    for side in SIDES:
        assert abs(lifted[side]["gripperMm"] - 36) < 1
        assert (
            abs(
                lifted[side]["tcp"]["positionMm"][2]
                - initial[side]["tcp"]["positionMm"][2]
            )
            < 2
        )
    page.fill("#leftXYZ", "1 2 3")
    page.select_option("#task", "stack_blocks_two")
    assert not page.input_value("#leftXYZ")
    assert page.get_attribute("#sync", "aria-pressed") == "false"
    assert apply(page, "right", "0 0 5")["sceneId"] == "stack_blocks_two"


def check_layout(page):
    for width, height in [
        (1280, 828),
        (1091, 730),
        (1024, 768),
        (741, 768),
        (390, 844),
        (320, 740),
    ]:
        page.set_viewport_size({"width": width, "height": height})
        assert page.evaluate("""() => [...document.querySelectorAll('body, .panel, .vector, .position')]
            .every(el => el.scrollWidth <= el.clientWidth + 1)"""), width
        for side in SIDES:
            box = page.locator(f"#{side}XYZ").bounding_box()
            assert box["width"] >= 100 and box["height"] >= 32
            if width > 740:
                assert box["y"] + box["height"] <= height


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            channel="chrome", args=["--enable-unsafe-swiftshader"]
        )
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 828})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(URL)
            page.wait_for_function("!!window.skydive")
            check_motion(page)
            check_lift(page)
            check_layout(page)
            assert not errors, errors
            print(
                "PASS dual XYZ, world/tool, linked lift, rejection, scene change, layout"
            )
        finally:
            browser.close()
