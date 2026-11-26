import asyncio
from playwright.async_api import async_playwright
from lib import Cap
async def main():
    async with async_playwright() as p:
        c = Cap(); await c.start(p); pg = c.pg
        await pg.wait_for_timeout(1500)
        await pg.evaluate("document.querySelector('#skillCard').scrollIntoView({block:'center'})"); await pg.wait_for_timeout(400)
        await c.snap("gen_skills", story="#skillCard", storyBtn="#skillBtn", aff="#skillAffCard", affBtn="#skillAffBtn", zip="#zipDrop", zipBtn="#zipBtn")
        await pg.click("#skillBtn"); await pg.wait_for_timeout(700)
        await c.snap("gen_skill_toast", storyBtn="#skillBtn", toast="#toasts > *:last-child")
        await pg.wait_for_timeout(4500)
        await pg.click("#skillCard summary"); await pg.wait_for_timeout(400)
        await pg.evaluate("document.querySelector('#skillCard').scrollIntoView({block:'start'})"); await pg.wait_for_timeout(300)
        await c.snap("gen_skill_howto", story="#skillCard", steps="#skillCard ol, #skillCard details")
        await pg.click("#skillCard summary"); await pg.wait_for_timeout(300)
        await pg.click("#skillAffCard summary"); await pg.wait_for_timeout(400)
        await pg.evaluate("document.querySelector('#skillAffCard').scrollIntoView({block:'start'})"); await pg.wait_for_timeout(300)
        await c.snap("gen_aff_howto", aff="#skillAffCard", steps="#skillAffCard details")
        await pg.click("#skillAffBtn"); await pg.wait_for_timeout(700)
        await c.snap("gen_aff_toast", affBtn="#skillAffBtn", toast="#toasts > *:last-child")
        await pg.wait_for_timeout(4500)
        await pg.click("#skillAffCard summary"); await pg.wait_for_timeout(300)
        await pg.evaluate("document.querySelector('#zipDrop').scrollIntoView({block:'center'})"); await pg.wait_for_timeout(300)
        await c.snap("gen_zip_empty", zip="#zipDrop", zipBtn="#zipBtn")
        await pg.set_input_files("#zipInput", "/tmp/kdassets/proyek-kucing-oren.zip"); await pg.wait_for_timeout(1500)
        await pg.evaluate("window.scrollTo(0,0)"); await pg.wait_for_timeout(300)
        await c.snap("gen_zip_top", composer="#composer", gen="#genBtn", zip="#zipDrop", results="#results")
        await pg.evaluate("document.querySelector('#genBtn').scrollIntoView({block:'center'})"); await pg.wait_for_timeout(300)
        await c.snap("gen_zip_loaded", composer="#composer", gen="#genBtn", zip="#zipDrop", q360='#composer button:has-text("360p")', q720='#composer button:has-text("720p")')
        await c.stop()
asyncio.run(main())
