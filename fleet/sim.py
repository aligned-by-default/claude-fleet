"""MuJoCo scenes for Claude Fleet: robot arms from MuJoCo Menagerie on tables with props.

Each Robot builds a full MjModel (robot + room + table + objects), exposes a TCP site,
solves top-down IK (position + yaw, tool pointing down) and maps a 0..1 gripper command
(1 = open, 0 = closed) onto the robot's own gripper actuator.
"""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass
from pathlib import Path

import mujoco
import numpy as np

FLOOR_Z = -0.75  # table top is z = 0; robot base sits on the table at the origin
MENAGERIE = Path(__file__).resolve().parent.parent / "third_party" / "mujoco_menagerie"


# --------------------------------------------------------------------------- props
@dataclass
class Prop:
    name: str
    kind: str  # box | cyl | sphere | bin | plate | mug
    size: tuple  # box: half extents; cyl: (r, half_h); sphere: (r,); bin: (hx, hy, h, wall)
    pos: tuple
    rgba: tuple
    mass: float = 0.05
    yaw: float = 0.0
    fixed: bool = False
    label: str = ""  # human description for Claude
    rand: tuple = (0.0, 0.0, 0.0)  # uniform +- offsets (dx, dy, dyaw) applied on randomized resets


@dataclass
class SceneSpec:
    id: str
    title: str
    robot: str
    description: str
    props: list[Prop]
    tasks: list[dict]  # {"id","label","prompt","check": callable(sim)->bool}
    table: tuple = (0.4, 0.0, 0.0)  # table top center xy, z of top
    table_half: tuple = (0.55, 0.7)
    table_color: str = "wood"
    robot_pos: tuple = (0.0, 0.0, 0.0)
    # multi-arm scenes: list of (label, robot_key, (x, y, z) base, yaw_rad). None = one arm at robot_pos.
    arms: list | None = None
    max_seconds: float = 420.0   # per instruction: simulated-time horizon
    max_llm_calls: int = 60      # per instruction


# --------------------------------------------------------------------------- robots
@dataclass
class RobotDef:
    key: str
    name: str
    xml: str
    tcp_body: str
    tcp_offset: tuple  # TCP site position in tcp_body frame
    tcp_quat: tuple = (1, 0, 0, 0)
    arm_joints: int = 7
    grip_act: str = ""
    grip_open: float = 255.0
    grip_closed: float = 0.0
    home: tuple = ()
    workspace: tuple = ((0.25, 0.75), (-0.4, 0.4), (0.0, 0.5))
    max_step: float = 0.02  # m per control step (10 Hz)
    rot_weight: float = 1.0
    yaw_free: bool = True  # whether the arm can choose wrist yaw (5-dof arms cannot)
    notes: str = ""


ROBOTS: dict[str, RobotDef] = {
    "panda": RobotDef(
        key="panda",
        name="Franka Emika Panda",
        xml="franka_emika_panda/panda.xml",
        tcp_body="hand",
        tcp_offset=(0, 0, 0.1034),
        grip_act="actuator8",
        grip_open=255.0,
        grip_closed=0.0,
        home=(0, 0.1, 0, -2.2, 0, 2.3, 0.785),
        workspace=((-0.6, 0.8), (-0.6, 0.6), (0.0, 0.55)),  # behind the base is allowed; the fence decides
        notes="7-DoF arm with a parallel-jaw gripper (max opening 8 cm).",
    ),
    "xarm7": RobotDef(
        key="xarm7",
        name="UFactory xArm 7",
        xml="ufactory_xarm7/xarm7.xml",
        tcp_body="link7",
        tcp_offset=(0, 0, 0.145),  # midpoint of the finger pads
        grip_act="gripper",
        grip_open=0.0,
        grip_closed=255.0,
        home=(0, -0.3, 0, 0.9, 0, 1.2, 0),
        workspace=((0.25, 0.8), (-0.45, 0.45), (0.02, 0.55)),  # TCP is ~2 cm above the fingertips
        notes=("7-DoF arm with a parallel gripper (max opening 8.5 cm). The tool center point is the middle of the "
               "finger pads; the fingertips reach about 2 cm below it, so keep z >= 0.02 near the table."),
    ),
    "so101": RobotDef(
        key="so101",
        name="SO-101 (LeRobot)",
        xml="robotstudio_so101/so101.xml",
        tcp_body="gripper",
        tcp_offset=(0, 0, 0),  # replaced by gripperframe site below
        arm_joints=5,
        grip_act="gripper",
        grip_open=1.2,
        grip_closed=-0.12,
        home=(0.073, -0.286, 0.275, 1.582, 1.6),
        workspace=((0.12, 0.34), (-0.25, 0.25), (0.0, 0.12)),
        max_step=0.008,
        rot_weight=0.5,
        yaw_free=False,
        notes=(
            "Small 5-DoF hobby arm with a one-sided jaw gripper (opens about 5 cm). "
            "It has no independent wrist yaw: the gripper's yaw follows the base rotation, "
            "so the yaw target is ignored."
        ),
    ),
}


def _pose6(pos, q) -> np.ndarray:
    w, x, y, z = q
    roll = math.atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y))
    pitch = math.asin(max(-1, min(1, 2 * (w * y - z * x))))
    yaw = math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
    return np.array([pos[0], pos[1], pos[2], roll, pitch, yaw])


def _footprint(p: "Prop") -> float:
    if p.kind in ("box", "crate"):
        return math.hypot(p.size[0], p.size[1])
    if p.kind in ("bin", "cabinet", "zone"):
        return math.hypot(p.size[0], p.size[1])
    if p.kind == "plate":
        return p.size[0]
    return p.size[0]


@dataclass
class Arm:
    label: str          # "" for single-arm scenes, else e.g. "left" / "right"
    prefix: str         # body/joint name prefix inside the compiled model
    rd: "RobotDef"
    base: tuple
    yaw: float
    tcp: int = -1
    grip: int = -1
    qadr: np.ndarray = None
    dadr: np.ndarray = None
    act: list = None
    jlo: np.ndarray = None
    jhi: np.ndarray = None


class Sim:
    """One robot + scene. Thread-safe via self.lock (physics runs on the agent thread)."""

    CONTROL_HZ = 10.0

    def __init__(self, scene: SceneSpec):
        self.scene = scene
        self.robot = ROBOTS[scene.robot]
        if scene.arms:
            self.arms = [Arm(lbl, f"{lbl[0]}_", ROBOTS[k], tuple(pos), float(yw)) for lbl, k, pos, yw in scene.arms]
        else:
            self.arms = [Arm("", "r_", self.robot, tuple(scene.robot_pos), 0.0)]
        self.prefixes = tuple(a.prefix for a in self.arms)
        self.lock = threading.RLock()
        self.model = self._build()
        self.data = mujoco.MjData(self.model)
        self._ik_data = mujoco.MjData(self.model)
        m = self.model
        for arm in self.arms:
            arm.tcp = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_SITE, arm.prefix + "tcp")
            assert arm.tcp >= 0
            arm.grip = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_ACTUATOR, arm.prefix + arm.rd.grip_act)
            jnts = [j for j in range(m.njnt)
                    if m.joint(j).name.startswith(arm.prefix) and m.jnt_type[j] == mujoco.mjtJoint.mjJNT_HINGE][: arm.rd.arm_joints]
            arm.qadr = np.array([m.jnt_qposadr[j] for j in jnts])
            arm.dadr = np.array([m.jnt_dofadr[j] for j in jnts])
            arm.act = []
            for j in jnts:
                for a in range(m.nu):
                    if m.actuator_trntype[a] == mujoco.mjtTrn.mjTRN_JOINT and m.actuator_trnid[a, 0] == j:
                        arm.act.append(a)
            assert len(arm.act) == len(jnts), (arm.act, jnts)
            arm.jlo = m.jnt_range[jnts, 0]
            arm.jhi = m.jnt_range[jnts, 1]
        a0 = self.arms[0]  # single-arm aliases used throughout the older code
        self.tcp, self.grip, self.jlo, self.jhi = a0.tcp, a0.grip, a0.jlo, a0.jhi
        self.prop_bodies = {p.name: mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, p.name) for p in scene.props}
        # extra bodies/sites whose pose Claude sees (drawer, handle)
        self.extra_bodies = {}
        self.extra_sites = {}
        for p in scene.props:
            if p.kind == "cabinet":
                self.extra_bodies[p.name + "_drawer"] = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, p.name + "_drawer")
                self.extra_sites[p.name + "_handle"] = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_SITE, p.name + "_handle")
        self.free_qadr = {}
        for p in scene.props:
            j = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, p.name + "_free")
            if j >= 0:
                self.free_qadr[p.name] = int(m.jnt_qposadr[j])
        self.targets = [None] * len(self.arms)  # per arm (pos, yaw, grip)
        self.layout_seed = None
        self._init_safety()
        self.reset()

    # ------------------------------------------------------------------ building
    def _build(self) -> mujoco.MjModel:
        sc, rd = self.scene, self.robot
        spec = mujoco.MjSpec()
        spec.option.timestep = 0.002
        spec.option.integrator = mujoco.mjtIntegrator.mjINT_IMPLICITFAST
        spec.option.cone = mujoco.mjtCone.mjCONE_ELLIPTIC
        spec.option.impratio = 10
        spec.option.noslip_iterations = 3
        spec.visual.global_.offwidth = 640
        spec.visual.global_.offheight = 480
        wb = spec.worldbody
        wb.add_light(pos=(0.5, -0.5, 2.0), dir=(0, 0.3, -1), diffuse=(0.8, 0.8, 0.8), castshadow=True)
        floor = wb.add_geom(type=mujoco.mjtGeom.mjGEOM_PLANE, size=(4, 4, 0.05), pos=(0, 0, FLOOR_Z),
                            rgba=(0.55, 0.55, 0.55, 1))
        floor.name = "floor"
        # table
        tx, ty, tz = sc.table
        hx, hy = sc.table_half
        tb = wb.add_body(name="table", pos=(tx, ty, tz))
        g = tb.add_geom(type=mujoco.mjtGeom.mjGEOM_BOX, size=(hx, hy, 0.02), pos=(0, 0, -0.02),
                        rgba=(0.62, 0.45, 0.30, 1), friction=(1.0, 0.01, 0.001))
        g.name = "table_top"  # contype 4: thin walls (contype 2) skip the table; their bottom disc carries them
        legh = (tz - FLOOR_Z - 0.04) / 2
        if legh > 0.01:
            for sx in (-1, 1):
                for sy in (-1, 1):
                    lg = tb.add_geom(type=mujoco.mjtGeom.mjGEOM_BOX, size=(0.025, 0.025, legh),
                                     pos=(sx * (hx - 0.05), sy * (hy - 0.05), -0.04 - legh),
                                     rgba=(0.25, 0.25, 0.27, 1))
                    lg.name = f"table_leg_{sx}_{sy}"
        # props
        for p in sc.props:
            self._add_prop(wb, p, tz)
        for p in sc.props:
            if p.kind == "cabinet":
                ex = spec.add_exclude()
                ex.bodyname1, ex.bodyname2 = p.name, p.name + "_drawer"
        for arm in self.arms:
            rd = arm.rd
            rspec = mujoco.MjSpec.from_file(str(MENAGERIE / rd.xml))
            for k in list(rspec.keys):
                rspec.delete(k)
            for b in rspec.bodies:
                b.gravcomp = 1.0  # arms in the real world run gravity compensation
            tcp_body = rspec.body(rd.tcp_body)
            if rd.key == "so101":
                gf = rspec.site("gripperframe")
                tcp_body.add_site(name="tcp", pos=gf.pos, quat=gf.quat, size=(0.005, 0, 0), group=4)
            else:
                tcp_body.add_site(name="tcp", pos=rd.tcp_offset, quat=rd.tcp_quat, size=(0.005, 0, 0), group=4)
            frame = wb.add_frame(pos=arm.base, quat=(math.cos(arm.yaw / 2), 0, 0, math.sin(arm.yaw / 2)))
            spec.attach(rspec, prefix=arm.prefix, frame=frame)
        return spec.compile()

    def _add_prop(self, wb, p: Prop, tz: float):
        qyaw = (math.cos(p.yaw / 2), 0, 0, math.sin(p.yaw / 2))
        pos = (p.pos[0], p.pos[1], tz + p.pos[2])
        b = wb.add_body(name=p.name, pos=pos, quat=qyaw)
        fr = (1.2, 0.01, 0.0005)
        if not p.fixed:
            b.add_freejoint(name=p.name + "_free")
        def geom(**kw):
            g = b.add_geom(friction=fr, condim=4, solref=(0.01, 1), **kw)
            return g
        if p.kind == "box":
            g = geom(type=mujoco.mjtGeom.mjGEOM_BOX, size=p.size, rgba=p.rgba, mass=p.mass)
        elif p.kind == "cyl":
            g = geom(type=mujoco.mjtGeom.mjGEOM_CYLINDER, size=p.size, rgba=p.rgba, mass=p.mass)
        elif p.kind == "sphere":
            # fruit: rolling friction so it settles instead of rolling forever
            g = b.add_geom(type=mujoco.mjtGeom.mjGEOM_SPHERE, size=p.size, rgba=p.rgba, mass=p.mass,
                           friction=(1.2, 0.02, 0.004), condim=6, solref=(0.01, 1))
        elif p.kind == "bin":
            # plastic bin: total mass = p.mass, plastic-on-wood friction so it can be pushed
            hx, hy, h, w = p.size
            bfr = (0.45, 0.005, 0.0001)
            def wall(**kw):
                return b.add_geom(friction=bfr, condim=3, solref=(0.01, 1), rgba=p.rgba, type=mujoco.mjtGeom.mjGEOM_BOX, **kw)
            wall(size=(hx, hy, w / 2), pos=(0, 0, w / 2), mass=p.mass * 0.4)
            for sx in (-1, 1):
                wall(size=(w / 2, hy, h / 2), pos=(sx * (hx - w / 2), 0, h / 2), mass=p.mass * 0.15)
            for sy in (-1, 1):
                wall(size=(hx, w / 2, h / 2), pos=(0, sy * (hy - w / 2), h / 2), mass=p.mass * 0.15)
        elif p.kind == "plate":
            r, h = p.size
            geom(type=mujoco.mjtGeom.mjGEOM_CYLINDER, size=(r * 0.75, h / 2), pos=(0, 0, h / 2), rgba=p.rgba, mass=p.mass)
            n = 16  # raised rim so round things stay on the plate
            for i in range(n):
                a = 2 * math.pi * i / n
                q = (math.cos(a / 2), 0, 0, math.sin(a / 2))
                geom(type=mujoco.mjtGeom.mjGEOM_BOX, size=(r * 0.13, r * math.sin(math.pi / n) * 1.1, h * 0.5),
                     pos=(r * 0.87 * math.cos(a), r * 0.87 * math.sin(a), h * 1.1), quat=q,
                     rgba=p.rgba, mass=p.mass / n)
        elif p.kind == "mug":
            r, hh = p.size  # outer radius, half height
            n = 10
            wall = 0.006
            geom(type=mujoco.mjtGeom.mjGEOM_CYLINDER, size=(r, 0.004), pos=(0, 0, 0.004), rgba=p.rgba, mass=p.mass * 0.3)
            for i in range(n):
                a = 2 * math.pi * i / n
                seg = r * math.sin(math.pi / n) * 1.05
                q = (math.cos(a / 2), 0, 0, math.sin(a / 2))
                geom(type=mujoco.mjtGeom.mjGEOM_BOX, size=(wall / 2, seg, hh),
                     pos=((r - wall / 2) * math.cos(a), (r - wall / 2) * math.sin(a), hh), quat=q,
                     rgba=p.rgba, mass=p.mass * 0.07)
            # handle
            geom(type=mujoco.mjtGeom.mjGEOM_BOX, size=(0.012, 0.005, hh * 0.6), pos=(r + 0.012, 0, hh), rgba=p.rgba, mass=0.005)
        elif p.kind == "crate":
            g = b.add_geom(type=mujoco.mjtGeom.mjGEOM_BOX, size=p.size, rgba=p.rgba, mass=p.mass,
                           friction=(0.5, 0.01, 0.0005), condim=4)
            g.name = p.name + "_crate"
        elif p.kind == "zone":
            # flat marker on the table, visual only (no collisions)
            g = b.add_geom(type=mujoco.mjtGeom.mjGEOM_BOX, size=(p.size[0], p.size[1], 0.0006), pos=(0, 0, 0.0006),
                           rgba=p.rgba, contype=0, conaffinity=0, mass=0)
            g.name = p.name + "_zone"
        elif p.kind == "cabinet":
            self._add_cabinet(b, p)
        else:
            raise ValueError(p.kind)

    def _add_cabinet(self, b, p: Prop):
        """Fixed cabinet opening toward the robot (-x) with one sliding drawer and a bar handle."""
        hx, hy, h = p.size  # outer half depth, half width, full height
        w = 0.01
        wood = p.rgba
        def box(body, name, size, pos, rgba=wood, mass=0.2):
            g = body.add_geom(type=mujoco.mjtGeom.mjGEOM_BOX, size=size, pos=pos, rgba=rgba, mass=mass,
                              friction=(0.8, 0.01, 0.0005), condim=3)
            g.name = name
        box(b, p.name + "_top", (hx, hy, w / 2), (0, 0, h - w / 2))
        box(b, p.name + "_back", (w / 2, hy, h / 2), (hx - w / 2, 0, h / 2))
        for sy in (-1, 1):
            box(b, p.name + f"_side{sy}", (hx, w / 2, h / 2), (0, sy * (hy - w / 2), h / 2))
        box(b, p.name + "_floor", (hx, hy, w / 2), (0, 0, w / 2))
        # drawer: open-top box sliding along -x
        dh = h - 2 * w - 0.012          # drawer height
        dx = hx - w                      # drawer half depth
        dy = hy - w - 0.004              # drawer half width
        d = b.add_body(name=p.name + "_drawer", pos=(-0.002, 0, w + 0.002))
        d.add_joint(name=p.name + "_slide", type=mujoco.mjtJoint.mjJNT_SLIDE, axis=(-1, 0, 0),
                    range=(0, 2 * dx * 0.85), damping=6.0, frictionloss=2.0, armature=0.05)
        dw = 0.006
        box(d, p.name + "_dfloor", (dx, dy, dw / 2), (0, 0, dw / 2), mass=0.1)
        box(d, p.name + "_dback", (dw / 2, dy, dh / 2), (dx - dw / 2, 0, dh / 2), mass=0.05)
        for sy in (-1, 1):
            box(d, p.name + f"_dside{sy}", (dx, dw / 2, dh / 2), (0, sy * (dy - dw / 2), dh / 2), mass=0.05)
        front = (0.55, 0.40, 0.25, 1)
        fx = -dx - 0.010 - 0.008  # front panel sits just outside the cabinet opening
        box(d, p.name + "_dfront", (0.008, hy - 0.002, (h - 2 * w) / 2), (fx, 0, (h - 2 * w) / 2 - 0.002), rgba=front, mass=0.08)
        # fill between drawer box and front panel
        box(d, p.name + "_dlip", (0.005, dy, dh / 2), (-dx - 0.005, 0, dh / 2), rgba=wood, mass=0.02)
        # bar handle 3 cm in front of the front panel, along y
        hz = (h - 2 * w) / 2
        hxp = fx - 0.008 - 0.085
        metal = (0.75, 0.76, 0.78, 1)
        g = d.add_geom(type=mujoco.mjtGeom.mjGEOM_CAPSULE, size=(0.006, 0.05), pos=(hxp, 0, hz),
                       quat=(0.7071068, 0.7071068, 0, 0), rgba=metal, mass=0.02, friction=(1.2, 0.01, 0.0005))
        g.name = p.name + "_handlebar"
        for sy in (-1, 1):
            box(d, p.name + f"_standoff{sy}", (0.0425, 0.004, 0.004), (fx - 0.008 - 0.0425, sy * 0.045, hz), rgba=metal, mass=0.005)
        d.add_site(name=p.name + "_handle", pos=(hxp, 0, hz), size=(0.005, 0, 0), group=4)

    # ------------------------------------------------------------------ state
    def tracked(self) -> list[str]:
        """Names of every pose Claude sees, in order."""
        return [p.name for p in self.scene.props] + list(self.extra_bodies) + list(self.extra_sites)

    def pose_of(self, name: str) -> np.ndarray:
        if name in self.prop_bodies:
            return self.prop_pose(name)
        if name in self.extra_bodies:
            b = self.extra_bodies[name]
            return _pose6(self.data.xpos[b], self.data.xquat[b])
        sid = self.extra_sites[name]
        q = np.zeros(4)
        mujoco.mju_mat2Quat(q, self.data.site_xmat[sid])
        return _pose6(self.data.site_xpos[sid], q)

    def _randomize(self, seed: int):
        """Jitter prop positions/yaws inside each prop's rand box, keeping footprints apart."""
        rng = np.random.default_rng(seed)
        placed = []  # (x, y, r)
        for p in self.scene.props:
            r = _footprint(p)
            base = np.array(p.pos[:2], float)
            if p.name not in self.free_qadr or not any(p.rand):
                placed.append((base[0], base[1], r))
                continue
            for _ in range(200):
                xy = base + rng.uniform(-1, 1, 2) * np.array(p.rand[:2])
                if all(np.hypot(xy[0] - x, xy[1] - y) > r + rr + 0.008 for x, y, rr in placed):
                    break
            yaw = p.yaw + rng.uniform(-1, 1) * p.rand[2]
            a = self.free_qadr[p.name]
            self.data.qpos[a:a + 2] = xy
            self.data.qpos[a + 3:a + 7] = (math.cos(yaw / 2), 0, 0, math.sin(yaw / 2))
            placed.append((xy[0], xy[1], r))

    def reset(self, seed: int | None = None):
        with self.lock:
            m, d = self.model, self.data
            mujoco.mj_resetData(m, d)
            d.eq_active[:] = 0
            self.layout_seed = seed
            if seed is not None:
                self._randomize(seed)
            for arm in self.arms:
                d.qpos[arm.qadr] = arm.rd.home
                d.ctrl[arm.act] = arm.rd.home
                d.ctrl[arm.grip] = arm.rd.grip_open
            mujoco.mj_forward(m, d)
            # settle
            for _ in range(200):
                mujoco.mj_step(m, d)
            for i in range(len(self.arms)):
                pos, yaw = self.tcp_pose(i)
                self.targets[i] = (pos.copy(), yaw, 1.0)

    @property
    def target(self):
        return self.targets[0]

    @target.setter
    def target(self, v):
        self.targets[0] = v

    def _is_robot(self, name: str) -> bool:
        return name.startswith(self.prefixes)

    def tcp_pose(self, a: int = 0):
        d = self.data
        arm = self.arms[a]
        pos = d.site_xpos[arm.tcp].copy()
        R = d.site_xmat[arm.tcp].reshape(3, 3)
        # yaw of the tool x-axis projected to the table plane
        yaw = math.atan2(R[1, 0], R[0, 0])
        if not arm.rd.yaw_free:
            return pos, 0.0
        # a parallel gripper is symmetric under 180 deg: report yaw in [-pi/2, pi/2]
        if yaw > math.pi / 2:
            yaw -= math.pi
        elif yaw < -math.pi / 2:
            yaw += math.pi
        return pos, yaw

    def gripper_state(self, a: int = 0) -> float:
        """Commanded gripper 0 (closed) .. 1 (open)."""
        arm = self.arms[a]
        rd = arm.rd
        c = self.data.ctrl[arm.grip]
        return float(np.clip((c - rd.grip_closed) / (rd.grip_open - rd.grip_closed), 0, 1))

    def prop_pose(self, name: str) -> np.ndarray:
        """[x, y, z, roll, pitch, yaw] in world frame (radians)."""
        b = self.prop_bodies[name]
        return _pose6(self.data.xpos[b], self.data.xquat[b])

    def holding(self, name: str) -> bool:
        """True when the prop touches both gripper sides or is lifted near the TCP."""
        b = self.prop_bodies[name]
        pp = self.data.xpos[b]
        for i, arm in enumerate(self.arms):
            tp = self.data.site_xpos[arm.tcp]
            near = np.linalg.norm(pp - tp) < 0.06 and pp[2] > self.scene.table[2] + 0.04
            if near and self.gripper_state(i) < 0.6:  # an open gripper next to an object is not holding it
                return True
        return False

    # ------------------------------------------------------------------ control
    def _down_rot(self, yaw: float) -> np.ndarray:
        """Tool frame pointing down (z = -world z) with x-axis at the given yaw."""
        c, s = math.cos(yaw), math.sin(yaw)
        x = np.array([c, s, 0.0])
        z = np.array([0.0, 0.0, -1.0])
        y = np.cross(z, x)
        return np.stack([x, y, z], axis=1)

    def solve_ik(self, pos, yaw, iters=60, seed=None, a: int = 0) -> np.ndarray:
        m, d = self.model, self._ik_data
        arm = self.arms[a]
        d.qpos[:] = (seed if seed is not None else self.data).qpos
        q = d.qpos[arm.qadr].copy()
        if arm.rd.key == "so101":
            yaw = math.atan2(pos[1] - arm.base[1], pos[0] - arm.base[0])
        Rt = self._down_rot(yaw)
        jacp = np.zeros((3, m.nv))
        jacr = np.zeros((3, m.nv))
        w = arm.rd.rot_weight
        for _ in range(iters):
            d.qpos[arm.qadr] = q
            mujoco.mj_kinematics(m, d)
            mujoco.mj_comPos(m, d)
            cur = d.site_xpos[arm.tcp]
            R = d.site_xmat[arm.tcp].reshape(3, 3)
            ep = np.asarray(pos) - cur
            Re = Rt @ R.T
            er = 0.5 * np.array([Re[2, 1] - Re[1, 2], Re[0, 2] - Re[2, 0], Re[1, 0] - Re[0, 1]])
            if arm.rd.key == "so101":
                # 5-dof: only ask the approach axis (site x) to point down; yaw follows the base pan.
                er = np.cross(R[:, 0], np.array([0, 0, -1.0]))
            if np.linalg.norm(ep) < 1e-4 and np.linalg.norm(er) < 1e-3:
                break
            mujoco.mj_jacSite(m, d, jacp, jacr, arm.tcp)
            J = np.vstack([jacp[:, arm.dadr], w * jacr[:, arm.dadr]])
            e = np.concatenate([ep, w * er])
            lam = 0.05
            dq = J.T @ np.linalg.solve(J @ J.T + lam**2 * np.eye(6), e)
            if arm.rd.key == "so101":
                # keep wrist roll near its neutral value (null-space-ish pull)
                dq[4] += 0.1 * (1.57 - q[4])
            dq = np.clip(dq, -0.3, 0.3)
            q = np.clip(q + dq, arm.jlo, arm.jhi)
        return q

    def workspace(self, a: int = 0):
        """World-frame (lo, hi) for arm a's TCP target (base offset applied; arms in a multi-arm cell face +x)."""
        arm = self.arms[a]
        lo = np.array([r[0] for r in arm.rd.workspace]) + [arm.base[0], arm.base[1], 0]
        hi = np.array([r[1] for r in arm.rd.workspace]) + [arm.base[0], arm.base[1], 0]
        if len(self.arms) > 1:  # keep both arms over the table, in front of their bases
            lo[0] = max(lo[0], arm.base[0] + 0.15)
        return lo, hi

    def _clip_ws(self, pos, a: int = 0):
        lo, hi = self.workspace(a)
        return np.clip(np.asarray(pos, float), lo + [0, 0, self.scene.table[2]], hi + [0, 0, self.scene.table[2]])

    def _apply(self, d, pos, yaw, grip, a: int = 0):
        """Write joint + gripper commands for a TCP target into MjData d."""
        arm = self.arms[a]
        q = self.solve_ik(pos, yaw, seed=d, a=a)
        d.ctrl[arm.act] = q
        rd = arm.rd
        d.ctrl[arm.grip] = rd.grip_closed + float(np.clip(grip, 0, 1)) * (rd.grip_open - rd.grip_closed)

    def set_target(self, pos, yaw, grip, a: int = 0):
        with self.lock:
            pos = self._clip_ws(pos, a)
            self.targets[a] = (pos, float(yaw), float(np.clip(grip, 0, 1)))
            self._apply(self.data, pos, yaw, grip, a)

    def hold(self):
        """Protective stop: command every arm to stay exactly where it is."""
        with self.lock:
            for i, arm in enumerate(self.arms):
                self.data.ctrl[arm.act] = self.data.qpos[arm.qadr]
                pos, yaw = self.tcp_pose(i)
                self.targets[i] = (pos, yaw, self.gripper_state(i))

    # ------------------------------------------------------------------ safety
    FENCE_MARGIN = 0.1524   # 6 inches outside every table edge
    FORCE_LIMIT = 60.0      # N, robot against fixed things (table, cabinet) or any contact on an arm link

    def _init_safety(self):
        m = self.model
        sc = self.scene
        cx, cy, _ = sc.table
        hx, hy = sc.table_half
        e = self.FENCE_MARGIN
        self.fence = (cx - hx - e, cx + hx + e, cy - hy - e, cy + hy + e)
        self.robot_geoms = np.array([g for g in range(m.ngeom) if self._is_robot(m.body(m.geom_bodyid[g]).name)])
        signs = np.array([[sx, sy, sz] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)], float)
        self._corner_signs = signs
        # bodies that cannot move (world, table, fixed cabinet): pushing them hard means pressing into the world
        # fixtures = anything that is not a free-floating prop (table, cabinet, drawer, world). Pressing hard on
        # a fixture means pushing into the world; free props (cubes, fruit) are squeezed and pushed on purpose.
        free = np.zeros(m.nbody, bool)
        for j in range(m.njnt):
            if m.jnt_type[j] == mujoco.mjtJoint.mjJNT_FREE:
                free[m.jnt_bodyid[j]] = True
        self.static_body = ~free
        for b in range(m.nbody):
            if self._is_robot(m.body(b).name):
                self.static_body[b] = False
        names = [m.body(b).name for b in range(m.nbody)]
        self.gripper_body = np.array([any(k in n for k in ("finger", "hand", "jaw", "gripper", "knuckle", "link7", "link_tcp")) and self._is_robot(n) for n in names])

    def fence_depth(self, d=None) -> tuple[float, str]:
        """How far (m) the robot sticks out past the fence, and which side. 0 when fully inside."""
        d = d or self.data
        m = self.model
        g = self.robot_geoms
        aabb = m.geom_aabb[g]  # center(3) + half(3) in geom frame
        R = d.geom_xmat[g].reshape(-1, 3, 3)
        c = d.geom_xpos[g] + np.einsum("nij,nj->ni", R, aabb[:, :3])
        offs = np.einsum("nij,knj->kni", R, self._corner_signs[:, None, :] * aabb[None, :, 3:])
        pts = (c[None] + offs).reshape(-1, 3)
        x0, x1, y0, y1 = self.fence
        over = np.stack([x0 - pts[:, 0], pts[:, 0] - x1, y0 - pts[:, 1], pts[:, 1] - y1], 1)
        k = np.unravel_index(np.argmax(over), over.shape)
        depth = float(max(0.0, over[k]))
        return depth, ["back (-x)", "front (+x)", "right (-y)", "left (+y)"][k[1]]

    def force_violation(self, d=None) -> str | None:
        """Net force the robot puts on each fixture (squeezes cancel out), plus any hard hit on an arm link."""
        d = d or self.data
        m = self.model
        f6 = np.zeros(6)
        net: dict[int, np.ndarray] = {}
        who: dict[int, str] = {}
        worst = None
        for i in range(d.ncon):
            c = d.contact[i]
            b1, b2 = m.geom_bodyid[c.geom1], m.geom_bodyid[c.geom2]
            r1, r2 = self._is_robot(m.body(b1).name), self._is_robot(m.body(b2).name)
            if r1 and r2:
                n1, n2 = m.body(b1).name, m.body(b2).name
                if n1[:2] != n2[:2]:  # two different arms touching
                    mujoco.mj_contactForce(m, d, i, f6)
                    if f6[0] > 5.0 and (worst is None or f6[0] > worst[0]):
                        worst = (f6[0], self._rname(n1), self._rname(n2))
                continue
            if r1 == r2:
                continue
            rb, ob = (b1, b2) if r1 else (b2, b1)
            mujoco.mj_contactForce(m, d, i, f6)
            if not self.gripper_body[rb] and f6[0] > self.FORCE_LIMIT:
                if worst is None or f6[0] > worst[0]:
                    worst = (f6[0], self._rname(m.body(rb).name), m.body(ob).name or "table")
            if self.static_body[ob]:
                fw = c.frame.reshape(3, 3).T @ f6[:3]  # force geom1 exerts on geom2, world frame
                fw = fw if ob == b2 else -fw          # force on the fixture
                net[ob] = net.get(ob, np.zeros(3)) + fw
                who[ob] = self._rname(m.body(rb).name)
        for ob, f in net.items():
            mag = float(np.linalg.norm(f))
            if mag > self.FORCE_LIMIT and (worst is None or mag > worst[0]):
                worst = (mag, who[ob], m.body(ob).name or "table")
        if worst:
            return f"{worst[1]} pushed on {worst[2]} with {worst[0]:.0f} N (limit {self.FORCE_LIMIT:.0f} N)"
        return None

    def _rname(self, name: str) -> str:
        """Readable robot body name: 'right_finger' (one arm) or 'left arm: right_finger' (two arms)."""
        for arm in self.arms:
            if name.startswith(arm.prefix):
                rest = name[len(arm.prefix):]
                return f"{arm.label} arm {rest}" if arm.label else rest
        return name

    def preflight(self, waypoints) -> str | None:
        """Simulate a planned motion on a copy of the world; return why it is unsafe, or None."""
        with self.lock:
            if not hasattr(self, "_pf"):
                self._pf = mujoco.MjData(self.model)
            pf = self._pf
            mujoco.mj_copyData(pf, self.model, self.data)
            start_depth, _ = self.fence_depth(pf)
        n = int(round(0.1 / self.model.opt.timestep))
        for k, w in enumerate(np.asarray(waypoints, float)):
            for a in range(len(self.arms)):
                x, y, z, yaw, g = w[5 * a:5 * a + 5]
                self._apply(pf, self._clip_ws((x, y, z), a), yaw, g, a)
            for s in range(n):
                mujoco.mj_step(self.model, pf)
                if s % 10 == 9:
                    depth, side = self.fence_depth(pf)
                    if depth > start_depth + 0.002:
                        return (f"the arm would cross the safety fence on the {side} side by {depth * 100:.1f} cm "
                                f"(waypoint {k + 1} of {len(waypoints)}). The fence is 15 cm outside the table edges.")
                    fv = self.force_violation(pf)
                    if fv:
                        return f"this motion would press too hard: {fv} (waypoint {k + 1} of {len(waypoints)})."
        return None

    def step_physics(self, seconds: float):
        with self.lock:
            n = int(round(seconds / self.model.opt.timestep))
            for _ in range(n):
                mujoco.mj_step(self.model, self.data)

    # ------------------------------------------------------------------ export for client
    def poses(self) -> np.ndarray:
        """float32 [nbody, 7] = pos(3) + quat wxyz(4) for every body."""
        with self.lock:
            return np.concatenate([self.data.xpos, self.data.xquat], axis=1).astype(np.float32)
