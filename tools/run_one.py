"""Run one scene task with Claude, headless. Usage: run_one.py SCENE TASK [--seed N] [--budget USD]"""
import sys, json, os, argparse
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pathlib import Path
from fleet.sim import Sim
from fleet.scenes import SCENES
from fleet.embodiment import FleetEmbodiment
from fleet.budget import Ledger
from fleet.agent import run_instruction, make_policy
from fleet.recorder import Recorder

ap = argparse.ArgumentParser()
ap.add_argument("scene"); ap.add_argument("task")
ap.add_argument("--seed", type=int, default=None); ap.add_argument("--budget", type=float, default=2.0)
ap.add_argument("--rec", default=None)
a = ap.parse_args()
sc = SCENES[a.scene]; task = next(t for t in sc.tasks if t["id"] == a.task)
probe = Ledger(Path("data/spend.json"), cap=14.0)
ledger = Ledger(Path("data/spend.json"), cap=min(14.0, probe.spent + a.budget))  # this run may spend at most --budget
sim = Sim(sc)
emb = FleetEmbodiment(sim, realtime=False)
rec = Recorder(sim, {"scene": a.scene, "task": a.task, "robot": sim.robot.name, "model": "claude-opus-5-5"}) if a.rec else None
if rec:
    emb.on_frame = rec.frame
pol = make_policy(ledger, tag=f"run:{a.scene}.{a.task}", pre_check=emb.pre_check, max_llm_calls=sc.max_llm_calls)
def emit(e):
    if rec: rec.event(e)
    if e.get("kind") == "obs": return
    print(json.dumps(e)[:600], flush=True)
r = run_instruction(emb, pol, task["prompt"], ledger, emit, None, check=task["check"], fresh=True,
                    layout_seed=a.seed, max_seconds=sc.max_seconds)
if rec:
    rec.save(Path(a.rec), r)
print("RESULT", json.dumps(r), "ledger total", round(ledger.spent, 4), flush=True)
