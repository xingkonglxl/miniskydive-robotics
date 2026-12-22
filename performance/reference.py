"""Browser-only reference attempt: public controls and read-only robot feedback."""

import argparse
import asyncio
import json
import time
from pathlib import Path

from browser_case import HERE, launch, scene
from playwright.async_api import async_playwright


async def main(label, z):
    if not label or Path(label).name != label or label == "..":
        raise ValueError("Label must be a single directory name")
    out = HERE / "reference" / label
    out.mkdir(parents=True, exist_ok=False)
    start = time.monotonic()
    async with async_playwright() as p:
        b = await launch(p)
        try:
            page = await scene(b, "button")
            steps = []
            events = []

            async def state():
                return await page.evaluate("window.skydive.getState()")

            async def snap(name, wait=180):
                await page.wait_for_timeout(wait)
                st = await state()
                ix = len(steps)
                photo = f"{ix:02d}-{name}.png"
                await page.screenshot(path=str(out / photo))
                elapsed = round(time.monotonic() - start, 2)
                steps.append(
                    dict(
                        action=name,
                        elapsed=elapsed,
                        state=st,
                        image=photo,
                    )
                )
                (out / "steps.json").write_text(
                    json.dumps(
                        dict(steps=steps, events=events), ensure_ascii=False, indent=2
                    )
                )
                print(
                    ix,
                    name,
                    st["tcp"]["positionMm"],
                    st["gripperMm"],
                    elapsed,
                    flush=True,
                )
                return st

            async def click(selector):
                box = await page.locator(selector).bounding_box(timeout=2000)
                assert box, selector
                x, y = [
                    round(box[key] + box[size] / 2)
                    for key, size in [("x", "width"), ("y", "height")]
                ]
                events.append(dict(mouse=[x, y], selector=selector))
                await page.mouse.click(x, y)

            async def target(axis, value):
                st = await state()
                delta = round(value - st["tcp"]["positionMm"]["XYZ".index(axis)], 1)
                if abs(delta) < 0.4:
                    return
                direction = axis + ("+" if delta > 0 else "-")
                await click("#transStep")
                txt = str(abs(delta)).removesuffix(".0")
                await page.keyboard.type(txt)
                await page.keyboard.press("Enter")
                events.append(dict(keyboard=[txt, "Enter"]))
                assert float(await page.locator("#transStep").input_value()) == abs(
                    delta
                )
                await click(f'button[data-motion="{direction}"]')
                await snap(f"{direction}{txt}")

            async def grip(closing):
                await click("#closeGrip" if closing else "#openGrip")
                await snap("close" if closing else "open", 1400)

            st = await snap("start")
            assert st["sceneId"] == "spatial03"
            await target("X", 448)
            await target("Y", 0)
            await target("Z", z)
            await grip(True)
            await target("Z", 92)
            await target("X", 526)
            await target("Y", 205)
            await target("Z", z + 9)
            await grip(False)
            await target("Z", 180)
            await snap("final", 2000)
        finally:
            await b.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("label")
    parser.add_argument("z", type=float, help="Grasp height, in millimetres")
    args = parser.parse_args()
    asyncio.run(main(args.label, args.z))
