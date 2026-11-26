import asyncio, time
from playwright.async_api import async_playwright
from lib import Cap
async def main():
    async with async_playwright() as p:
        c = Cap(); await c.start(p); pg = c.pg
        await pg.wait_for_timeout(1200)
        await pg.set_input_files("#zipInput", "/tmp/kdassets/proyek-kucing-oren.zip"); await pg.wait_for_timeout(1500)
        await pg.click("#genBtn")
        t0 = time.time(); i = 0
        while time.time() - t0 < 60:
            await pg.evaluate("window.scrollTo(0,0)")
            await c.snap(f"gen_run_{i:02d}", results="#results", r1="#results > *:nth-child(1)", r2="#results > *:nth-child(2)", r3="#results > *:nth-child(3)", r4="#results > *:nth-child(4)", chips="#chipRunning", merge='button:has-text("Gabung video")')
            i += 1
            done = await pg.evaluate("document.querySelector('#chipDone')?.textContent")
            if done and done.strip().startswith("4"): break
            await pg.wait_for_timeout(1700)
        await c.stop()
asyncio.run(main())
