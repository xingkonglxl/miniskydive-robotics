import asyncio
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import async_playwright

HERE = Path(__file__).resolve().parent
WEB = HERE.parent / "skydive-in-robotics" / "web"
WEB_PATH = "/miniskydive-robotics/web/"
BASE = f"https://simulator.invalid{WEB_PATH}"
URL = BASE + "#sim"


def serve_local(route):
    """Return the route operation so both sync and async Playwright can use it."""
    url = route.request.url
    if not url.startswith(BASE):
        return route.abort()
    name = urlsplit(url).path.removeprefix(WEB_PATH) or "index.html"
    path = (WEB / name).resolve()
    if not path.is_relative_to(WEB) or not path.is_file():
        return route.abort()
    return route.fulfill(path=path)


async def launch(p):
    return await p.chromium.launch(
        channel="chrome",
        headless=True,
        args=[
            "--enable-unsafe-swiftshader",
            "--disable-background-timer-throttling",
            "--disable-renderer-backgrounding",
        ],
    )


async def scene(b, mode):
    page = await b.new_page(
        viewport={"width": 1280, "height": 828}, device_scale_factor=1, locale="zh-CN"
    )
    page.on("pageerror", lambda e: print("page error", str(e)[:115], flush=True))
    page.on(
        "requestfailed", lambda r: print("failed", r.url[:125], r.failure, flush=True)
    )
    page.on(
        "console",
        lambda m: print("console", m.text[:155], flush=True)
        if m.type == "error"
        else None,
    )

    # Playwright caches an API-specific wrapper on each registered callback.
    # Do not register the same function object in the sync and async APIs.
    async def serve(route):
        await serve_local(route)

    await page.route("**/*", serve)
    await page.goto(URL, wait_until="domcontentloaded", timeout=50000)
    await page.wait_for_function(
        'typeof window.skydive?.getState === "function"', timeout=20000
    )
    if await page.locator("#dismissFocusTip").is_visible():
        await page.locator("#dismissFocusTip").click(timeout=4000)
    await page.locator("#" + mode + "Mode").click()
    await page.locator("#focusMode").click()
    await page.wait_for_timeout(1200)
    return page


async def main():
    async with async_playwright() as p:
        b = await launch(p)
        try:
            for mode in ["button", "axis"]:
                page = await scene(b, mode)
                print(
                    mode, await page.evaluate("window.skydive.getState()"), flush=True
                )
                await page.screenshot(
                    path=HERE / ("initial-" + mode + ".jpg"), quality=88
                )
                await page.close()
        finally:
            await b.close()


if __name__ == "__main__":
    asyncio.run(main())
