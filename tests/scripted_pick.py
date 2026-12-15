import sys, os, math, numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fleet.sim import Sim
from fleet.scenes import SCENES

def go(sim, pos, yaw, grip, speed=None):
    speed = speed or sim.robot.max_step
    p0, y0, g0 = sim.target
    pos = np.array(pos, float)
    n = max(1, int(np.ceil(max(np.linalg.norm(pos - p0) / speed, abs(grip - g0) / 0.25, abs(yaw-y0)/0.15))))
    for i in range(1, n + 1):
        f = i / n
        sim.set_target(p0 + (pos - p0) * f, y0 + (yaw - y0) * f, g0 + (grip - g0) * f)
        sim.step_physics(0.1)
    for _ in range(5): sim.step_physics(0.1)
    return np.linalg.norm(sim.tcp_pose()[0] - pos)

def pick_place(sim, obj, dest, top_h, grasp_dz=0.0):
    p = sim.prop_pose(obj)
    yaw = p[5] % (math.pi/2)
    if yaw > math.pi/4: yaw -= math.pi/2
    z = p[2] + grasp_dz
    e = []
    e.append(go(sim, [p[0], p[1], z + 0.12], yaw, 1))
    e.append(go(sim, [p[0], p[1], z], yaw, 1))
    go(sim, [p[0], p[1], z], yaw, 0)
    e.append(go(sim, [p[0], p[1], z + 0.15], yaw, 0))
    print("  lifted z=%.3f holding=%s" % (sim.prop_pose(obj)[2], sim.holding(obj)))
    go(sim, [dest[0], dest[1], max(top_h, 0.2)], 0, 0)
    e.append(go(sim, [dest[0], dest[1], top_h], 0, 0))
    go(sim, [dest[0], dest[1], top_h], 0, 1)
    go(sim, [dest[0], dest[1], top_h+0.08], 0, 1)
    print("  tracking errs", np.round(e, 4))

if __name__ == "__main__":
  for sid in sys.argv[1:]:
      sc = SCENES[sid]; sim = Sim(sc)
      print(sid, "home tcp", np.round(sim.tcp_pose()[0], 3), "yaw %.2f" % sim.tcp_pose()[1])
      if sid == "sort":
          pick_place(sim, "red_cube", sim.prop_pose("bin")[:2], 0.15)
          pick_place(sim, "green_cube", sim.prop_pose("blue_cube")[:2], 0.075)
      elif sid == "kitchen":
          pick_place(sim, "apple", sim.prop_pose("plate")[:2], 0.09)
          print("  apple on plate:", SCENES["kitchen"].tasks[0]["check"](sim))
          pick_place(sim, "can", sim.prop_pose("plate")[:2] + [0,-0.15], 0.075, grasp_dz=0.02)
      else:
          pick_place(sim, "yellow_cube", sim.prop_pose("tray")[:2], 0.07)
      for t in sc.tasks: print("  task", t["id"], bool(t["check"](sim)))
      for p in sc.props: print("  ", p.name, np.round(sim.prop_pose(p.name), 3))
