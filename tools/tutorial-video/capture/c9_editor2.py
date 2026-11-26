import asyncio, json, re
from playwright.async_api import async_playwright
from lib import Cap
KEY = "e2db37b05cf1155088f354e4909c10f4678a4ccc4e5c1a921c9fcd8d04f11762"
LINES = {1: ["Pagi hari, Oren duduk", "sendirian di pinggir jalan."], 2: ["Hujan turun, Oren berteduh", "di bawah kardus bekas."],
         3: ["Di taman, seorang anak", "tersenyum melihat Oren."], 4: ["Malam itu Oren tidur", "hangat di rumah barunya."]}
MODE = {"caps": False}
async def main():
    async with async_playwright() as p:
        c = Cap(); await c.start(p); pg = c.pg
        async def proj(route):
            r = await route.fetch(); d = await r.json()
            d["caption_setup"] = {"available": True, "ready": True, "download_bytes": 0}
            if MODE["caps"]:
                caps = []
                for o, ls in LINES.items():
                    for i, t in enumerate(ls):
                        caps.append({"id": f"c{o}{i}", "scene_order": o, "start": 0.4 + i * 3.6, "end": 3.8 + i * 3.6, "text": t})
                d["draft"]["captions"] = caps
                d["draft"]["caption_style"].update(font="Montserrat", size=58)
            await route.fulfill(response=r, json=d)
        await pg.route(re.compile(rf".*/api/video-editor/{KEY}(\?.*)?$"), proj)
        await pg.wait_for_timeout(1500)
        await c.nav("editor"); await pg.wait_for_timeout(800)
        await pg.select_option("#veProject", "kucing-oren"); await pg.wait_for_timeout(3000)
        await pg.click("#veTabCaptions"); await pg.wait_for_timeout(600)
        await c.snap("ed_cap_ready", insp="#veInspector", auto='[data-ve-act="generate-captions"]', lang="#veLanguage", stage="#veStage", timeline="#veTimelineScroll")
        MODE["caps"] = True
        await c.nav("generator"); await c.nav("editor"); await pg.wait_for_timeout(500)
        await pg.select_option("#veProject", ""); await pg.wait_for_timeout(400)
        await pg.select_option("#veProject", "kucing-oren"); await pg.wait_for_timeout(3000)
        await pg.click("#veTabCaptions"); await pg.wait_for_timeout(600)
        await pg.evaluate("const v=document.querySelector('#veVideo'); v.currentTime=1.5"); await pg.wait_for_timeout(1200)
        await c.snap("ed_cap_done", insp="#veInspector", stage="#veStage", overlay="#veOverlay", lane="#veCaptionLane", timeline="#veTimelineScroll", list="#veInspector .ve-list")
        await pg.evaluate("""(()=>{const s=document.querySelector('#veSeek'); s.value = s.max*0.06; s.dispatchEvent(new Event('input',{bubbles:true})); s.dispatchEvent(new Event('change',{bubbles:true}));})()"""); await pg.wait_for_timeout(1200)
        await c.snap("ed_cap_seek", stage="#veStage", overlay="#veOverlay", insp="#veInspector")
        await pg.evaluate("document.querySelector('#veTimelineScroll').scrollIntoView({block:'end'})"); await pg.wait_for_timeout(600)
        await c.snap("ed_cap_lane", lane="#veCaptionLane", timeline="#veTimelineScroll", scenes="#veScenes", music="#veTimelineMusic")
        await pg.evaluate("window.scrollTo(0,0)"); await pg.wait_for_timeout(300)
        await pg.evaluate("document.querySelector('#veInspector').scrollTop = 9999"); await pg.wait_for_timeout(500)
        await c.snap("ed_cap_style", insp="#veInspector", font="#veInspector select:last-of-type", stage="#veStage")
        await pg.click("#veTabScene"); await pg.wait_for_timeout(500)
        await pg.evaluate("document.querySelector('#veInspector').scrollTop = 9999"); await pg.wait_for_timeout(500)
        await c.snap("ed_scene_vol", insp="#veInspector", stage="#veStage")
        await pg.click("#veFullscreen"); await pg.wait_for_timeout(1200)
        await c.snap("ed_fullscreen")
        await c.stop()
asyncio.run(main())
