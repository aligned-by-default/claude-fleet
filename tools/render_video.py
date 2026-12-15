"""Render the "how it works" video deterministically from run recordings.

Usage (needs Playwright Chromium; see the GPU-less launch args below):
  render_video.py OUTDIR --tower recordings/sort/A.json --knock recordings/sort/B.json --swing recordings/sort/C.json \
      [--fps 15] [--workers K] [--only-test --test-frames 0,50]

Loads web/video.html from the running server (http://localhost:8765/static/video.html), steps a virtual clock
frame by frame, screenshots each frame to OUTDIR/frames/%05d.png, then encodes OUTDIR/how-it-works.mp4 with ffmpeg.
Robot motion plays at 1x on the simulation clock (Claude's thinking time is not on that clock); the schedule adds
short holds so the transcript cards can be read.

All three beats use the same page layout: beat 1 types the instruction into the chat panel's prompt box over the
beat-2 camera, and beat 2 starts with it as the first user message. --workers K splits the timeline into K contiguous
chunks, each rendered by its own Chromium process; a chunk replays the page state (recording, transcript, camera,
captions, fence-flash clock) from frame 0 without rendering, so every chunk starts in exactly the right state.
"""
from __future__ import annotations

import argparse
import json
import time
import shutil
import subprocess
import sys
from pathlib import Path

URL = "http://localhost:8765/static/video.html"
ARGS = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]

TITLE = ('<div class="brand"><span class="spark"></span>Claude Fleet</div>'
         '<h1>Natural language <em>→</em> tool calls <em>→</em> safe robot motion</h1>'
         '<p>How it works · a simulated Franka Panda arm driven by Claude Opus 5.5</p>')
CAPS = {
    1: "Connect to a robot and give it a plain-English instruction.",
    2: "Claude moves the arm with tool calls.",
    3: "A low-level safety layer blocks unsafe commands.",
}


def end_event(rec):
    r = rec["result"]
    return {"kind": "end", "status": r.get("status"), "success": r.get("success"), "cost": r.get("cost"),
            "seconds": r.get("seconds"), "turn": rec.get("turn", 1)}


def dwell(e):
    k = e["kind"]
    if k == "user":
        return 1.3
    if k == "text":
        return 1.1
    if k == "safety":
        return 2.8
    if k == "tool" and e.get("name") in ("done", "give_up"):
        return 3.2
    if k == "result" and "rejected" in e.get("text", ""):
        return 1.2
    return 0.0


def run_schedule(rec, fps, speed=1.0, first_hold=0.0, tail=1.0):
    """Yield (pose_frame, n_events_shown, extra_events) per video frame for one recording."""
    out = []
    step = rec["fps"] * speed / fps
    x = 0.0
    shown = 0
    ev = rec["events"]
    for _ in range(round(first_hold * fps)):
        out.append((0.0, 0))
    for i, e in enumerate(ev):
        while x + step <= e["f"]:
            x += step
            out.append((x, shown))
        x = max(x, float(e["f"]))
        shown = i + 1
        for _ in range(max(1, round(dwell(e) * fps)) if dwell(e) else 0):
            out.append((x, shown))
    while x + step <= rec["nframes"] - 1:
        x += step
        out.append((x, shown))
    for _ in range(round(tail * fps)):
        out.append((float(rec["nframes"] - 1), shown))
    return out


def build_timeline(recs, fps):
    """One dict per video frame."""
    instr1 = recs["tower"]["instruction"]
    T = []
    for _ in range(round(2.6 * fps)):
        T.append({"mode": "card"})
    # beat 1: the tower recording's first pose, beat-2 camera, instruction typed into the chat panel's prompt box
    b1 = {"mode": "sim", "rec": "tower", "x": 0.0, "n": 0, "cap": 1}
    n_type = round(2.4 * fps)
    for k in range(round(1.0 * fps)):
        T.append({**b1, "type": "", "cursor": (k // 4) % 2 == 0})
    for k in range(n_type):
        T.append({**b1, "type": instr1[: round(len(instr1) * (k + 1) / n_type)], "cursor": True})
    for k in range(round(1.6 * fps)):
        T.append({**b1, "type": instr1, "cursor": (k // 4) % 2 == 0, "hl": True})
    # beat 2: build the tower, then knock it over (same conversation, transcript accumulates)
    for name in ("tower", "knock"):
        first = True
        for x, n in run_schedule(recs[name], fps, first_hold=0.3, tail=0.0):
            fr = {"mode": "sim", "rec": name, "x": x, "n": n, "cap": 2, "clear": first and name == "tower"}
            if name == "tower" and n == 0:  # the short hold before the message lands: still "sending"
                fr.update(type=instr1, cursor=False, hl=True)
            T.append(fr)
            first = False
        for _ in range(round(1.6 * fps)):
            T.append({"mode": "sim", "rec": name, "x": float(recs[name]["nframes"] - 1), "n": 10 ** 6, "end": True, "cap": 2})
    # beat 3: the swing, blocked by the fence check
    first = True
    for x, n in run_schedule(recs["swing"], fps, first_hold=0.3, tail=0.0):
        T.append({"mode": "sim", "rec": "swing", "x": x, "n": n, "cap": 3, "clear": first})
        first = False
    for _ in range(round(2.6 * fps)):
        T.append({"mode": "sim", "rec": "swing", "x": float(recs["swing"]["nframes"] - 1), "n": 10 ** 6, "end": True, "cap": 3})
    return T


def render_range(a, recs, T, fdir, frames):
    """Render the frame indices in `frames` (sorted). Earlier frames are replayed for state only."""
    from playwright.sync_api import sync_playwright
    fps = a.fps
    todo = set(frames)
    last_needed = max(frames)
    with sync_playwright() as pw:
        b = pw.chromium.launch(args=ARGS)
        p = b.new_page(viewport={"width": 1280, "height": 720})
        errs = []
        p.on("pageerror", lambda e: errs.append(str(e)))
        p.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
        p.goto(URL)
        p.wait_for_function("window.READY === true", timeout=180000)
        p.evaluate("V.init()")
        p.wait_for_timeout(6000)  # env map + fonts
        p.evaluate("V.render(0)")
        p.wait_for_timeout(1500)

        cur_rec, ended, last_key, last_png = None, set(), None, None
        t0 = time.time()
        for i, fr in enumerate(T[: last_needed + 1]):
            tms = 100000 + i * 1000 / fps
            draw = i in todo
            mode = fr["mode"]
            p.evaluate("t => V.time(t)", tms)  # before adding events, so a safety card's fence flash starts now
            if mode == "card":
                key = ("card",)
                if draw:
                    p.evaluate("([h, c]) => { V.card(h); V.caption('', ''); }", [TITLE, None])
            else:
                name = fr["rec"]
                if name != cur_rec:
                    c = [float(v) for v in (a.cam3 if name == "swing" else a.cam2).split(",")]
                    p.evaluate("c => V.camera(c.slice(0, 3), c.slice(3))", c)
                    p.evaluate("([r, c]) => V.load(r, {clear: c})", [recs[name], fr.get("clear", False)])
                    cur_rec = name
                p.evaluate("n => V.show(n)", fr["n"])
                if fr.get("end") and name not in ended and name != "swing":
                    p.evaluate("e => V.add(e)", end_event(recs[name]))
                    ended.add(name)
                typ = fr.get("type")
                if not draw:
                    p.evaluate("() => V.trim()")  # same transcript trimming as a rendered frame
                    continue
                cap = fr.get("cap")
                p.evaluate("([c, t, ty, cu, hl]) => { V.card(''); V.caption(c ? (c + ' / 3') : '', t); V.captionAt(20, 20, 545);"
                           " V.composer(ty, cu, hl); }",
                           [cap, CAPS.get(cap, ""), typ, bool(fr.get("cursor")), bool(fr.get("hl"))])
                p.evaluate("x => V.pose(x)", fr["x"])
                # identical pose + transcript + prompt box and no fence flash running -> same picture as the last frame
                key = None if p.evaluate("V.flashing()") else (
                    "sim", name, fr["x"], fr["n"], bool(fr.get("end")), typ, bool(fr.get("cursor")), bool(fr.get("hl")))
            if not draw:
                continue
            path = fdir / f"{i:05d}.png"
            if key is not None and key == last_key and last_png:
                shutil.copy(last_png, path)
            else:
                p.evaluate("t => V.render(t)", tms)
                p.screenshot(path=str(path), timeout=180000)
                last_png, last_key = path, key
            if i % 25 == 0 or a.only_test:
                print(f"[{frames[0]}-{frames[-1]}] frame {i}/{len(T)} {time.time() - t0:.0f}s", flush=True)
        print(f"[{frames[0]}-{frames[-1]}] page errors:", errs[:10], flush=True)
        b.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--tower", required=True)
    ap.add_argument("--knock", required=True)
    ap.add_argument("--swing", required=True)
    ap.add_argument("--fps", type=int, default=15)
    ap.add_argument("--workers", type=int, default=1, help="parallel Chromium processes (contiguous chunks)")
    ap.add_argument("--range", default="", help="internal: render frames A:B only, no encode")
    ap.add_argument("--only-test", action="store_true")
    ap.add_argument("--test-frames", default="", help="comma-separated frame indices for --only-test")
    ap.add_argument("--cam2", default="1.62,-1.12,1.02,0.36,0.04,0.12", help="beat-1/2 camera pos + look-at (MuJoCo xyz)")
    ap.add_argument("--cam3", default="1.85,-1.3,1.25,0.32,0.05,0.16", help="beat-3 camera (wider, shows the back fence)")
    ap.add_argument("--ffmpeg", default=None, help="ffmpeg with libx264 (default: imageio-ffmpeg's binary)")
    a = ap.parse_args()
    fps = a.fps
    out = Path(a.out)
    fdir = out / "frames"
    recs = {k: json.loads(Path(getattr(a, k)).read_text()) for k in ("tower", "knock", "swing")}
    T = build_timeline(recs, fps)

    if a.range:  # worker process
        s, e = (int(v) for v in a.range.split(":"))
        render_range(a, recs, T, fdir, list(range(s, e)))
        return

    print(f"{len(T)} frames = {len(T) / fps:.1f} s", flush=True)
    first_safety = next((i for i, fr in enumerate(T) if fr.get("rec") == "swing" and any(
        e["kind"] == "safety" for e in recs["swing"]["events"][:fr["n"]])), None)
    print("first safety frame:", first_safety, flush=True)
    if fdir.exists() and not a.only_test:
        shutil.rmtree(fdir)
    fdir.mkdir(parents=True, exist_ok=True)
    if a.only_test:
        test_at = sorted({int(v) for v in a.test_frames.split(",") if v} or {0, 50, 120, 200, 300, 400, len(T) - 1})
        render_range(a, recs, T, fdir, test_at)
        return
    K = max(1, a.workers)
    if K == 1:
        render_range(a, recs, T, fdir, list(range(len(T))))
    else:
        bounds = [round(len(T) * k / K) for k in range(K + 1)]
        base = [sys.executable, __file__, str(out), "--tower", a.tower, "--knock", a.knock, "--swing", a.swing,
                "--fps", str(fps), "--cam2", a.cam2, "--cam3", a.cam3]
        procs = [subprocess.Popen(base + ["--range", f"{bounds[k]}:{bounds[k + 1]}"]) for k in range(K) if bounds[k] < bounds[k + 1]]
        codes = [q.wait() for q in procs]
        if any(codes):
            sys.exit(f"worker failed: {codes}")
    missing = [i for i in range(len(T)) if not (fdir / f"{i:05d}.png").exists()]
    if missing:
        sys.exit(f"missing frames: {missing[:20]}")
    if not a.ffmpeg:
        import imageio_ffmpeg
        a.ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    mp4 = out / "how-it-works.mp4"
    subprocess.run([a.ffmpeg, "-y", "-framerate", str(fps), "-i", str(fdir / "%05d.png"),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "slow", "-crf", "23",
                    "-movflags", "+faststart", str(mp4)], check=True)
    if first_safety is not None:
        subprocess.run([a.ffmpeg, "-y", "-i", str(fdir / f"{first_safety:05d}.png"), "-frames:v", "1", "-update", "1", "-q:v", "3",
                        str(out / "how-it-works.jpg")], check=True)
    print("wrote", mp4)


if __name__ == "__main__":
    main()
