"""Drive a scene by hand through the exact inspect-robots tools Claude gets (no API calls).

Start:   drive.py serve SCENE [--seed N] [--rec out.json]   (background; reads commands from runs_local/drive.cmd)
Command: drive.py call '{"tool": "move_to", "args": {...}}'  -> prints the tool result + the observation text Claude would read
"""
import sys, os, json, time, argparse
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pathlib import Path
CMD, OUT = Path("runs_local/drive.cmd"), Path("runs_local/drive.out")


def serve(a):
    from fleet.sim import Sim
    from fleet.scenes import SCENES
    from fleet.embodiment import FleetEmbodiment
    from fleet.recorder import Recorder
    from inspect_robots.tools import control_tools
    from inspect_robots.policy_adapter import observation_lines
    sc = SCENES[a.scene]
    sim = Sim(sc); sim.reset(a.seed)
    emb = FleetEmbodiment(sim, realtime=False)
    rec = Recorder(sim, {"scene": a.scene, "task": "manual", "robot": sim.robot.name, "model": "manual (Claude Code)"}) if a.rec else None
    if rec:
        emb.on_frame = rec.frame
    info = emb.info
    ct = control_tools(info.action_space, info.observation_space, info.control_hz, pre_check=emb.pre_check)
    lib = ct.library() if callable(ct.library) else ct.library
    obs = emb._observe(None)
    n = 0
    CMD.write_text(""); OUT.write_text("")
    def report(head):
        sl = ct.state_labels() if callable(ct.state_labels) else ct.state_labels
        lines = observation_lines(obs, sl, ct.setpoint_lines(obs))
        checks = {t["id"]: bool(t["check"](sim)) for t in sc.tasks}
        with OUT.open("a") as f:
            f.write(head + "\n" + "\n".join(lines) + f"\nchecks: {checks}  sim_t={sim.data.time:.1f}s\n@@DONE {n}\n")
    report("ready. docs:\n" + info.docs)
    while True:
        cmds = CMD.read_text().splitlines()
        if len(cmds) <= n:
            time.sleep(0.05); continue
        c = json.loads(cmds[n]); n += 1
        if c.get("tool") == "quit":
            if rec: rec.save(Path(a.rec), {"status": "manual", "success": bool(sc.tasks[-1]["check"](sim))})
            report("bye"); return
        res = lib.execute(c["tool"], json.dumps(c["args"]), obs)
        if res.error:
            report("ERROR: " + res.error); continue
        stop = None
        for act in res.chunk.actions:
            r = emb.step(act); obs = r.observation
            if r.terminated:
                stop = r.info.get("safety"); break
        if rec:
            rec.event({"kind": "tool", "name": c["tool"], "args": c["args"]})
        report(("PROTECTIVE STOP: " + stop + "\n") if stop else (res.note or "ok"))


def call(payload):
    before = OUT.read_text().count("@@DONE")
    with CMD.open("a") as f:
        f.write(json.dumps(json.loads(payload)) + "\n")
    while OUT.read_text().count("@@DONE") <= before:
        time.sleep(0.1)
    print(OUT.read_text().split("@@DONE")[-2].split("\n", 1)[-1].strip())


if __name__ == "__main__":
    if sys.argv[1] == "call":
        call(sys.argv[2])
    else:
        ap = argparse.ArgumentParser(); ap.add_argument("mode"); ap.add_argument("scene")
        ap.add_argument("--seed", type=int, default=None); ap.add_argument("--rec", default=None)
        serve(ap.parse_args())
