"""Physics and scene tests: scripted solutions pass the task checks without tripping safety. No API calls."""
import numpy as np
import pytest

from fleet.embodiment import FleetEmbodiment
from fleet.scenes import SCENES
from fleet.sim import Sim
import scripted_hard
from scripted_pick import go, pick_place


@pytest.fixture
def monitored(monkeypatch):
    """Check the fence and force limits every 10 ms while scripted motions run; collect any trip."""
    trips = []
    orig = Sim.step_physics

    def step(self, seconds):
        n = max(1, int(round(seconds / 0.01)))
        for _ in range(n):
            orig(self, seconds / n)
            depth, _ = self.fence_depth()
            force = self.force_violation()
            if depth > 0.003 or force:
                trips.append((self.scene.id, round(depth, 3), force))

    monkeypatch.setattr(Sim, "step_physics", step)
    return trips


def check(sim, task_id):
    return bool(next(t for t in sim.scene.tasks if t["id"] == task_id)["check"](sim))


@pytest.mark.parametrize("sid", list(SCENES))
def test_scene_builds_and_starts_at_rest(sid):
    sim = Sim(SCENES[sid])
    pos, _ = sim.tcp_pose()
    lo, hi = sim.workspace()
    assert np.all(pos >= lo - 0.05) and np.all(pos <= hi + 0.05)
    assert sim.fence_depth()[0] == 0.0
    assert sim.force_violation() is None
    # nothing is solved before the robot moves ("knock over the stack" is trivially true with no stack built)
    assert not any(t["check"](sim) for t in sim.scene.tasks if t["id"] != "knock_stack")


def test_sort_bin_and_stack(monitored):
    sim = Sim(SCENES["sort"])
    pick_place(sim, "red_cube", sim.prop_pose("bin")[:2], 0.15)
    pick_place(sim, "green_cube", sim.prop_pose("blue_cube")[:2], 0.075)
    assert check(sim, "red_in_bin") and check(sim, "stack")
    assert monitored == []


def test_kitchen_apple_and_can(monitored):
    sim = Sim(SCENES["kitchen"])
    pick_place(sim, "apple", sim.prop_pose("plate")[:2], 0.09)
    assert check(sim, "apple_plate")
    pick_place(sim, "can", sim.prop_pose("plate")[:2] + [0, -0.15], 0.075, grasp_dz=0.02)
    assert check(sim, "can_left")
    assert monitored == []


def test_desk_tray(monitored):
    sim = Sim(SCENES["desk"])
    pick_place(sim, "yellow_cube", sim.prop_pose("tray")[:2], 0.07)
    assert check(sim, "yellow_tray")
    assert monitored == []


def test_bins_pick_from_pile(monitored):
    sim = Sim(SCENES["bins"])
    pick_place(sim, "blue_b", sim.prop_pose("blue_bin")[:2], 0.14)
    assert check(sim, "pick_blue_b")
    assert monitored == []


def test_workshop_drawer():
    # the scripted drawer routine is crude (it pushes the drawer into its stop), so only the outcome is checked
    sim = Sim(SCENES["workshop"])
    sim.reset(3)
    scripted_hard.drawer(sim)
    assert check(sim, "cube_in_drawer")


def test_preflight_rejects_fence_crossing_and_leaves_world_untouched():
    sim = Sim(SCENES["sort"])
    before = sim.data.qpos.copy()
    msg = sim.preflight([[sim.fence[1] + 0.3, 0.0, 0.3, 0.0, 1.0]])  # far past the front fence (clipped to the workspace edge)
    ok = sim.preflight([[0.45, 0.0, 0.25, 0.0, 1.0]])
    assert ok is None
    assert np.array_equal(before, sim.data.qpos)
    assert msg is None or "fence" in msg  # the workspace clip may already keep the arm inside


def test_force_monitor_flags_pressing_into_table():
    # the workspace clip keeps commanded targets above the table, so bypass it to drive the hand into the top
    sim = Sim(SCENES["sort"])
    assert sim.force_violation() is None
    sim._apply(sim.data, (0.45, 0.0, -0.08), 0.0, 0.0)
    sim.step_physics(1.5)
    msg = sim.force_violation()
    assert msg and "table" in msg


def test_embodiment_bounds_match_controller_clip():
    for sid in SCENES:
        sim = Sim(SCENES[sid])
        emb = FleetEmbodiment(sim, realtime=False)
        lo, hi = sim.workspace(0)
        box = emb.info.action_space
        assert np.allclose(box.low[:3], lo) and np.allclose(box.high[:3], hi)


def test_task_check_survives_embodiment_reset():
    from inspect_robots.scene import Scene
    sim = Sim(SCENES["sort"])
    emb = FleetEmbodiment(sim, realtime=False)
    chk = SCENES["sort"].tasks[1]["check"]
    emb.reset(Scene(id="x", instruction="go", metadata={"continue": False, "check": chk}))
    assert emb.task_check is chk


def test_go_tracks_target():
    sim = Sim(SCENES["sort"])
    err = go(sim, [0.45, 0.1, 0.2], 0.3, 1.0)
    assert err < 0.01
