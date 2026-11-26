import asyncio, time
from playwright.async_api import async_playwright
from lib import Cap
async def main():
    async with async_playwright() as p:
        c = Cap(); await c.start(p); pg = c.pg
        await pg.wait_for_timeout(1200)
        await pg.set_input_files("#zipInput", "/tmp/kdassets/proyek-b.zip"); await pg.wait_for_timeout(1500)
        await pg.click("#genBtn"); await pg.wait_for_timeout(1500)
        await pg.evaluate("window.scrollTo(0,0)")
        await c.snap("rev_master", results="#results", r1="#results > *:nth-child(1)")
        for k in range(20):
            n = await pg.evaluate("document.querySelector('#cntReview')?.textContent")
            if n and n.strip() == "4": break
            await pg.wait_for_timeout(1000)
        await pg.click("#tabReview"); await pg.wait_for_timeout(800)
        await pg.evaluate("window.scrollTo(0,0)")
        await c.snap("rev_review", tab="#tabReview", all="#approveAll", r1="#results > *:nth-child(1)", r2="#results > *:nth-child(2)",
                     approve='#results > *:nth-child(1) button:has-text("Setujui")', regen='#results > *:nth-child(1) button:has-text("Buat ulang gambar")', edit='#results > *:nth-child(1) button:has-text("Edit prompt gambar")')
        await pg.evaluate("document.querySelector('#results').scrollIntoView({block:'start'})"); await pg.wait_for_timeout(300)
        await c.snap("rev_review_cards", r1="#results > *:nth-child(1)", r2="#results > *:nth-child(2)", r3="#results > *:nth-child(3)", r4="#results > *:nth-child(4)")
        await c.stop()
asyncio.run(main())
