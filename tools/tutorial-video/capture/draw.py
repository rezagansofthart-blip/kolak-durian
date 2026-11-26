import asyncio
from playwright.async_api import async_playwright
CAT = '''<g transform="translate({x},{y}) scale({s})">
<path d="M70 40 C120 0 140 60 105 70" stroke="#e8892b" stroke-width="16" fill="none" stroke-linecap="round"/>
<ellipse cx="0" cy="40" rx="78" ry="58" fill="#f39a3d"/>
<ellipse cx="0" cy="55" rx="45" ry="35" fill="#fde3c2"/>
<rect x="-55" y="70" width="26" height="38" rx="12" fill="#f39a3d"/><rect x="28" y="70" width="26" height="38" rx="12" fill="#f39a3d"/>
<circle cx="0" cy="-45" r="58" fill="#f39a3d"/>
<path d="M-50 -75 L-42 -128 L-8 -98 Z" fill="#f39a3d"/><path d="M50 -75 L42 -128 L8 -98 Z" fill="#f39a3d"/>
<path d="M-42 -85 L-38 -112 L-20 -96 Z" fill="#ffc7a6"/><path d="M42 -85 L38 -112 L20 -96 Z" fill="#ffc7a6"/>
<path d="M-30 -70 l-10 10 M-20 -74 l-4 12 M30 -70 l10 10 M20 -74 l4 12" stroke="#c8661c" stroke-width="5" stroke-linecap="round"/>
<circle cx="-22" cy="-45" r="9" fill="#2d2a26"/><circle cx="22" cy="-45" r="9" fill="#2d2a26"/>
<circle cx="-19" cy="-48" r="3" fill="#fff"/><circle cx="25" cy="-48" r="3" fill="#fff"/>
<path d="M-6 -28 L6 -28 L0 -20 Z" fill="#e86a7a"/>
<path d="M0 -20 q-8 10 -16 4 M0 -20 q8 10 16 4" stroke="#2d2a26" stroke-width="3" fill="none" stroke-linecap="round"/>
<path d="M-30 -24 h-34 M-30 -16 h-30 M30 -24 h34 M30 -16 h30" stroke="#fff" stroke-width="2.5" stroke-linecap="round" opacity=".9"/>
<path d="M-40 6 q40 22 80 0" stroke="#3d7fd6" stroke-width="10" fill="none" stroke-linecap="round"/><circle cx="0" cy="18" r="8" fill="#ffd24a"/>
</g>'''
def cat(x,y,s=1): return CAT.format(x=x,y=y,s=s)
W,H=1280,720
scenes = {
"master": f'''<rect width="{W}" height="{H}" fill="#f6efe4"/><circle cx="640" cy="380" r="250" fill="#fbe3c4"/>{cat(640,400,1.9)}''',
"scene_01": f'''<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffb37a"/><stop offset="1" stop-color="#ffe2b8"/></linearGradient></defs>
<rect width="{W}" height="{H}" fill="url(#g)"/><circle cx="980" cy="230" r="90" fill="#fff3c4"/>
<rect x="60" y="180" width="200" height="380" fill="#c98a6a"/><rect x="290" y="240" width="170" height="320" fill="#b47a5e"/><rect x="900" y="300" width="260" height="260" fill="#c98a6a"/>
<g fill="#ffe9a8">{''.join(f'<rect x="{90+(i%3)*55}" y="{220+(i//3)*70}" width="30" height="40"/>' for i in range(12))}</g>
<rect y="560" width="{W}" height="160" fill="#8a8f98"/><rect y="620" width="{W}" height="10" fill="#f4f4f4" opacity=".6"/>{cat(640,500,1.2)}''',
"scene_02": f'''<rect width="{W}" height="{H}" fill="#5b6f86"/><rect x="0" y="120" width="380" height="460" fill="#45566b"/><rect x="900" y="80" width="380" height="500" fill="#45566b"/>
<g stroke="#cfe0f2" stroke-width="3" opacity=".7">{''.join(f'<line x1="{(i*97)%1280}" y1="{(i*53)%600}" x2="{(i*97)%1280-12}" y2="{(i*53)%600+40}"/>' for i in range(60))}</g>
<rect y="580" width="{W}" height="140" fill="#3a4757"/><ellipse cx="640" cy="640" rx="260" ry="30" fill="#6f8aa8" opacity=".5"/>
<path d="M500 330 h280 l-40 -60 h-200 z" fill="#8b5a3c"/><rect x="520" y="330" width="240" height="170" fill="#a87048"/>{cat(640,470,1.05)}''',
"scene_03": f'''<rect width="{W}" height="{H}" fill="#bfe6ff"/><circle cx="1080" cy="150" r="70" fill="#fff6b0"/>
<ellipse cx="300" cy="620" rx="520" ry="200" fill="#8fd17a"/><ellipse cx="1050" cy="640" rx="560" ry="210" fill="#7cc46a"/>
<rect x="180" y="300" width="30" height="200" fill="#8b5a3c"/><circle cx="195" cy="280" r="110" fill="#4f9e4f"/>
<circle cx="900" cy="420" r="38" fill="#ffd2b0"/><rect x="872" y="455" width="56" height="110" rx="20" fill="#e85d75"/>{cat(640,520,1.1)}''',
"scene_04": f'''<rect width="{W}" height="{H}" fill="#f3d9b5"/><rect x="760" y="110" width="400" height="300" rx="18" fill="#2f4b7c"/><circle cx="1050" cy="190" r="40" fill="#fff6c8"/>
<rect x="760" y="250" width="400" height="12" fill="#e9c79c"/><rect x="955" y="110" width="12" height="300" fill="#e9c79c"/>
<rect y="560" width="{W}" height="160" fill="#c08a5a"/><ellipse cx="560" cy="575" rx="300" ry="40" fill="#d9534f"/>
<rect x="160" y="320" width="120" height="250" rx="16" fill="#7a9e7e"/>{cat(560,470,1.15)}''',
}
async def main():
    async with async_playwright() as p:
        b=await p.chromium.launch(); pg=await b.new_page(viewport={"width":W,"height":H})
        for n,s in scenes.items():
            await pg.set_content(f'<html><body style="margin:0"><svg width="{W}" height="{H}" xmlns="http://www.w3.org/2000/svg">{s}</svg></body></html>')
            await pg.screenshot(path=f"/tmp/kdassets/img/{n}.png")
        await b.close()
asyncio.run(main())
