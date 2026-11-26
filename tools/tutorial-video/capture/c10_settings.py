import asyncio
from playwright.async_api import async_playwright
from lib import Cap
async def main():
    async with async_playwright() as p:
        c = Cap(); await c.start(p); pg = c.pg
        await pg.wait_for_timeout(1500); await pg.evaluate("window.scrollTo(0,0)")
        await c.snap("set_clean_btn", clean='[data-action="delete-all"]', stop='[data-action="delete-all"]')
        await pg.click('[data-action="delete-all"]'); await pg.wait_for_timeout(600)
        await c.snap("set_clean_confirm", box="#confirmModal .modal-card, #confirmModal", yes="#confirmYes", no="#confirmNo")
        await pg.click("#confirmNo"); await pg.wait_for_timeout(400)
        await c.nav("settings")
        await pg.evaluate("""(()=>{for(const l of document.querySelectorAll('#settingsForm label, #settingsForm .row, #settingsForm div')){ if(/^\\s*Mode demo/.test(l.innerText||'')){const i=l.querySelector('input[type=checkbox]'); if(i){i.checked=false;}}}})()""")
        await pg.add_style_tag(content="#unError{display:none!important}")
        await pg.evaluate("document.querySelector('#unGo') && (document.querySelector('#unGo').disabled=false)")
        await c.snap("set_top", par='input[name="max_parallel"], #settingsForm input[type=number]', headless='text=Chrome tersembunyi', review='text=Tinjau gambar sebelum video', perAcc='text=Gambar per akun', form="#settingsForm")
        await pg.evaluate("window.scrollTo(0, document.body.scrollHeight)"); await pg.wait_for_timeout(500)
        await c.snap("set_bottom", uninstall='button:has-text("Uninstall")', save='button:has-text("Simpan pengaturan")', data='text=Uninstall Kolak Durian')
        await pg.click('button:has-text("Uninstall")'); await pg.wait_for_timeout(700)
        await c.snap("set_uninstall", dlg="#uninstallDialog", go="#unGo", cancel="#unCancel", extra="#unExtra")
        await pg.click("#unCancel"); await pg.wait_for_timeout(300)
        await c.nav("tutorial")
        await c.snap("tut_page", nav_tutorial='.nav-item[data-page="tutorial"]')
        await c.nav("activity")
        await c.snap("act_page", list="#logList")
        await c.stop()
asyncio.run(main())
