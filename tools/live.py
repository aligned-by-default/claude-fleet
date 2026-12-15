"""Drive the UI: pick a robot, click a task chip (or type text), screenshot during and after the run.
Usage: live.py OUTDIR ROBOT_INDEX "task label or free text" [--type] [--hi]"""
import sys
import time

from playwright.sync_api import sync_playwright

out, idx, task = sys.argv[1], int(sys.argv[2]), sys.argv[3]
typed = "--type" in sys.argv
scale = 2 if "--hi" in sys.argv else 1
with sync_playwright() as pw:
    b = pw.chromium.launch(args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
    p = b.new_page(viewport={"width": 1440, "height": 860}, device_scale_factor=scale)
    p.goto("http://localhost:8765/")
    p.wait_for_timeout(8000)
    if idx:
        p.click(f"#list .rb:nth-child({idx + 1})")
        p.wait_for_timeout(6000)
    if typed:
        p.fill("#inp", task)
        p.press("#inp", "Enter")
    else:
        p.click(f"#tasks .task:has-text('{task}')")
    guide = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--guide=")), None)
    t0 = time.time()
    n = 0
    while time.time() - t0 < 300:
        p.wait_for_timeout(5000)
        n += 1
        if guide and n == 2:
            p.fill("#inp", guide)
            p.press("#inp", "Enter")
        if n in (2, 4):
            p.screenshot(path=f"{out}/live_{idx}_{n}.png", timeout=120000)
        if p.locator("#log .m-end").count() > 0 and "working" not in (p.text_content("#c-sub") or ""):
            break
    p.wait_for_timeout(2000)
    p.screenshot(path=f"{out}/live_{idx}_end.png", timeout=120000)
    print(p.inner_text("#log")[-1500:])
    b.close()
