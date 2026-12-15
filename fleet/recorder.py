"""Records a run as compact pose frames + transcript events on the simulation clock, for replay."""

from __future__ import annotations

import base64
import json
import time
from pathlib import Path

import numpy as np

from .sim import Sim

FPS = 30.0


class Recorder:
    def __init__(self, sim: Sim, meta: dict):
        self.sim = sim
        self.meta = dict(meta)
        self.t0 = float(sim.data.time)
        self.frames: list[np.ndarray] = []
        self.events: list[dict] = []
        self.last = -1.0
        self.frame(force=True)

    def now(self) -> float:
        return float(self.sim.data.time) - self.t0

    def frame(self, force: bool = False):
        t = self.now()
        if force or t - self.last >= 1 / FPS - 1e-6:
            self.last = t
            self.frames.append(self.sim.poses().copy())

    def event(self, e: dict):
        e = {k: v for k, v in e.items() if k not in ("robot", "ts", "type")}
        e["st"] = round(self.now(), 3)
        e["f"] = len(self.frames) - 1
        self.events.append(e)

    def save(self, path: Path, result: dict) -> Path:
        self.frame(force=True)
        arr = np.stack(self.frames)  # [F, B, 7]
        q = np.empty(arr.shape, dtype=np.int16)
        q[..., :3] = np.clip(np.round(arr[..., :3] * 10000), -32767, 32767)  # 0.1 mm
        q[..., 3:] = np.clip(np.round(arr[..., 3:] * 32767), -32767, 32767)
        out = {
            **self.meta,
            "result": result,
            "fps": FPS,
            "nframes": int(arr.shape[0]),
            "nbody": int(arr.shape[1]),
            "frames": base64.b64encode(q.tobytes()).decode(),
            "events": self.events,
            "recorded": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(out))
        return path
