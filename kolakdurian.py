"""Titik masuk Kolak Durian untuk versi .exe (PyInstaller)."""
import sys


def main():
    flags = set(sys.argv[1:])
    if flags == {"--uninstall-dialog"}:  # jendela pilihan data saat uninstall (lihat app/uninstall_ui.py)
        from app.uninstall_ui import run as run_dialog

        return run_dialog()
    choices = {"--uninstall-local-data", "--include-exported-videos"}
    if flags & choices:
        if flags - choices:
            return 1
        from app.uninstall import run_uninstall

        return run_uninstall(local_data="--uninstall-local-data" in flags,
                             exported_videos="--include-exported-videos" in flags)

    from app.__main__ import main as run_app

    return run_app()

if __name__ == "__main__":
    raise SystemExit(main())
