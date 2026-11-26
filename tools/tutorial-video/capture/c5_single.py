import asyncio, time
from playwright.async_api import async_playwright
from lib import Cap
PROMPT = "Seekor kucing oren berlari di taman saat matahari terbit, kamera mengikuti dari samping."
async def main():
    async with async_playwright() as p:
        c = Cap(); await c.start(p); pg = c.pg
        await pg.wait_for_timeout(1200); await pg.evaluate("window.scrollTo(0,0)")
        await c.snap("one_start", mode="#modeBtn", prompt="#prompt", composer="#composer", results="#results")
        await pg.click("#modeBtn"); await pg.wait_for_timeout(400)
        await c.snap("one_menu", mode="#modeBtn", menu="#modeMenu", m1="#modeMenu > *:nth-child(1)", m2="#modeMenu > *:nth-child(2)", m3="#modeMenu > *:nth-child(3)")
        await pg.click("#modeMenu > *:nth-child(1)"); await pg.wait_for_timeout(300)
        await pg.fill("#prompt", PROMPT); await pg.wait_for_timeout(300)
        await c.snap("one_typed", prompt="#prompt", model="#modelSel", ratio='#composer button:has-text("16:9")', ratio916='#composer button:has-text("9:16")', q360='#composer button:has-text("360p")', count="#countVal", dur="#durRange")
        await pg.evaluate("document.querySelector('#genBtn').scrollIntoView({block:'center'})"); await pg.wait_for_timeout(300)
        await c.snap("one_settings", q360='#composer button:has-text("360p")', q720='#composer button:has-text("720p")', dur="#durRange", gen="#genBtn", dl720='#composer [data-res="720p"], #composer button:has-text("1080p")')
        await pg.click("#genBtn"); await pg.wait_for_timeout(1500)
        await pg.evaluate("window.scrollTo(0,0)")
        await c.snap("one_running", r1="#results > *:nth-child(1)", results="#results")
        for k in range(25):
            st = await pg.evaluate("document.querySelector('#results > *:nth-child(1)')?.innerText||''")
            if "Unduh" in st: break
            await pg.wait_for_timeout(1000)
        await pg.evaluate("window.scrollTo(0,0)")
        await c.snap("one_done", r1="#results > *:nth-child(1)", dl='#results > *:nth-child(1) button:has-text("Unduh")', results="#results")
        await c.stop()
asyncio.run(main())
