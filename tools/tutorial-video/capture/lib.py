import asyncio, json, os
from playwright.async_api import async_playwright
OUT = "/tmp/cap/shots"; os.makedirs(OUT, exist_ok=True)
BOXES_PATH = "/tmp/cap/boxes.json"
SKILLS = {"story": {"version": "4.5", "url": "x", "size": 186000, "file": "skill-untuk-Kolak_Durian-v4.5.zip"},
          "affiliate": {"version": "1.1", "url": "x", "size": 98000, "file": "skill-affiliator-tiktok-v1.1.zip"}}
CSS = "#demoPill{display:none!important} *{caret-color:transparent!important}"
class Cap:
    def __init__(self): self.boxes = json.load(open(BOXES_PATH)) if os.path.exists(BOXES_PATH) else {}; self.mutate = None
    async def start(self, p):
        self.b = await p.chromium.launch()
        self.ctx = await self.b.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=2)
        self.pg = await self.ctx.new_page()
        async def state(route):
            r = await route.fetch(); data = await r.json()
            data.setdefault("license", {})["skills"] = SKILLS
            if self.mutate: self.mutate(data)
            await route.fulfill(response=r, json=data)
        await self.pg.route("**/api/state*", state)
        async def skill(route):
            kind = "affiliate" if "affiliate" in route.request.url else "story"
            await route.fulfill(json={"ok": True, "name": SKILLS[kind]["file"], "folder": "Downloads", "version": SKILLS[kind]["version"]})
        await self.pg.route("**/api/skill/download*", skill)
        await self.pg.goto("http://127.0.0.1:8787/"); await self.pg.add_style_tag(content=CSS)
        await self.pg.wait_for_timeout(1500)
    async def nav(self, page):
        await self.pg.click(f'.nav-item[data-page="{page}"]'); await self.pg.wait_for_timeout(700)
    async def snap(self, _shot, **sel):
        await self.pg.wait_for_timeout(250)
        await self.pg.screenshot(path=f"{OUT}/{_shot}.jpg", type="jpeg", quality=92)
        bx = {}
        for k, s in sel.items():
            loc = self.pg.locator(s).first
            try:
                b = await loc.bounding_box(timeout=1500)
            except Exception:
                b = None
            if b: bx[k] = [round(b["x"], 1), round(b["y"], 1), round(b["width"], 1), round(b["height"], 1)]
            else: print("  ! box tidak ada:", _shot, k, s)
        self.boxes[_shot] = bx
        json.dump(self.boxes, open(BOXES_PATH, "w"), indent=1)
        print("snap", _shot, list(bx))
    async def stop(self): await self.b.close()
