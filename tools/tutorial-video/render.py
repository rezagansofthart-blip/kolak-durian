import asyncio, sys, subprocess, os, time
from playwright.async_api import async_playwright
URL = "http://127.0.0.1:8123/index.html"
async def frames(vid, times, out):
    async with async_playwright() as p:
        b = await p.chromium.launch(); pg = await b.new_page(viewport={"width": 1920, "height": 1080})
        errs = []; pg.on("pageerror", lambda e: errs.append(str(e))); pg.on("console", lambda m: m.type == "error" and errs.append(m.text))
        await pg.goto(f"{URL}?v={vid}"); dur = await pg.evaluate("window.ready")
        await pg.wait_for_timeout(300)
        print(vid, "durasi", round(dur, 1), errs[:3])
        for t in times:
            await pg.evaluate(f"seek({t})"); await pg.wait_for_timeout(60)
            await pg.screenshot(path=f"{out}/{vid}_{t:05.1f}.jpg", type="jpeg", quality=85)
        await b.close()
        return dur
async def full(vid, out, fps=30):
    async with async_playwright() as p:
        b = await p.chromium.launch(); pg = await b.new_page(viewport={"width": 1920, "height": 1080})
        await pg.goto(f"{URL}?v={vid}"); dur = await pg.evaluate("window.ready"); await pg.wait_for_timeout(500)
        n = int(dur * fps); tmp = f"{out}/{vid}.part.mp4"
        ff = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "image2pipe", "-framerate", str(fps), "-c:v", "mjpeg", "-i", "-",
                               "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                               "-vf", "scale=1600:900:flags=lanczos", tmp], stdin=subprocess.PIPE)
        t0 = time.time()
        for i in range(n):
            await pg.evaluate(f"seek({i / fps})")
            ff.stdin.write(await pg.screenshot(type="jpeg", quality=92))
        ff.stdin.close(); rc = ff.wait(); await b.close()
        if rc == 0: os.replace(tmp, f"{out}/{vid}.mp4")
        print(vid, n, "frame", round(time.time() - t0), "dtk", "rc", rc, flush=True)
if __name__ == "__main__":
    mode, vid = sys.argv[1], sys.argv[2]
    if mode == "frames":
        os.makedirs("/tmp/tut/check", exist_ok=True)
        asyncio.run(frames(vid, [float(x) for x in sys.argv[3:]], "/tmp/tut/check"))
    else:
        os.makedirs("/tmp/tut/out", exist_ok=True); asyncio.run(full(vid, "/tmp/tut/out"))
