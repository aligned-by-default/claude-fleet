"""inspect-robots Embodiment wrapping a fleet Sim: state-only (6-DoF poses), no cameras."""

from __future__ import annotations

import math
import time
from typing import Callable

import numpy as np
from inspect_robots.embodiment import (
    PRIVILEGED_SUCCESS,
    RESETTABLE,
    SELF_PACED,
    EmbodimentInfo,
)
from inspect_robots.scene import Scene
from inspect_robots.spaces import ActionSemantics, Box, ObservationSpace, StateField, StateSpec
from inspect_robots.types import Action, Observation, StepResult

from .sim import Sim

YAW_LIM = math.pi / 2


class FleetEmbodiment:
    def __init__(self, sim: Sim, on_frame: Callable[[], None] | None = None, realtime: bool = True,
                 on_safety: Callable[[dict], None] | None = None):
        self.sim = sim
        self.on_frame = on_frame or (lambda: None)
        self.on_safety = on_safety or (lambda e: None)
        self.stopped: str | None = None
        self.realtime = realtime
        rd, sc = sim.robot, sim.scene
        low, high, max_step, labels = [], [], [], []
        for a, arm in enumerate(sim.arms):
            lo, hi = sim.workspace(a)  # the same bounds _clip_ws enforces
            yf = arm.rd.yaw_free
            low += [lo[0], lo[1], lo[2], -YAW_LIM if yf else 0.0, 0.0]
            high += [hi[0], hi[1], hi[2], YAW_LIM if yf else 0.0, 1.0]
            ms = arm.rd.max_step
            max_step += [ms, ms, ms, 0.15 if yf else None, 0.25]
            pre = f"{arm.label}_" if arm.label else ""
            labels += [pre + k for k in ("x", "y", "z", "yaw", "gripper")]
        low, high = np.array(low), np.array(high)
        self.n_arms = len(sim.arms)
        dim = 5 * self.n_arms
        fields = [StateField("eef_pose", (dim,), "m/rad")] + [
            StateField(f"{n}_pose", (6,), "m/rad") for n in sim.tracked()
        ]
        self.task_check = None
        self.info = EmbodimentInfo(
            name=f"{rd.key}-{sc.id}",
            action_space=Box(
                shape=(dim,), low=low, high=high,
                semantics=ActionSemantics(
                    control_mode="eef_abs_pose", rotation_repr="none", gripper="continuous",
                    frame="world", dim_labels=tuple(labels), max_step=tuple(max_step),
                ),
            ),
            observation_space=ObservationSpace(
                cameras=(), state_keys=frozenset(f.key for f in fields), state=StateSpec(tuple(fields)),
            ),
            control_hz=Sim.CONTROL_HZ,
            is_simulated=True,
            capabilities=frozenset({RESETTABLE, SELF_PACED, PRIVILEGED_SUCCESS}),
            docs=self._docs(),
        )

    def _docs(self) -> str:
        sim, rd, sc = self.sim, self.sim.robot, self.sim.scene
        props = "\n".join(f"  - {p.name}: {p.label}" for p in sc.props)
        yaw = (
            "yaw (rad) rotates the gripper about the vertical axis; yaw=0 means the fingers close along world y. "
            "For a box, match its yaw modulo 90 degrees so the fingers meet flat faces."
            if rd.yaw_free else
            "This arm cannot choose yaw (pinned at 0); the gripper always faces outward from the base."
        )
        if len(sim.arms) > 1:
            arms_txt = "; ".join(f"{a.label} arm base at ({a.base[0]:.2f}, {a.base[1]:.2f})" for a in sim.arms)
            head = (f"Robots: {len(sim.arms)} x {rd.name} in the '{sc.title}' scene ({arms_txt}). {rd.notes}\n"
                    "You control both arms at once. Each action / waypoint has 5 numbers per arm, in the order "
                    + ", ".join(a.label for a in sim.arms) + ": [x, y, z, yaw, gripper] for each. An arm you do not "
                    "want to move must repeat its current values. The arms can collide with each other, so keep them "
                    "apart (for example, one works while the other waits up and out of the way).\n"
                    "  state[eef_pose] = the same layout: [x, y, z, yaw, gripper] of each arm's tool center point "
                    "(the point midway between the fingertips) and its commanded gripper opening.\n")
            frame = "World frame: origin on the table edge midway between the two arm bases; "
        else:
            head = (f"Robot: {rd.name} in the '{sc.title}' scene. {rd.notes}\n"
                    "  state[eef_pose] = [x, y, z, yaw, gripper] of the tool center point (the point midway between the "
                    "fingertips) and the commanded gripper opening.\n")
            frame = "World frame: origin at the robot base on the table top; "
        return (
            head +
            f"Scene: {sc.description}\n"
            "You get NO camera images. Instead every observation lists exact 6-DoF poses from the simulator.\n"
            "  state[<object>_pose] = [x, y, z, roll, pitch, yaw] of each object (meters, radians); for boxes, "
            "cubes, spheres and cans z is the center, for bins, trays, plates, zones and the cabinet it is the base.\n"
            + frame + "+x forward away from the robot, +y to the "
            "robot's left, +z up. The table top is z = 0, so an object's z is the height of its center.\n"
            f"Objects:\n{props}\n"
            "Control: move_to sets an absolute target for the tool center point; the gripper always points "
            f"straight down. gripper 1.0 = fully open, 0.0 = closed (squeezing). {yaw}\n"
            "Physics is real (friction, gravity, contacts): things fall if released in the air and get pushed if "
            "you collide with them. Approach from above, open before descending, and close the gripper at the "
            "object's center height (for tall objects, a few cm below the top) in a separate move before lifting.\n"
            f"Safety fence: a software boundary (nothing physical) runs 15 cm (6 in) outside the table edges, "
            f"at x in [{sim.fence[0]:.2f}, {sim.fence[1]:.2f}] and y in [{sim.fence[2]:.2f}, {sim.fence[3]:.2f}]. No part of the "
            "robot may cross it. The robot also may not "
            f"push on the table or other fixed things (cabinet, drawer) with more than {sim.FORCE_LIMIT:.0f} N; squeezing an "
            "object in the gripper is fine. Every move is simulated before it runs and rejected with the reason if it would "
            "break either rule; if it happens anyway the robot makes a protective stop and the run ends."
        )

    # ------------------------------------------------------------------ protocol
    def reset(self, scene: Scene, *, seed: int | None = None) -> Observation:
        if not scene.metadata.get("continue", False):
            self.sim.reset(scene.metadata.get("layout_seed"))
            self.on_frame()
        self.task_check = scene.metadata.get("check")
        return self._observe(scene.instruction)

    def step(self, action: Action) -> StepResult:
        sim = self.sim
        act = np.asarray(action.data, dtype=float)
        for a, arm in enumerate(sim.arms):
            x, y, z, yaw, g = act[5 * a:5 * a + 5]
            # hard speed cap, enforced here whatever the policy sends
            p0, yaw0, g0 = sim.targets[a]
            ms = arm.rd.max_step * 1.05
            d = np.array([x, y, z]) - p0
            n = float(np.linalg.norm(d))
            if n > ms:
                x, y, z = p0 + d * (ms / n)
            yaw = yaw0 + float(np.clip(yaw - yaw0, -0.16, 0.16))
            sim.set_target((x, y, z), yaw, g, a)
        dt = 1.0 / Sim.CONTROL_HZ
        sub = 3
        start_depth, _ = sim.fence_depth()
        for _ in range(sub):
            t0 = time.monotonic()
            sim.step_physics(dt / sub)
            self.on_frame()
            # runtime monitor: protective stop on a fence crossing or a hard push into a fixture
            depth, side = sim.fence_depth()
            reason = None
            if depth > start_depth + 0.003:
                reason = f"Protective stop: the arm crossed the safety fence on the {side} side by {depth * 100:.1f} cm."
            else:
                fv = sim.force_violation()
                if fv:
                    reason = f"Protective stop: {fv}."
            if reason:
                sim.hold()
                self.stopped = reason
                self.on_safety({"kind": "safety", "stage": "stop", "text": reason})
                return StepResult(observation=self._observe(None), reward=0.0, terminated=True,
                                  termination_reason="protective_stop", truncated=False,
                                  info={"success": False, "safety": reason})
            if self.realtime:
                time.sleep(max(0.0, dt / sub - (time.monotonic() - t0)))
        ok = bool(self.task_check(sim)) if self.task_check else False
        return StepResult(
            observation=self._observe(None), reward=float(ok), terminated=False,
            termination_reason=None, truncated=False, info={"success": ok},
        )

    def pre_check(self, waypoints) -> str | None:
        """inspect-robots motion pre-check: simulate the move on a copy of the world first."""
        msg = self.sim.preflight(waypoints)
        if msg:
            self.on_safety({"kind": "safety", "stage": "preflight", "text": "Move rejected before running: " + msg})
        return msg

    def close(self) -> None:
        return None

    def _observe(self, instruction: str | None) -> Observation:
        sim = self.sim
        with sim.lock:
            ee = []
            for a in range(len(sim.arms)):
                pos, yaw = sim.tcp_pose(a)
                ee += [pos[0], pos[1], pos[2], yaw, sim.gripper_state(a)]
            state = {"eef_pose": np.array(ee)}
            for n in sim.tracked():
                state[f"{n}_pose"] = sim.pose_of(n)
        return Observation(state=state, instruction=instruction, state_time=float(sim.data.time))
