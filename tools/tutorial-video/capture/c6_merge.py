import asyncio, time
from playwright.async_api import async_playwright
from lib import Cap
async def main():
    async with async_playwright() as p:
        c = Cap(); await c.start(p); pg = c.pg
        await pg.wait_for_timeout(3500); await pg.evaluate("window.scrollTo(0,0)")
        await c.snap("one_done", r1="#results > *:nth-child(1)", dl='#results > *:nth-child(1) button:has-text("Unduh")', results="#results")
        await c.snap("mrg_start", merge='button:has-text("Gabung video")', results="#results")
        await pg.click('button:has-text("Gabung video")'); await pg.wait_for_timeout(700)
        await c.snap("mrg_dialog", dlg="#mergeDialog", choice="#mergeChoice", proj="#mergeProject", submit="#mergeSubmit", editor="#veFromMerge")
        await pg.click("#mergeSubmit"); await pg.wait_for_timeout(1200)
        await pg.evaluate("window.scrollTo(0,0)")
        await c.snap("mrg_running", list="#mergeList", m1="#mergeList > *:nth-child(1)")
        for k in range(40):
            t = await pg.evaluate("document.querySelector('#mergeList')?.innerText||''")
            if "Unduh" in t: break
            await pg.wait_for_timeout(1000)
        await pg.wait_for_timeout(1500); await pg.evaluate("window.scrollTo(0,0)")
        await c.snap("mrg_done", list="#mergeList", m1="#mergeList > *:nth-child(1)", dl='#mergeList button:has-text("Unduh")')
        await pg.click('#mergeList button:has-text("Unduh")'); await pg.wait_for_timeout(900)
        await c.snap("mrg_dl", list="#mergeList", toast="#toasts > *:last-child")
        await c.stop()
asyncio.run(main())
