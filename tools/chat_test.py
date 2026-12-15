"""Two instructions in one conversation; the second only makes sense with memory of the first."""
import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pathlib import Path
from fleet.sim import Sim
from fleet.scenes import SCENES
from fleet.embodiment import FleetEmbodiment
from fleet.budget import Ledger
from fleet.agent import run_instruction, make_policy
ledger = Ledger(Path("data/spend.json"), cap=14.0)
emb = FleetEmbodiment(Sim(SCENES["kitchen"]), realtime=False)
pol = make_policy(ledger, "chat-test")
def emit(e):
    if e["kind"] in ("tool", "text"): print(" ", json.dumps(e.get("args", {}).get("note") or e.get("args", {}).get("summary") or e.get("text"))[:200])
a0 = emb.sim.prop_pose("apple")[:2].round(3)
print("apple start", a0)
r1 = run_instruction(emb, pol, "Put the apple on the plate.", ledger, emit, None, fresh=True)
print("R1", {k: r1[k] for k in ("status", "cost", "turn")}, "apple", emb.sim.prop_pose("apple")[:2].round(3))
r2 = run_instruction(emb, pol, "Thanks. Now put it back exactly where it was before.", ledger, emit, None)
a2 = emb.sim.prop_pose("apple")[:2]
print("R2", {k: r2[k] for k in ("status", "cost", "turn")}, "apple", a2.round(3), "dist to start %.3f" % ((a2 - a0) ** 2).sum() ** .5)
print("spent", round(ledger.spent, 3))
