import asyncio, time
from playwright.async_api import async_playwright
from lib import Cap
async def main():
    async with async_playwright() as p:
        c = Cap(); await c.start(p); pg = c.pg
        await pg.wait_for_timeout(1500)
        await c.nav("editor"); await pg.wait_for_timeout(1000)
        await c.snap("ed_empty", proj="#veProject", newp="#veNewProject")
        opts = await pg.evaluate("[...document.querySelectorAll('#veProject option')].map(o=>[o.value,o.textContent])")
        print(opts)
        val = [v for v,t in opts if "Kucing" in t][0]
        await pg.select_option("#veProject", val); await pg.wait_for_timeout(3500)
        await c.snap("ed_main", proj="#veProject", stage="#veStage", play="#vePlay", fs="#veFullscreen", tabScene="#veTabScene", tabMusic="#veTabMusic", tabCap="#veTabCaptions", tabText="#veTabTexts", insp="#veInspector", timeline="#veTimelineScroll", scenes="#veScenes", exp="#veExportOpen")
        await pg.click("#veTabCaptions"); await pg.wait_for_timeout(700)
        await c.snap("ed_captions", insp="#veInspector", tabCap="#veTabCaptions", stage="#veStage", auto='#veInspector button:has-text("Auto")', timeline="#veTimelineScroll")
        await pg.click("#veTabMusic"); await pg.wait_for_timeout(700)
        await c.snap("ed_music", insp="#veInspector", tabMusic="#veTabMusic", timeline="#veTimelineScroll")
        await pg.click("#veTabTexts"); await pg.wait_for_timeout(700)
        await c.snap("ed_texts", insp="#veInspector", tabText="#veTabTexts")
        await pg.click("#veTabScene"); await pg.wait_for_timeout(700)
        await c.snap("ed_scene", insp="#veInspector", tabScene="#veTabScene")
        await pg.click("#veExportOpen"); await pg.wait_for_timeout(700)
        await c.snap("ed_export", dlg="#veExportDialog", res="#veResolution", go="#veExportSubmit")
        await pg.click("#veExportCancel"); await pg.wait_for_timeout(400)
        await c.stop()
asyncio.run(main())
