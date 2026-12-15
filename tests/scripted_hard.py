import sys, os, math, numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fleet.sim import Sim
from fleet.scenes import SCENES, drawer_open
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from scripted_pick import go, pick_place

def drawer(sim):
    h = sim.pose_of("cabinet_handle")
    print("  handle", h.round(3))
    go(sim, [h[0], h[1], h[2] + 0.10], math.pi / 2, 0.75)
    go(sim, [h[0], h[1], h[2]], math.pi / 2, 0.75)
    go(sim, [h[0], h[1], h[2]], math.pi / 2, 0)
    go(sim, [h[0] - 0.13, h[1], h[2]], math.pi / 2, 0)
    go(sim, [h[0] - 0.13, h[1], h[2]], math.pi / 2, 1)
    print("  drawer open %.3f" % drawer_open(sim))
    go(sim, [h[0] - 0.13, h[1], h[2] + 0.12], math.pi / 2, 1)
    go(sim, [h[0] - 0.13, h[1], h[2] + 0.12], 0, 1)
    print("  drawer open after release %.3f" % drawer_open(sim))
    d = sim.pose_of("cabinet_drawer")
    # cube into the exposed front part of the drawer
    pick_place(sim, "orange_cube", [d[0] - 0.04, d[1]], 0.10)
    print("  cube after place", sim.prop_pose("orange_cube")[:3].round(3), "drawer", sim.pose_of("cabinet_drawer")[:3].round(3))
    h = sim.pose_of("cabinet_handle")
    go(sim, [h[0] - 0.04, h[1], h[2] + 0.06], 0, 0)
    go(sim, [h[0] - 0.04, h[1], h[2]], 0, 0)
    go(sim, [h[0] + 0.16, h[1], h[2]], 0, 0)  # push closed from the front
    print("  drawer open after push %.3f" % drawer_open(sim), "cube", sim.prop_pose("orange_cube")[:3].round(3), "drawer", sim.pose_of("cabinet_drawer")[:3].round(3))

def push(sim):
    c = sim.prop_pose("crate"); t = sim.pose_of("target_zone")
    d = (t[:2] - c[:2]); n = d / np.linalg.norm(d)
    start = c[:2] - n * 0.135
    go(sim, [start[0], start[1], 0.12], 0, 0)
    go(sim, [start[0], start[1], 0.04], 0, 0)
    end = t[:2] - n * 0.075
    go(sim, [end[0], end[1], 0.04], 0, 0)
    go(sim, [end[0], end[1], 0.15], 0, 0)
    c2 = sim.prop_pose("crate"); print("  crate", c2.round(3), "target", t[:2].round(3))

if __name__ == "__main__":
    sid = sys.argv[1]
    sim = Sim(SCENES[sid]); sim.reset(int(sys.argv[2]) if len(sys.argv) > 2 else None)
    if sid == "workshop":
        drawer(sim)
        print("  after drawer:", {t["id"]: bool(t["check"](sim)) for t in SCENES[sid].tasks})
        sim.reset(int(sys.argv[2]) if len(sys.argv) > 2 else None)
        push(sim)
    elif sid == "bins":
        pick_place(sim, "blue_b", sim.prop_pose("blue_bin")[:2], 0.14)
    elif sid == "sort":
        pick_place(sim, "green_cube", sim.prop_pose("blue_cube")[:2], 0.075)
        pick_place(sim, "red_cube", sim.prop_pose("green_cube")[:2], 0.115)
    for t in SCENES[sid].tasks: print("  task", t["id"], bool(t["check"](sim)))
