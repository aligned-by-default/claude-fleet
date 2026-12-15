"""Screenshot each robot in the live UI. Usage: shot.py OUTDIR [--hi] [--only N]"""
import sys
from playwright.sync_api import sync_playwright

out = sys.argv[1]
scale = 2 if "--hi" in sys.argv else 1
only = int(sys.argv[sys.argv.index("--only") + 1]) if "--only" in sys.argv else None
names = ["sort", "bins", "kitchen", "workshop", "desk"]
with sync_playwright() as pw:
    b = pw.chromium.launch(args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
    p = b.new_page(viewport={"width": 1440, "height": 860}, device_scale_factor=scale)
    errs = []
    p.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    p.on("pageerror", lambda e: errs.append(str(e)))
    p.goto("http://localhost:8765/")
    p.wait_for_timeout(15000)
    for i, n in enumerate(names):
        if only is not None and i != only:
            continue
        if i:
            p.click(f"#list .rb:nth-child({i + 1})")
        p.wait_for_timeout(12000)
        p.screenshot(path=f"{out}/v2_{n}.png", timeout=180000)
    print("errors:", "\n".join(errs[:10]))
    b.close()
