"""Smoke test the extracted ZIP in desktop Chrome without network access."""

import argparse
import stat
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urljoin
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


def test_licenses(directory):
    package = directory / ROOT
    repo = Path(__file__).resolve().parents[2]
    mit = (package / "LICENSE.txt").read_bytes()
    apache = (package / "LICENSE-APACHE.txt").read_bytes()
    upstreams = (package / "UPSTREAMS.md").read_text(encoding="utf-8")
    assert mit == (repo / "skydive-in-robotics" / "LICENSE").read_bytes()
    assert apache == (repo / "LICENSE").read_bytes()
    assert b"MIT License" in mit and b"Apache License" in apache
    assert upstreams == (repo / "UPSTREAMS.md").read_text(encoding="utf-8")
    assert "CC BY 4.0" in upstreams
    assert "MiniSkydive Robotics Lab (xingkonglxl)" in upstreams
    assert "https://github.com/xingkonglxl/miniskydive-robotics" in upstreams
    print("PASS: offline package includes MIT, Apache-2.0 and CC BY 4.0 terms")


def scene_path(mode, scene):
    if mode == "single":
        return f"./web/index.html?task={scene}&control=axis#sim"
    return f"./web/dual/index.html?task={scene}"


def test_catalog(page, home):
    for mode in ("single", "dual"):
        page.goto(home)
        links = page.locator("#scenes a:visible")
        assert links.count() == 100
        page.select_option("#arm", mode)
        ids = page.evaluate("mode => RobotScenes[mode].map(t => t.id)", mode)
        assert len(set(ids)) == len(ids) == 50
        assert links.evaluate_all(
            "links => links.map(link => link.getAttribute('href'))"
        ) == [scene_path(mode, scene) for scene in ids]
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


def check_layout(page):
    for width in (320, 390, 620, 690, 691, 768, 840, 841, 1024, 1280):
        page.set_viewport_size({"width": width, "height": 828})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert page.evaluate(
            """() => [...document.querySelectorAll('#clips, #scenes')].every(
                el => el.scrollWidth <= el.clientWidth
            )"""
        )


def test_demos(page, home):
    page.goto(home)
    check_layout(page)
    assert page.locator("video").count() == 0
    page.click("#watch")
    page.wait_for_url("**/web/demos/index.html")
    demos = page.evaluate("RobotDemos")
    assert len({demo.get("clip", demo["id"]) for demo in demos}) == len(demos) == 28
    scenes = page.evaluate(
        """() => Object.fromEntries(Object.entries(RobotScenes).flatMap(([mode, rows]) =>
            rows.map(s => [s.id, [mode, s.instruction]])))"""
    )
    gpt = [d for d in demos if d.get("model") in (None, "", "GPT-6.3 Astra")]
    deepseek = [d for d in demos if d.get("model") == "DeepSeek V4.1 Flash (1214)"]
    assert len({d["id"] for d in gpt}) == len(gpt) == 20
    assert sum(scenes[d["id"]][0] == "single" for d in gpt) == 10
    assert len(deepseek) == 8
    assert sum(scenes[d["id"]][0] == "single" for d in deepseek) == 5
    assert all(d["deployment"] == "自部署" and d["effort"] == "OFF" for d in deepseek)
    assert page.locator("#home").evaluate(
        "link => link.href"
    ) == urljoin(home, "./web/index.html")
    video = page.locator("video")
    assert video.count() == 1
    assert page.locator(".groups button").count() == 2
    for key, label, group in (
        ("gpt", "GPT-6.3 Astra · low", gpt),
        ("deepseek", "自部署 DeepSeek V4.1 Flash (1214) · OFF", deepseek),
    ):
        model = page.locator(f'.groups button[data-model="{key}"]')
        assert label in model.inner_text()
        model.click()
        clips = page.locator("#clips button")
        assert clips.count() == len(group)
        page.wait_for_function(
            """() => [...document.querySelectorAll('#clips img')].every(
                image => image.complete && image.naturalWidth > 0
            )"""
        )
        for arm, expected in (
            ("single", sum(scenes[d["id"]][0] == "single" for d in group)),
            ("dual", sum(scenes[d["id"]][0] == "dual" for d in group)),
            ("all", len(group)),
        ):
            page.locator(f'.arms button[data-arm="{arm}"]').click()
            assert clips.count() == expected
        check_layout(page)
        page.set_viewport_size({"width": 390, "height": 828})
        for index, demo in enumerate(group):
            scene = demo["id"]
            clip = demo.get("clip", scene)
            mode, instruction = scenes[scene]
            button = clips.nth(index)
            button.click()
            text = button.inner_text()
            assert ("双臂" if mode == "dual" else "单臂") in text
            assert demo["title"] in text and f"{demo['seconds']:.1f} 秒" in text
            page.wait_for_function(
                """id => {
                    const v = document.querySelector('video');
                    return v.currentSrc.endsWith('/' + id + '.mp4') &&
                           v.videoWidth && v.currentTime > 0 && v.playbackRate === 1;
                }""",
                arg=clip,
            )
            poster, top, bottom, height = video.evaluate(
                """async v => {
                    v.pause();
                    v.currentTime = v.duration - 0.1;
                    const image = new Image();
                    image.src = v.poster;
                    await image.decode();
                    const box = v.getBoundingClientRect();
                    return [v.poster, box.top, box.bottom, innerHeight];
                }"""
            )
            assert poster.endswith(f"/{clip}.jpg"), poster
            # Scrolling snaps to device pixels; layout edges may be fractional.
            assert round(top) >= 0 and round(bottom) <= height, (
                clip,
                top,
                bottom,
                height,
            )
            page.wait_for_function(
                """() => {
                    const v = document.querySelector('video');
                    return !v.seeking && !v.error && v.readyState >= 2;
                }"""
            )
            assert demo["title"] in page.inner_text("#demoTitle")
            assert (demo.get("goal") or instruction) in page.inner_text("#demoGoal")
            assert label + " · 原速 ×1" == page.inner_text("#demoModel")
            settings = page.locator("#demoSettings").text_content()
            assert (
                "adaptive" in settings
                and ("raw" if mode == "dual" else "compact") in settings
            )
            note = page.locator("#demoNote").text_content()
            assert ("OFF" in note) == (key == "deepseek")
            if scene == "gear_fit":
                assert "多次修正" in note
            assert page.locator("#tryScene").get_attribute("href") == urljoin(
                home, scene_path(mode, scene)
            )
    page.goto(urljoin(home, "./web/demos/index.html?model=deepseek"))
    assert page.locator('.groups button[data-model="deepseek"]').get_attribute(
        "aria-pressed"
    ) == "true"
    assert page.locator("#clips button").count() == 8
    page.goto(
        urljoin(
            home,
            "./web/demos/index.html?clip=deepseek-local-off-egg_cradle-1",
        )
    )
    assert page.locator('.groups button[data-model="deepseek"]').get_attribute(
        "aria-pressed"
    ) == "true"
    assert page.locator("#demoTitle").inner_text() == "夹起鸡蛋"
    assert "4.2" in page.inner_text("#demoTime")
    page.set_viewport_size({"width": 1280, "height": 828})
    print(f"PASS: {len(demos)} offline videos, posters, conditions and scene links")


def test(page, home):
    page.goto(home)
    assert page.evaluate(
        "[...document.images].every(i=>i.complete && i.naturalWidth>0)"
    )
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
        test_licenses(Path(directory).resolve())
        browser = pw.chromium.launch(
            channel="chrome",
            args=["--enable-unsafe-swiftshader", "--window-size=1280,828"],
        )
        try:
            page = browser.new_page(offline=True, service_workers="block")
            page.set_default_timeout(12500)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on(
                "console",
                lambda msg: errors.append(msg.text) if msg.type == "error" else None,
            )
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
