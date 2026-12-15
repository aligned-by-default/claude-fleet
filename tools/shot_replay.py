"""Screenshot the replay page: benchmark tab, then one run mid-playback. Usage: shot_replay.py OUTDIR [RUN_ID] [--hi]"""
import sys
from playwright.sync_api import sync_playwright
out = sys.argv[1]
run = sys.argv[2] if len(sys.argv) > 2 and not sys.argv[2].startswith("--") else None
scale = 2 if "--hi" in sys.argv else 1
with sync_playwright() as pw:
    b = pw.chromium.launch(args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
    p = b.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=scale)
    errs = []
    p.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    p.on("pageerror", lambda e: errs.append(str(e)))
    p.goto("http://localhost:8765/replay/")
    p.wait_for_timeout(4000)
    p.screenshot(path=f"{out}/replay_bench.png", full_page=True, timeout=120000)
    if run:
        p.goto(f"http://localhost:8765/replay/#{run}")
    else:
        p.click("#matrix .pill.ok >> nth=0")
    p.wait_for_timeout(25000)
    p.screenshot(path=f"{out}/replay_run.png", timeout=180000)
    print("errors:", "\n".join(errs[:10]))
    b.close()
