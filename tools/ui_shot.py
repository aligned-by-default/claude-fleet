"""Fast interface screenshots of the live console (no 3D scene): uses the page's ?ui-only mode.

Usage: ui_shot.py OUTDIR [--url http://127.0.0.1:8765/]
Writes desktop.png, desktop-model-menu.png, phone.png, phone-typing.png (dark theme).
Needs Playwright + Chromium; on hosts missing system libraries set LD_LIBRARY_PATH first.
"""
import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright

ap = argparse.ArgumentParser()
ap.add_argument("out")
ap.add_argument("--url", default="http://127.0.0.1:8765/")
a = ap.parse_args()
out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
url = a.url + ("&" if "?" in a.url else "?") + "ui-only"


def page(b, vp, **kw):
    p = b.new_page(viewport=vp, color_scheme="dark", **kw)
    errs = []
    p.on("pageerror", lambda e: errs.append(str(e)))
    p.goto(url, wait_until="domcontentloaded")
    p.wait_for_selector("#list .rb", timeout=30000)
    p.wait_for_timeout(600)
    return p, errs


with sync_playwright() as pw:
    b = pw.chromium.launch()
    p, errs = page(b, {"width": 1440, "height": 860})
    p.screenshot(path=out / "desktop.png")
    if p.is_enabled("#model-btn"):
        p.click("#model-btn"); p.wait_for_timeout(300)
        p.screenshot(path=out / "desktop-model-menu.png")
    q, errs2 = page(b, {"width": 390, "height": 844}, is_mobile=True, has_touch=True, device_scale_factor=2)
    q.screenshot(path=out / "phone.png")
    q.set_viewport_size({"width": 390, "height": 480})          # about what is left above the iOS keyboard
    q.evaluate("Object.defineProperty(screen, 'height', { value: 844 })")  # a real phone keeps its full screen height
    q.focus("#inp")                                            # the page switches to typing mode, as on a phone
    q.wait_for_timeout(700)
    q.screenshot(path=out / "phone-typing.png")
    print("page errors:", errs + errs2 or "none")
    b.close()
