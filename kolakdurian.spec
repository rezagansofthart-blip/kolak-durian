# PyInstaller spec – membangun Kolak Durian jadi folder program berisi KolakDurian.exe
# Jalankan:  pyinstaller kolakdurian.spec --noconfirm
from PyInstaller.utils.hooks import collect_all, collect_submodules

datas = [("static", "static"), ("chrome-extension", "chrome-extension"), ("config.json", ".")]
binaries = []
hiddenimports = collect_submodules("app") + collect_submodules("uvicorn") + ["multipart", "python_multipart"]

# Playwright membawa "driver" (node) sendiri; Chrome yang dipakai tetap Chrome milik user.
# imageio_ffmpeg membawa ffmpeg.exe untuk fitur "Gabung video".
for pkg in ("playwright", "imageio_ffmpeg"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

a = Analysis(
    ["kolakdurian.py"],
    pathex=["."],
    datas=datas,
    binaries=binaries,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "matplotlib", "numpy", "PIL"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="KolakDurian",
    console=False,
    icon="static/icon.ico",
)
coll = COLLECT(exe, a.binaries, a.datas, name="KolakDurian")
