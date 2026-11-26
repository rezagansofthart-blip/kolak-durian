import asyncio
from playwright.async_api import async_playwright
from lib import Cap
ROWS = {"par": "Generate bersamaan", "close": "Tutup Chrome setelah selesai", "headless": "Chrome tersembunyi", "keep": "Biarkan Chrome terbuka saat gagal",
        "detect": "Deteksi login otomatis", "demo": "Mode demo", "review": "Tinjau gambar sebelum video", "perAcc": "Gambar per akun", "log": "Kirim log error ke admin",
        "model": "Model default", "cost": "Perkiraan biaya", "dur": "Durasi default", "reset": "Jam reset cadangan", "timeout": "Batas waktu generate",
        "url": "Alamat Flow", "folder": "Folder unduhan video", "chrome": "Lokasi chrome.exe", "import": "Impor akun dari Kolak Durian versi lama", "uninst": "Uninstall Kolak Durian"}
SEL = {k: f'#settingsForm .set-row:has(b:has-text("{v}"))' for k, v in ROWS.items()}
async def main():
    async with async_playwright() as p:
        c = Cap(); await c.start(p); pg = c.pg
        await pg.wait_for_timeout(1200); await c.nav("settings"); await pg.wait_for_timeout(800)
        await pg.evaluate("document.querySelector('#settingsForm input[name=demo_mode]').checked=false")
        await pg.evaluate("window.scrollTo(0,0)"); await pg.wait_for_timeout(300)
        await c.snap("setA", **SEL, umum="#settingsForm .set-card:nth-of-type(1)", flow="#settingsForm .set-card:nth-of-type(2)")
        await pg.evaluate("window.scrollTo(0, 330)"); await pg.wait_for_timeout(400)
        await c.snap("setB", **SEL, save='button:has-text("Simpan pengaturan")')
        await pg.evaluate("window.scrollTo(0, document.body.scrollHeight)"); await pg.wait_for_timeout(400)
        await c.snap("setC", **SEL, save='button:has-text("Simpan pengaturan")', uninstall='button:has-text("Uninstall")', impBtn='[data-action^="im"]')
        await c.stop()
asyncio.run(main())
