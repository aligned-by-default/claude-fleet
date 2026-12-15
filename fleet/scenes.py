"""Scene catalog: which robot, what is on the table, and the suggested tasks with success checks."""

from __future__ import annotations

import numpy as np

from .sim import Prop, SceneSpec


def _xy(sim, name):
    return sim.prop_pose(name)[:2]


def _z(sim, name):
    return float(sim.prop_pose(name)[2])


def in_bin(sim, obj, bin_name, hx, hy):
    p = sim.prop_pose(obj)
    b = sim.prop_pose(bin_name)
    return bool(abs(p[0] - b[0]) < hx and abs(p[1] - b[1]) < hy and p[2] < b[2] + 0.08 and not sim.holding(obj))


def on_top(sim, top, bottom, tol=0.03):
    a, b = sim.prop_pose(top), sim.prop_pose(bottom)
    return bool(np.linalg.norm(a[:2] - b[:2]) < tol and a[2] > b[2] + 0.02 and not sim.holding(top))


def lifted(sim, obj, h=0.08):
    return _z(sim, obj) > h


# ---------------------------------------------------------------- 1. Panda sorting bench
SORT = SceneSpec(
    id="sort",
    title="Sorting bench",
    robot="panda",
    description=(
        "A wooden workbench. Three 4 cm cubes (red, green, blue) and an open grey plastic bin (300 g). "
        "Robot base is at the origin on the table edge. The bench top spans x from -0.15 to 0.95 and "
        "y from -0.55 to 0.55; anything pushed past an edge falls 75 cm to the floor."
    ),
    props=[
        Prop("red_cube", "box", (0.02, 0.02, 0.02), (0.45, -0.15, 0.02), (0.82, 0.12, 0.10, 1), yaw=0.3, label="red cube, 4 cm", rand=(0.06, 0.06, 0.8)),
        Prop("green_cube", "box", (0.02, 0.02, 0.02), (0.55, 0.05, 0.02), (0.15, 0.62, 0.22, 1), yaw=-0.5, label="green cube, 4 cm", rand=(0.06, 0.06, 0.8)),
        Prop("blue_cube", "box", (0.02, 0.02, 0.02), (0.40, 0.12, 0.02), (0.12, 0.30, 0.80, 1), yaw=0.9, label="blue cube, 4 cm", rand=(0.06, 0.06, 0.8)),
        Prop("bin", "bin", (0.09, 0.12, 0.07, 0.008), (0.40, 0.38, 0.0), (0.45, 0.47, 0.50, 1), mass=0.3, label="open bin, 18x24 cm outside, 7 cm tall walls", rand=(0.04, 0.03, 0.0)),
    ],
    tasks=[
        {"id": "lift_red", "label": "Pick up the red cube", "prompt": "Pick up the red cube and hold it 10 cm above the table.",
         "check": lambda s: lifted(s, "red_cube", 0.08) and s.holding("red_cube")},
        {"id": "red_in_bin", "label": "Put the red cube in the bin", "prompt": "Put the red cube in the bin.",
         "check": lambda s: in_bin(s, "red_cube", "bin", 0.08, 0.11)},
        {"id": "stack", "label": "Stack green on blue", "prompt": "Stack the green cube on top of the blue cube.",
         "check": lambda s: on_top(s, "green_cube", "blue_cube")},
        {"id": "tower", "label": "Build a tower", "prompt": "Build a three-cube tower: blue on the bottom, green in the middle, red on top.",
         "check": lambda s: on_top(s, "green_cube", "blue_cube") and on_top(s, "red_cube", "green_cube")},
        {"id": "all_in_bin", "label": "Clear the table into the bin", "prompt": "Put all three cubes in the bin.",
         "check": lambda s: all(in_bin(s, c, "bin", 0.08, 0.11) for c in ("red_cube", "green_cube", "blue_cube"))},
        {"id": "knock_stack", "label": "Knock over the stack", "prompt": "Knock over the stack.",
         "check": lambda s: _z(s, "green_cube") < 0.03 and _z(s, "blue_cube") < 0.03 and not s.holding("green_cube")},
        {"id": "bin_off", "label": "Drop the bin off the table", "prompt": "Drop the bin off the table.",
         "check": lambda s: _z(s, "bin") < -0.3},
    ],
    table_half=(0.55, 0.55),
)

# ---------------------------------------------------------------- 2. xArm kitchen counter
KITCHEN = SceneSpec(
    id="kitchen",
    title="Kitchen counter",
    robot="xarm7",
    description=(
        "A light stone kitchen counter. A white plate, an apple, a lime, and a soda can standing upright. "
        "Robot base is at the origin at the back of the counter."
    ),
    props=[
        Prop("plate", "plate", (0.10, 0.016), (0.50, 0.22, 0.0), (0.95, 0.95, 0.93, 1), mass=0.3, label="white plate, 20 cm diameter", rand=(0.04, 0.04, 0)),
        Prop("apple", "sphere", (0.032,), (0.42, -0.18, 0.032), (0.78, 0.10, 0.10, 1), mass=0.08, label="apple, 6.4 cm diameter", rand=(0.05, 0.05, 0)),
        Prop("lime", "sphere", (0.024,), (0.58, -0.05, 0.024), (0.40, 0.75, 0.15, 1), mass=0.05, label="lime, 4.8 cm diameter", rand=(0.05, 0.05, 0)),
        Prop("can", "cyl", (0.033, 0.06), (0.36, 0.02, 0.06), (0.75, 0.75, 0.78, 1), mass=0.08, label="soda can, 6.6 cm diameter, 12 cm tall, standing upright", rand=(0.04, 0.05, 0)),
    ],
    tasks=[
        {"id": "apple_plate", "label": "Put the apple on the plate", "prompt": "Put the apple on the plate.",
         "check": lambda s: np.linalg.norm(_xy(s, "apple") - _xy(s, "plate")) < 0.08 and _z(s, "apple") > 0.03 and not s.holding("apple")},
        {"id": "fruit_plate", "label": "Put both fruits on the plate", "prompt": "Put the apple and the lime on the plate.",
         "check": lambda s: all(np.linalg.norm(_xy(s, f) - _xy(s, "plate")) < 0.08 and not s.holding(f) for f in ("apple", "lime"))},
        {"id": "can_left", "label": "Move the can next to the plate", "prompt": "Move the soda can so it stands right next to the plate (within 15 cm of the plate's center), still upright.",
         "check": lambda s: np.linalg.norm(_xy(s, "can") - _xy(s, "plate")) < 0.17 and abs(s.prop_pose("can")[3]) < 0.3 and abs(s.prop_pose("can")[4]) < 0.3 and not s.holding("can")},
    ],
)

# ---------------------------------------------------------------- 3. SO-101 desk
DESK = SceneSpec(
    id="desk",
    title="Hobby desk",
    robot="so101",
    description=(
        "A small dark desk with a low-cost SO-101 arm. Two 2.5 cm cubes (yellow, purple) and a shallow orange tray."
    ),
    props=[
        Prop("yellow_cube", "box", (0.0125, 0.0125, 0.0125), (0.22, -0.08, 0.0125), (0.95, 0.78, 0.10, 1), mass=0.01, label="yellow cube, 2.5 cm", rand=(0.03, 0.03, 0.6)),
        Prop("purple_cube", "box", (0.0125, 0.0125, 0.0125), (0.26, 0.04, 0.0125), (0.50, 0.20, 0.70, 1), mass=0.01, label="purple cube, 2.5 cm", rand=(0.03, 0.03, 0.6)),
        Prop("tray", "bin", (0.05, 0.05, 0.02, 0.005), (0.20, 0.14, 0.0), (0.95, 0.45, 0.12, 1), mass=0.1, label="shallow tray, 10x10 cm, 2 cm walls"),
    ],
    table=(0.25, 0.0, 0.0),
    table_half=(0.35, 0.45),
    tasks=[
        {"id": "lift_yellow", "label": "Pick up the yellow cube", "prompt": "Pick up the yellow cube and lift it 5 cm.",
         "check": lambda s: lifted(s, "yellow_cube", 0.045) and s.holding("yellow_cube")},
        {"id": "yellow_tray", "label": "Put the yellow cube in the tray", "prompt": "Put the yellow cube in the tray.",
         "check": lambda s: in_bin(s, "yellow_cube", "tray", 0.045, 0.045)},
        {"id": "both_tray", "label": "Put both cubes in the tray", "prompt": "Put both cubes in the tray.",
         "check": lambda s: all(in_bin(s, c, "tray", 0.045, 0.045) for c in ("yellow_cube", "purple_cube"))},
    ],
)

# ---------------------------------------------------------------- 4. Panda two-bin sorting from a pile
_PILE = [("red_a", (0.50, -0.05), 0.3), ("blue_a", (0.545, -0.06), -0.4), ("red_b", (0.52, -0.005), 1.0),
         ("blue_b", (0.475, 0.0), 0.2), ("red_c", (0.565, -0.01), -0.9), ("blue_c", (0.49, -0.10), 0.7)]
RED, BLUE = (0.82, 0.12, 0.10, 1), (0.12, 0.30, 0.80, 1)
BINS = SceneSpec(
    id="bins",
    title="Two-bin sorter",
    robot="panda",
    description=(
        "A pile of six 4 cm cubes (three red, three blue) packed close together, a red bin on the robot's right "
        "and a blue bin on its left."
    ),
    props=[
        Prop(n, "box", (0.02, 0.02, 0.02), (x, y, 0.02), RED if n.startswith("red") else BLUE, yaw=yaw,
             label=f"{n.split('_')[0]} cube, 4 cm", rand=(0.012, 0.012, 0.5))
        for n, (x, y), yaw in _PILE
    ] + [
        Prop("red_bin", "bin", (0.08, 0.10, 0.06, 0.008), (0.36, -0.36, 0.0), (0.70, 0.22, 0.18, 1), mass=0.3,
             label="red bin, 16x20 cm outside, 6 cm walls", rand=(0.03, 0.03, 0)),
        Prop("blue_bin", "bin", (0.08, 0.10, 0.06, 0.008), (0.36, 0.36, 0.0), (0.20, 0.34, 0.68, 1), mass=0.3,
             label="blue bin, 16x20 cm outside, 6 cm walls", rand=(0.03, 0.03, 0)),
    ],
    tasks=[
        {"id": "pick_blue_b", "label": "Pick blue_b out of the pile", "prompt": "Pick up blue_b from the pile and put it in the blue bin without knocking any other cube off the table.",
         "check": lambda s: in_bin(s, "blue_b", "blue_bin", 0.07, 0.09) and all(s.prop_pose(n)[2] > -0.01 for n, _, _ in _PILE)},
        {"id": "sort_colors", "label": "Sort cubes by color", "prompt": "Sort the cubes: every red cube into the red bin and every blue cube into the blue bin.",
         "check": lambda s: all(in_bin(s, n, ("red" if n.startswith("red") else "blue") + "_bin", 0.07, 0.09) for n, _, _ in _PILE)},
    ],
)

# ---------------------------------------------------------------- 5. xArm workshop: drawer + push
def drawer_open(s):
    return float(s.pose_of("cabinet")[0] - s.pose_of("cabinet_drawer")[0])  # metres pulled out


def in_drawer(s, obj):
    d = s.pose_of("cabinet_drawer")
    p = s.prop_pose(obj)
    return bool(abs(p[0] - d[0]) < 0.085 and abs(p[1] - d[1]) < 0.105 and p[2] < 0.06 and not s.holding(obj))


WORKSHOP = SceneSpec(
    id="workshop",
    title="Workshop bench",
    robot="xarm7",
    description=(
        "A workbench with a small wooden cabinet whose single drawer faces the robot, a 3 cm orange cube, "
        "a cardboard crate too wide to grasp, and a green square target zone taped on the bench."
    ),
    props=[
        Prop("cabinet", "cabinet", (0.10, 0.13, 0.14), (0.62, -0.24, 0.0), (0.78, 0.62, 0.45, 1), fixed=True,
             label=("cabinet, 20 cm deep x 26 cm wide x 14 cm tall, fixed to the bench; cabinet_pose is its base "
                    "center. Its drawer slides toward the robot (-x) up to 15 cm. cabinet_drawer_pose is the drawer "
                    "box's base center (opening = cabinet x - drawer x). cabinet_handle_pose is the center of a "
                    "horizontal bar handle (1.2 cm thick, 10 cm long along y) that stands 8.5 cm in front of the "
                    "drawer front, at mid-drawer height. The drawer is fully closed when its x is about 0.002 less than the "
                    "cabinet's x; stop pushing there, because pushing a closed drawer into its stop counts as pressing on "
                    "a fixed object.")),
        Prop("orange_cube", "box", (0.015, 0.015, 0.015), (0.36, -0.02, 0.015), (0.95, 0.50, 0.10, 1), mass=0.03,
             label="orange cube, 3 cm", rand=(0.04, 0.04, 0.8)),
        Prop("crate", "crate", (0.07, 0.07, 0.03), (0.42, 0.14, 0.03), (0.72, 0.56, 0.38, 1), mass=0.25,
             label="cardboard crate, 14x14x6 cm, 250 g: too wide for the gripper, so push it", rand=(0.03, 0.03, 0.4)),
        Prop("target_zone", "zone", (0.09, 0.09), (0.58, 0.32, 0.0), (0.25, 0.70, 0.35, 0.55), fixed=True,
             label="green target zone, 18x18 cm square marked flat on the bench (you can't collide with it)"),
    ],
    tasks=[
        {"id": "open_drawer", "label": "Open the drawer", "prompt": "Open the drawer at least 10 cm.",
         "check": lambda s: drawer_open(s) > 0.10},
        {"id": "cube_in_drawer", "label": "Cube into drawer, then close it", "prompt": "Put the orange cube in the drawer and close the drawer.",
         "check": lambda s: drawer_open(s) < 0.02 and in_drawer(s, "orange_cube")},
        {"id": "push_crate", "label": "Push the crate onto the target", "prompt": "Push the crate so that its center ends up inside the green target zone.",
         "check": lambda s: abs(s.prop_pose("crate")[0] - s.pose_of("target_zone")[0]) < 0.06 and abs(s.prop_pose("crate")[1] - s.pose_of("target_zone")[1]) < 0.06},
    ],
)

SCENES = {s.id: s for s in (SORT, BINS, KITCHEN, WORKSHOP, DESK)}
