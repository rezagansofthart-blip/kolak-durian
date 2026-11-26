import asyncio
from playwright.async_api import async_playwright
from lib import Cap
NAV = {f"nav_{n}": f'.nav-item[data-page="{n}"]' for n in ["generator","editor","accounts","activity","tutorial","settings"]}
async def main():
    async with async_playwright() as p:
        c = Cap(); await c.start(p); pg = c.pg
        await c.snap("gen_home", **NAV, chips=".chips, #chipRunning", composer="#composer", results="#results", zip="#zipDrop")
        await c.nav("accounts")
        await c.snap("acc_empty", **NAV, add='[data-action="add-account"], button:has-text("Tambah akun")', check='button:has-text("Cek semua kredit")')
        await pg.click('button:has-text("Tambah akun")'); await pg.wait_for_timeout(500)
        await c.snap("acc_modal", inp="#accName", go='[data-action="confirm-add"]')
        await pg.type("#accName", "akun1@gmail.com", delay=20)
        await c.snap("acc_modal_typed", inp="#accName", go='[data-action="confirm-add"]')
        await pg.click('[data-action="confirm-add"]'); await pg.wait_for_timeout(1200)
        await c.snap("acc_login", card="#accList > *:nth-child(1)", done='[data-acc="login-done"]')
        await pg.wait_for_timeout(4000)
        await c.snap("acc_one", card="#accList > *:nth-child(1)", check='button:has-text("Cek semua kredit")', add='button:has-text("Tambah akun")')
        for nm in ["akun2@gmail.com", "akun3@gmail.com"]:
            await pg.click('button:has-text("Tambah akun")'); await pg.wait_for_timeout(300)
            await pg.fill("#accName", nm); await pg.click('[data-action="confirm-add"]'); await pg.wait_for_timeout(5000)
        await pg.click('button:has-text("Cek semua kredit")'); await pg.wait_for_timeout(1000)
        await c.snap("acc_checking", list="#accList", check='button:has-text("Cek semua kredit")')
        await pg.wait_for_timeout(7000)
        await c.snap("acc_three", list="#accList", c1="#accList > *:nth-child(1)", c2="#accList > *:nth-child(2)", c3="#accList > *:nth-child(3)", check='button:has-text("Cek semua kredit")')
        await c.stop()
asyncio.run(main())
