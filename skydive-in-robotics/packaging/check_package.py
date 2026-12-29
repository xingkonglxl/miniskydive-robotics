"""Smoke test the extracted ZIP in desktop Chrome without network access."""

import argparse
import stat
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from playwright.sync_api import sync_playwright

from package_sim import DEFAULT_ZIP, ROOT, files


def unpack(archive, directory):
    with ZipFile(archive) as z:
        if z.namelist() != [name for name, _ in files()]:
            raise ValueError("Unexpected package contents")
        if any(not stat.S_ISREG(info.external_attr >> 16) for info in z.infolist()):
            raise ValueError("Archive must contain regular files only")
        z.extractall(directory)
    return (directory / ROOT / "index.html").as_uri()


def test_catalog(page, home):
    for mode in ("single", "dual"):
        page.goto(home)
        links = page.locator("#scenes a:visible")
        assert links.count() == 100
        page.select_option("#arm", mode)
        ids = page.evaluate("mode => RobotScenes[mode].map(t => t.id)", mode)
        assert len(set(ids)) == len(ids) == 50
        url = (
            "./web/index.html?task={}&control=axis#sim"
            if mode == "single"
            else "./web/dual/index.html?task={}"
        )
        assert links.evaluate_all(
            "links => links.map(link => link.getAttribute('href'))"
        ) == [url.format(scene) for scene in ids]
        page.fill("#search", ids[-1])
        assert links.count() == 1
        links.click()
        if mode == "single":
            page.wait_for_function(
                "id => window.skydive?.getState?.()?.sceneId === id", arg=ids[-1]
            )
            assert page.evaluate(
                "document.body.matches('.axis-mode:not(.numeric-mode)')"
            )
        else:
            page.wait_for_function(
                "id => window.skydive?.getState?.()?.sceneId === id "
                "&& document.querySelector('#task').value === id",
                arg=ids[-1],
            )


def test_demos(page, home):
    page.goto(home)
    demos = page.evaluate("RobotDemos")
    assert len({demo["id"] for demo in demos}) == len(demos) == 20
    video = page.locator("video")
    assert video.count() == 1 and video.evaluate("v => v.readyState === 0")
    page.click("#watch")
    page.wait_for_url("**#demos")
    for mode, label in (("single", "单臂"), ("dual", "双臂")):
        goals = page.evaluate(
            "mode => Object.fromEntries(RobotScenes[mode].map(s => [s.id, s.instruction]))",
            mode,
        )
        group = [demo for demo in demos if demo["id"] in goals]
        assert len(group) == 10
        page.locator(".groups button", has_text=label).click()
        clips = page.locator("#clips button")
        assert clips.count() == len(group)
        for index, demo in enumerate(group):
            scene = demo["id"]
            clips.nth(index).click()
            page.wait_for_function(
                """id => {
                    const v = document.querySelector('video');
                    return v.currentSrc.endsWith('/' + id + '.mp4') &&
                           v.videoWidth && v.currentTime > 0 && v.playbackRate === 1;
                }""",
                arg=scene,
            )
            assert video.evaluate(
                """async (v, id) => {
                    v.pause();
                    v.currentTime = v.duration - 0.1;
                    const image = new Image();
                    image.src = v.poster;
                    await image.decode();
                    return v.poster.endsWith('/' + id + '.jpg');
                }""",
                scene,
            )
            page.wait_for_function(
                """() => {
                    const v = document.querySelector('video');
                    return !v.seeking && !v.error && v.readyState >= 2;
                }"""
            )
            assert demo["title"] in page.inner_text("#demoTitle")
            assert demo.get("goal", goals[scene]) in page.inner_text("#demoGoal")
            assert (
                page.locator("#tryScene").evaluate(
                    "a => new URL(a.href).searchParams.get('task')"
                )
                == scene
            )
    print(f"PASS: {len(demos)} offline videos, posters and scene links")


def test(page, home):
    page.goto(home)
    assert page.evaluate(
        "[...document.images].every(i=>i.complete && i.naturalWidth>0)"
    )
    for width in (320, 390, 690, 768, 1024, 1280):
        page.set_viewport_size({"width": width, "height": 828})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    for name in ("button", "numeric", "axis", "dual"):
        page.goto(home)
        page.locator("#" + name).click()
        page.wait_for_url("**/web/**")
        page.wait_for_function("window.skydive?.getState?.()?.sceneId")
        scene_ids = page.evaluate("skydive.listScenes().map(s=>s.id)")
        print(name, scene_ids, flush=True)
        if name == "dual":
            assert {"lift_pot", "stack_blocks_two", "sort_blocks_two"} <= set(scene_ids)
            assert set(
                page.locator("#task option").evaluate_all("els=>els.map(e=>e.value)")
            ) == set(scene_ids)
            for scene in scene_ids:
                page.select_option("#task", scene)
                page.wait_for_function("id=>skydive.getState().sceneId===id", arg=scene)
            page.click("#sync")
            page.fill("#leftXYZ", "0 0 5")
            before = page.evaluate(
                "['left','right'].map(k=>skydive.getState()[k].tcp.positionMm[2])"
            )
            page.press("#leftXYZ", "Enter")
            page.wait_for_function(
                "z=>['left','right'].every((k,i)=>skydive.getState()[k].tcp.positionMm[2]>z[i]+4.8)",
                arg=before,
            )
            continue
        if name == "numeric":
            assert page.evaluate("document.body.matches('.numeric-mode.focus-mode')")
            assert page.evaluate("document.activeElement.id==='tcpVector'")
            x = page.evaluate("skydive.getState().tcp.positionMm[0]")
            page.fill("#tcpVector", "5 0 0")
            page.press("#tcpVector", "Enter")
            page.wait_for_function(
                "x=>skydive.getState().tcp.positionMm[0]>x+4.8", arg=x
            )
            continue
        if page.is_visible("#dismissFocusTip"):
            page.click("#dismissFocusTip")
        if name == "button":
            assert page.locator("#buttonMode").get_attribute("aria-pressed") == "true"
            page.click(".brand")
            page.wait_for_function("document.getElementById('welcome').open")
            assert page.is_visible("#welcome[open]")
            continue
        assert page.evaluate("document.body.matches('.axis-mode:not(.numeric-mode)')")
        assert page.is_visible("#gizmo") and page.is_visible("#tcpVector")
        assert {
            "spatial03",
            "spatial06",
            "block",
            "can",
            "ring",
            "serve",
            "stack",
        } <= set(scene_ids)
        for scene in scene_ids:
            page.click("#sceneChoice")
            page.click(f'#sceneList button[data-id="{scene}"]')
            page.wait_for_function("id=>skydive.getState().sceneId===id", arg=scene)
        page.click("#sceneChoice")
        page.fill("#sceneSearch", "season_order")
        matches = page.locator("#sceneOptions button:not([hidden])")
        assert matches.count() == 1
        page.press("#sceneSearch", "ArrowDown")
        assert page.evaluate("document.activeElement.dataset.id") == "season_order"
        page.keyboard.press("Enter")
        page.wait_for_function("skydive.getState().sceneId==='season_order'")
        assert page.is_hidden("#sceneList")
        page.click("#sceneChoice")
        page.press("#sceneSearch", "Escape")
        assert page.is_hidden("#sceneList")
        assert page.evaluate("document.activeElement.id") == "sceneChoice"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", nargs="?", type=Path, default=DEFAULT_ZIP)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="测试 空格 ") as directory, sync_playwright() as pw:
        home = unpack(args.archive, Path(directory).resolve())
        browser = pw.chromium.launch(
            channel="chrome",
            args=["--enable-unsafe-swiftshader", "--window-size=1280,828"],
        )
        try:
            page = browser.new_page(offline=True, service_workers="block")
            page.set_default_timeout(12500)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("requestfailed", lambda r: errors.append("Failed: " + r.url[:130]))
            page.on(
                "request",
                lambda r: errors.append("Network request")
                if r.url.startswith(("https:", "http:"))
                else None,
            )
            test_demos(page, home)
            test_catalog(page, home)
            test(page, home)
            assert not errors, errors
            print(
                "PASS: offline ZIP, 100-task catalog, 4 routes, direct task links, real movements, no network or runtime errors"
            )
        finally:
            browser.close()
