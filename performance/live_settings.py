"""Test the local settings page and real App WS API without issuing any desktop commands."""

import asyncio
import json
from pathlib import Path

import httpx
import websockets
from playwright.async_api import async_playwright

BASE = "http://127.0.0.1:8790"


async def main():
    async with httpx.AsyncClient(base_url=BASE, trust_env=False) as client:

        async def state():
            resp = await client.get("/v1/effort")
            assert resp.headers["cache-control"] == "no-store"
            return resp.json()

        initial = await state()
        active = initial["active_model"]
        inactive = next(m for m in initial["models"] if m["id"] != active)
        new = "high" if inactive["effort"] != "high" else "low"
        async with async_playwright() as p:
            b = await p.chromium.launch(channel="chrome", headless=True)
            page = await b.new_page(
                locale="zh-CN", viewport={"width": 880, "height": 830}
            )
            try:
                await page.goto(BASE + "/effort")
                await page.wait_for_selector(".choices button[aria-pressed=true]")
                assert await page.locator(".choices button").count() == 9
                await page.screenshot(
                    path=Path(__file__).with_name("effort-live.png"), full_page=True
                )
                pick = page.locator(".choices").nth(initial["models"].index(inactive))

                async def select(level):
                    selector = f'button[title="{level}"]'
                    await pick.locator(selector).click()
                    await pick.locator(selector + "[aria-pressed=true]").wait_for(
                        timeout=4000
                    )

                await select(new)
                assert (await state())["active_model"] == active
                await page.reload()
                await pick.locator(
                    'button[title="' + new + '"][aria-pressed=true]'
                ).wait_for(timeout=4000)
                print("inactive model change + refresh ok")
                await select(inactive["effort"])
                await page.set_viewport_size({"width": 320, "height": 800})
                assert await page.evaluate(
                    "document.documentElement.scrollWidth<=innerWidth"
                )
            finally:
                await b.close()
                actual = next(
                    m for m in (await state())["models"] if m["id"] == inactive["id"]
                )
                if actual["effort"] == new:
                    (
                        await client.post(
                            "/v1/effort",
                            json={
                                "model": inactive["id"],
                                "effort": inactive["effort"],
                            },
                        )
                    ).raise_for_status()
        assert await state() == initial
        async with websockets.connect(
            "ws://127.0.0.1:8790/v1/session", proxy=None
        ) as ws:
            for command in ["/think", "/fast", "/think"]:
                if command == "/fast" and not any(
                    m["id"] == active and m["effort"] == "low"
                    for m in initial["models"]
                ):
                    continue
                await ws.send(
                    json.dumps(dict(type="input.text.append", data={"text": command}))
                )
                resp = json.loads(await asyncio.wait_for(ws.recv(), 3))
                assert resp["type"] == "say"
                print(command, resp["data"]["text"][:32])
        assert await state() == initial
        path = Path.home() / "Library/Application Support/Skydive-Agent/effort.json"
        assert json.loads(path.read_text()) == {
            m["id"]: m["effort"] for m in initial["models"]
        }
        print("Restored and persisted", active)


if __name__ == "__main__":
    asyncio.run(main())
