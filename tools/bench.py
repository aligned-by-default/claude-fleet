"""Success-rate benchmark: tasks x random layouts x models, headless, every run recorded for replay.

Usage: bench.py MODEL [--seeds 1,2,3] [--tasks sort.tower,...] [--stop-at 11.5] [--effort low]
Results append to data/bench.jsonl; recordings go to recordings/bench/<model>/.
"""
import argparse
import json
import os
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pathlib import Path

from fleet.agent import make_policy, run_instruction
from fleet.budget import Ledger
from fleet.embodiment import FleetEmbodiment
from fleet.recorder import Recorder
from fleet.scenes import SCENES
from fleet.sim import Sim

ROOT = Path(__file__).resolve().parent.parent
HARD = ["sort.tower", "bins.pick_blue_b", "bins.sort_colors", "workshop.open_drawer",
        "workshop.cube_in_drawer", "workshop.push_crate", "kitchen.fruit_plate", "desk.both_tray"]

ap = argparse.ArgumentParser()
ap.add_argument("model")
ap.add_argument("--seeds", default="1,2,3")
ap.add_argument("--tasks", default=",".join(HARD))
ap.add_argument("--stop-at", type=float, default=11.5, help="stop when total ledger spend passes this")
ap.add_argument("--effort", default="low")
ap.add_argument("--out", default="data/bench.jsonl")
ap.add_argument("--recdir", default="recordings/bench")
a = ap.parse_args()

ledger = Ledger(ROOT / "data" / "spend.json", cap=14.0)
sims = {}
out = ROOT / a.out
done = set()
if out.exists():
    for line in out.read_text().splitlines():
        r = json.loads(line)
        done.add((r["model"], r["task"], r["seed"]))

for seed in [int(s) for s in a.seeds.split(",")]:
    for tid in a.tasks.split(","):
        if (a.model, tid, seed) in done:
            continue
        if ledger.spent > a.stop_at:
            print(f"stopping: ledger ${ledger.spent:.2f} > {a.stop_at}", flush=True)
            sys.exit(0)
        sid, task_id = tid.split(".")
        sc = SCENES[sid]
        task = next(t for t in sc.tasks if t["id"] == task_id)
        sim = sims.get(sid) or sims.setdefault(sid, Sim(sc))
        rec_holder = {}
        emb = FleetEmbodiment(sim, on_frame=lambda: rec_holder["r"].frame() if "r" in rec_holder else None, realtime=False,
                              on_safety=lambda e: rec_holder["r"].event(e) if "r" in rec_holder else None)
        policy = make_policy(ledger, tag=f"bench:{a.model}", model=a.model, effort=a.effort, pre_check=emb.pre_check)
        sim.reset(seed)
        rec = Recorder(sim, {"scene": sid, "task": task_id, "robot": sim.robot.name, "model": a.model,
                             "effort": a.effort, "instruction": task["prompt"], "layout_seed": seed, "source": "bench"})
        rec_holder["r"] = rec
        rec.event({"kind": "user", "text": task["prompt"]})
        calls = {"n": 0}

        def emit(e):
            if e["kind"] == "tool":
                calls["n"] += 1
            rec.event(e)

        try:
            res = run_instruction(emb, policy, task["prompt"], ledger, emit, None, check=task["check"],
                                  fresh=True, layout_seed=seed)
        except Exception as exc:
            traceback.print_exc()
            res = {"status": "error", "error": str(exc), "success": False, "cost": 0, "seconds": 0}
        res["tool_calls"] = calls["n"]
        path = rec.save(ROOT / a.recdir / a.model / f"{sid}-{task_id}-s{seed}.json", res)
        row = {"model": a.model, "effort": a.effort, "task": tid, "seed": seed, "success": bool(res["success"]),
               "status": res["status"], "cost": round(res["cost"], 4), "tool_calls": calls["n"],
               "sim_seconds": round(rec.now(), 1), "wall_seconds": round(res["seconds"], 1),
               "error": res.get("error"), "recording": str(path.relative_to(ROOT)), "time": time.time()}
        with open(out, "a") as f:
            f.write(json.dumps(row) + "\n")
        print(json.dumps({k: row[k] for k in ("model", "task", "seed", "success", "status", "cost", "tool_calls")}), flush=True)
print("finished", flush=True)
