"""Build the static replay site in site/replay/ (served locally at /replay/ and published as an artifact).

- models/<scene>.json  geometry without meshes + meshFile pointer
- meshes/<robot>.json  shared mesh data (Panda scenes share one file, xArm scenes another)
- runs/*.json          recordings (bench + featured live conversations)
- runs.json            index with per-run cost recomputed from the per-call ledger log
"""
import base64
import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fleet.scenes import SCENES
from fleet.server import model_json
from fleet.sim import Sim

import numpy as np


def quantize(meshes: dict) -> dict:
    """float32 verts -> uint16 over the mesh bbox; uint32 faces -> uint16 when possible."""
    out = {}
    for k, m in meshes.items():
        v = np.frombuffer(base64.b64decode(m["v"]), dtype=np.float32).reshape(-1, 3)
        f = np.frombuffer(base64.b64decode(m["f"]), dtype=np.uint32)
        lo, hi = v.min(0), v.max(0)
        scale = np.maximum(hi - lo, 1e-9) / 65535.0
        q = np.round((v - lo) / scale).astype(np.uint16)
        f16 = len(v) < 65536
        out[k] = {"q": 1, "min": lo.round(7).tolist(), "scale": scale.tolist(),
                  "v": base64.b64encode(q.tobytes()).decode(),
                  "f": base64.b64encode((f.astype(np.uint16) if f16 else f).tobytes()).decode(), "f16": f16}
    return out

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site" / "replay"
MODELS = ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"]


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    for d in ("models", "meshes", "runs"):
        (OUT / d).mkdir(parents=True)
    # geometry
    for sid, sc in SCENES.items():
        sim = Sim(sc)
        mj = model_json(sim)
        n = len(sim.arms)  # mesh ids depend on how many arms are attached
        mf = f"meshes/{sim.robot.key}{f'-x{n}' if n > 1 else ''}.json"
        if not (OUT / mf).exists():
            (OUT / mf).write_text(json.dumps(quantize(mj["meshes"])))
        mj["meshes"] = {}
        mj["meshFile"] = mf
        (OUT / "models" / f"{sid}.json").write_text(json.dumps(mj))
    # per-call ledger log -> exact per-run cost (tag + time window; one process per model runs serially)
    log = json.loads((ROOT / "data" / "spend.json").read_text())["log"]

    def cost_of(row):
        t1 = row["time"] + 1.5
        t0 = row["time"] - row["wall_seconds"] - 1.5
        tag = f"bench:{row['model']}"
        return sum(e[7] for e in log if e[1] == tag and t0 <= e[0] <= t1)

    runs = []
    rows = [json.loads(l) for l in (ROOT / "data" / "bench.jsonl").read_text().splitlines() if l.strip()]
    latest = {}
    for r in rows:  # keep the last row per (model, task, seed)
        latest[(r["model"], r["task"], r["seed"])] = r
    task_meta = {}
    for sid, sc in SCENES.items():
        for t in sc.tasks:
            task_meta[f"{sid}.{t['id']}"] = {"id": f"{sid}.{t['id']}", "label": t["label"], "scene": sc.title,
                                             "robot": Sim.__init__ and __import__("fleet.sim", fromlist=["ROBOTS"]).ROBOTS[sc.robot].name}
    used_tasks = []
    for (model, task, seed), r in sorted(latest.items(), key=lambda kv: (kv[0][1], MODELS.index(kv[0][0]) if kv[0][0] in MODELS else 9, kv[0][2])):
        src = ROOT / r["recording"]
        if not src.exists():
            continue
        rid = f"{model.replace('claude-', '')}-{task.replace('.', '-').replace('_', '-')}-s{seed}"
        shutil.copy(src, OUT / "runs" / f"{rid}.json")
        sid = task.split(".")[0]
        tm = task_meta[task]
        if task not in used_tasks:
            used_tasks.append(task)
        runs.append({"id": rid, "file": f"runs/{rid}.json", "source": "bench", "model": model, "task": task,
                     "taskLabel": tm["label"], "scene": sid, "sceneTitle": tm["scene"], "robot": tm["robot"],
                     "seed": seed, "success": r["success"], "cost": round(cost_of(r), 4), "tool_calls": r["tool_calls"],
                     "sim_seconds": r["sim_seconds"], "instruction": json.loads(src.read_text())["instruction"]})
    # featured live conversations
    feat_path = ROOT / "data" / "featured.json"
    for i, f in enumerate(json.loads(feat_path.read_text()) if feat_path.exists() else []):
        src = ROOT / f["file"]
        rec = json.loads(src.read_text())
        rid = f"live-{i + 1}-{rec['scene']}"
        shutil.copy(src, OUT / "runs" / f"{rid}.json")
        sc = SCENES[rec["scene"]]
        res = rec.get("result", {})
        runs.insert(i, {"id": rid, "file": f"runs/{rid}.json", "source": "live", "model": rec["model"], "task": None,
                        "title": f.get("title"), "blurb": f.get("blurb"), "scene": rec["scene"], "sceneTitle": sc.title,
                        "robot": rec["robot"], "seed": rec.get("layout_seed"), "success": f["success"] if "success" in f else res.get("success"),
                        "cost": round(res.get("cost", 0), 4), "turn": rec.get("turn", 1),
                        "tool_calls": sum(1 for e in rec["events"] if e.get("kind") == "tool"),
                        "sim_seconds": round(rec["nframes"] / rec["fps"], 1), "instruction": rec["instruction"]})
    index = {
        "models": MODELS,
        "tasks": [task_meta[t] for t in sorted(used_tasks, key=lambda t: list(task_meta).index(t))],
        "runs": runs,
        "method": ("Setup: each run starts from a fresh simulator with the layout seed shown (objects jittered a few cm "
                   "and rotated), effort 'low', at most 60 model calls, through the inspect-robots LLM agent. Costs are "
                   "the actual API charges for each run, computed from token usage. Replays play the robot's motion on "
                   "the simulator clock, so time spent waiting on the model is not shown. Three tower runs (Sonnet layout 1, "
                   "Haiku layouts 2 and 3) were re-scored as passes from their final frame after a bug fix: the check "
                   "had counted an open gripper resting next to the top cube as still holding it."),
    }
    (OUT / "runs.json").write_text(json.dumps(index))
    for f in ("viewer.js", "chatlog.js", "env_rgbe.png"):
        shutil.copy(ROOT / "web" / f, OUT / f)
    page = (ROOT / "web" / "replay.html").read_text()
    (OUT / "page.html").write_text(page)  # artifact source (publish adds the document skeleton)
    (OUT / "index.html").write_text("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
                                    "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"></head><body>"
                                    + page + "</body></html>")
    total = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file())
    print(f"{len(runs)} runs, {total / 1e6:.1f} MB in {OUT}")


if __name__ == "__main__":
    main()
