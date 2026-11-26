import asyncio, time
from playwright.async_api import async_playwright
from lib import Cap
def mut(d):
    for j in d.get("jobs", []):
        if j.get("prompt","").startswith("Seekor kucing"):
            j.update(status="failed", step="Gagal mengunduh", error="Video sudah jadi di Flow, tapi gagal diunduh (koneksi terputus).", can_redownload=True, video_file=None)
        elif j.get("scene_id") == "scene_01":
            j.update(status="failed", step="Ditolak Flow", error="Flow menolak prompt ini. Ubah prompt video lalu klik Generate ulang.", can_redownload=False, video_file=None)
async def main():
    async with async_playwright() as p:
        c = Cap(); c.mutate = mut; await c.start(p); pg = c.pg
        await pg.wait_for_timeout(2500); await pg.evaluate("window.scrollTo(0,0)")
        await pg.click('#filterTabs button:has-text("Gagal")'); await pg.wait_for_timeout(800)
        await pg.evaluate("window.scrollTo(0,0)")
        await c.snap("fail_list", tab='#filterTabs button:has-text("Gagal")', r1="#results > *:nth-child(1)", r2="#results > *:nth-child(2)",
                     redl='#results button:has-text("Unduh ulang")', regen1='#results > *:nth-child(1) button:has-text("Generate ulang"), #results > *:nth-child(1) [data-job-act="retry"]',
                     regen2='#results > *:nth-child(2) [data-job-act="retry"]', edit2='#results > *:nth-child(2) button:has-text("Edit prompt")', sendlog="#sendLogBtn")
        await pg.evaluate("document.querySelector('#results > *:nth-child(1)').scrollIntoView({block:'end'})"); await pg.evaluate("window.scrollBy(0,40)"); await pg.wait_for_timeout(400)
        await c.snap("fail_btns", r1="#results > *:nth-child(1)", r2="#results > *:nth-child(2)", redl='#results button:has-text("Unduh ulang")',
                     regen1='#results > *:nth-child(1) [data-job-act="retry"]', regen2='#results > *:nth-child(2) [data-job-act="retry"]', edit2='#results > *:nth-child(2) button:has-text("Edit prompt video")', sendlog="#sendLogBtn")
        await c.stop()
asyncio.run(main())
