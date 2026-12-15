"""Claude Fleet server: MuJoCo sims + Claude agents server-side, poses streamed to the browser over WebSocket.

Run:  .venv/bin/python -m fleet.server --port 8765
"""

from __future__ import annotations

import os
import argparse
import asyncio
import base64
import json
import threading
import time
import traceback
from pathlib import Path

import mujoco
import numpy as np
from aiohttp import WSMsgType, web

from .agent import MODEL, MODELS, Operator, make_policy, run_instruction
from .recorder import Recorder
from .access import Access
from .budget import Ledger
from .embodiment import FleetEmbodiment
from .scenes import SCENES
from .sim import Sim

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
CAP = float(os.environ.get("FLEET_CAP", "14.0"))  # total API spend cap for this server (set per deployment)


def model_json(sim: Sim) -> dict:
    """Static geometry for the client: bodies, visual geoms, meshes (base64 float32/uint32)."""
    m = sim.model
    bodies = [{"name": m.body(i).name, "parent": int(m.body_parentid[i])} for i in range(m.nbody)]
    geoms, meshes = [], {}
    for g in range(m.ngeom):
        grp = int(m.geom_group[g])
        if grp > 2:  # collision-only geoms in Menagerie live in group 3
            continue
        if m.geom_rgba[g][3] == 0:
            continue
        mat = int(m.geom_matid[g])
        rgba = (m.mat_rgba[mat] if mat >= 0 else m.geom_rgba[g]).tolist()
        if mat >= 0 and m.geom_rgba[g].tolist() != [0.5, 0.5, 0.5, 1.0] and m.mat_rgba[mat].tolist() == [1, 1, 1, 1]:
            rgba = m.geom_rgba[g].tolist()
        body = int(m.geom_bodyid[g])
        bname = m.body(body).name
        entry = {
            "body": body,
            "type": int(m.geom_type[g]),
            "size": m.geom_size[g].round(5).tolist(),
            "pos": m.geom_pos[g].round(6).tolist(),
            "quat": m.geom_quat[g].round(6).tolist(),
            "rgba": [round(c, 4) for c in rgba],
            "name": m.geom(g).name,
            "robot": sim._is_robot(bname),
            "prop": next((p.name for p in sim.scene.props if p.name == bname), None),
            "kind": next((p.kind for p in sim.scene.props if bname == p.name or bname.startswith(p.name + "_")), None),
            "specular": float(m.mat_specular[mat]) if mat >= 0 else 0.5,
            "shininess": float(m.mat_shininess[mat]) if mat >= 0 else 0.5,
        }
        if m.geom_type[g] == mujoco.mjtGeom.mjGEOM_MESH:
            mid = int(m.geom_dataid[g])
            entry["mesh"] = mid
            if mid not in meshes:
                va, vn = m.mesh_vertadr[mid], m.mesh_vertnum[mid]
                fa, fn = m.mesh_faceadr[mid], m.mesh_facenum[mid]
                v = m.mesh_vert[va:va + vn].astype(np.float32)
                f = m.mesh_face[fa:fa + fn].astype(np.uint32)
                meshes[mid] = {
                    "v": base64.b64encode(v.tobytes()).decode(),
                    "f": base64.b64encode(f.tobytes()).decode(),
                }
        geoms.append(entry)
    rd, sc = sim.robot, sim.scene
    fence = {"x0": sim.fence[0], "x1": sim.fence[1], "y0": sim.fence[2], "y1": sim.fence[3], "margin": sim.FENCE_MARGIN}
    tcp = sim.tcp
    tcp_info = {"body": int(m.site_bodyid[tcp]), "pos": m.site_pos[tcp].round(5).tolist(),
                "quat": m.site_quat[tcp].round(6).tolist(),
                # approach axis in the site frame: z for Panda/xArm, x for the SO-101 gripperframe
                "approach": [1, 0, 0] if rd.key == "so101" else [0, 0, 1]}
    return {
        "fence": fence,
        "tcp": tcp_info,
        "bodies": bodies, "geoms": geoms, "meshes": {str(k): v for k, v in meshes.items()},
        "table": {"center": list(sc.table), "half": list(sc.table_half), "style": sc.table_color},
        "robot": rd.name, "robotKey": rd.key, "scene": sc.title, "sceneId": sc.id,
        "arms": [{"label": a.label, "robot": a.rd.key, "base": list(a.base)} for a in sim.arms],
        "props": [{"name": p.name, "kind": p.kind, "size": list(p.size), "rgba": list(p.rgba), "label": p.label,
                   **({"speed": sc.conveyor_speed} if p.kind == "conveyor" else {})}
                  for p in sc.props],
    }


class Unit:
    """One robot in the fleet."""

    def __init__(self, idx: int, scene_id: str, server: "FleetServer"):
        self.idx = idx
        self.scene = SCENES[scene_id]
        self.id = scene_id
        self.server = server
        self.sim = Sim(self.scene)
        self.emb = FleetEmbodiment(self.sim, on_frame=self.on_frame,
                                   on_safety=lambda e: self.event({"type": "chat", **e}))
        self.model_cache = None
        self.status = "idle"
        self.history: list[dict] = []  # chat transcript events for late joiners
        self.operator: Operator | None = None
        self.thread: threading.Thread | None = None
        self.policy = None  # one Claude conversation per robot, kept across instructions
        self.recorder: Recorder | None = None
        self.driver: str | None = None  # visitor IP currently controlling this robot
        self.model = MODEL  # Claude model for this robot's next conversation (one of MODELS)
        self.last_frame = 0.0
        self.lock = threading.Lock()  # guards the idle -> running claim (say/reset from several connections)

    def card(self) -> dict:
        return {
            "id": self.id, "idx": self.idx, "title": self.scene.title, "robot": (f"{len(self.sim.arms)} x " if len(self.sim.arms) > 1 else "") + self.sim.robot.name,
            "robotKey": self.sim.robot.key, "status": self.status, "model": self.model,
            "turns": self.policy.turns if self.policy else 0,
            "tasks": [{"id": t["id"], "label": t["label"], "prompt": t["prompt"]} for t in self.scene.tasks],
        }

    def on_frame(self):
        if self.recorder is not None:
            self.recorder.frame()
        now = time.monotonic()
        if now - self.last_frame < 1 / 40:
            return
        self.last_frame = now
        self.server.send_poses(self)

    def pose_bytes(self) -> bytes:
        hdr = np.array([self.idx], dtype=np.uint32).tobytes()
        return hdr + self.sim.poses().tobytes()

    def event(self, e: dict):
        e = {**e, "robot": self.id, "ts": time.time()}
        if self.recorder is not None and e.get("type") == "chat":
            self.recorder.event(e)
        self.history.append(e)
        self.history = self.history[-500:]
        self.server.broadcast(e)

    def say(self, text: str, ip: str = "local", notify=None):
        acc = self.server.access
        with self.lock:
            if self.status != "idle":
                if self.status == "running" and self.operator is not None and (not acc.public or ip == self.driver):
                    self.operator.q.put(text)  # steer the run in progress
                    self.event({"type": "chat", "kind": "user", "text": text, "live": True})
                else:
                    notify and notify("Someone else is driving this robot right now. Watch along, or try another robot.")
                return
            reason = acc.begin_run(ip)
            if reason:
                notify and notify(reason)
                return
            self.status = "starting"  # claimed: no second run can start on this robot
            self.driver = ip
        try:
            self.event({"type": "chat", "kind": "user", "text": text})
            self.start(text, None, ip)  # live runs are plain instructions: no task check, no early stop on "success"
        except Exception:
            traceback.print_exc()
            self.status, self.driver = "idle", None
            acc.end_run(ip)
            notify and notify("The robot could not start. Please try again.")

    def start(self, text: str, check, ip: str = "local"):
        acc = self.server.access
        self.driver = ip
        if self.policy is None:
            self.policy = make_policy(self.server.ledger, tag=self.id, model=self.model, pre_check=self.emb.pre_check,
                                     max_llm_calls=self.scene.max_llm_calls)
        pol = self.policy
        spent0 = pol.budget.spent
        cap = acc.per_ip_cap if acc.public else None
        self.operator = Operator(limit=(lambda: acc.spent(ip) + (pol.budget.spent - spent0) >= cap) if cap else None)
        self.status = "running"
        self.server.broadcast_fleet()
        self.recorder = Recorder(self.sim, {"scene": self.id, "robot": self.sim.robot.name, "model": self.model,
                                            "instruction": text, "layout_seed": self.sim.layout_seed,
                                            "turn": pol.turns + 1, "source": "live"})
        self.recorder.event({"type": "chat", "kind": "user", "text": text})

        def work():
            try:
                res = run_instruction(self.emb, pol, text, self.server.ledger,
                                      lambda e: self.event({"type": "chat", **e}), self.operator, check=check,
                                      max_seconds=self.scene.max_seconds)
            except Exception as exc:
                traceback.print_exc()
                res = {"status": "error", "error": str(exc), "success": None,
                       "cost": pol.budget.spent - spent0, "seconds": 0}  # charge what the run actually spent
            if acc.public:
                acc.charge(ip, res.get("cost", 0.0))
                if getattr(self.operator, "limited", False):
                    res["error"] = f"Stopped: this visitor reached the ${cap:.2f} demo limit."
            rec, self.recorder = self.recorder, None
            try:
                stamp = time.strftime("%Y%m%d-%H%M%S")
                rec.save(ROOT / "recordings" / self.id / f"{stamp}.json", res)
            except Exception:
                traceback.print_exc()
            with self.lock:
                self.status = "idle"
                self.driver = None
            acc.end_run(ip)
            self.event({"type": "chat", "kind": "end", **res})
            self.server.broadcast_fleet()
            self.server.send_auth(ip)

        self.thread = threading.Thread(target=work, daemon=True)
        self.thread.start()

    def stop(self):
        if self.operator:
            self.operator.stop = True

    def set_model(self, model: str) -> str | None:
        """Switch this robot's Claude model; starts a fresh conversation. Returns an error message, or None."""
        if model not in MODELS:
            return "Unknown model."
        with self.lock:
            if self.status != "idle":
                return "Wait for the current run to finish before switching models."
            if model == self.model:
                return None
            self.model = model
            self.policy = None  # the conversation belongs to the old model: start fresh
        self.event({"type": "chat", "kind": "model", "model": model, "label": MODELS[model]})
        self.server.broadcast_fleet()
        return None

    def reset(self, shuffle: bool = False) -> bool:
        with self.lock:
            if self.status != "idle":
                return False
            self.status = "resetting"
        try:
            self._reset(shuffle)
        finally:
            with self.lock:
                self.status = "idle"
        self.server.broadcast_fleet()
        return True

    def _reset(self, shuffle: bool):
        seed = int(time.time() * 1000) % 100000 if shuffle else None
        self.sim.reset(seed)
        self.policy = None  # new scene, new conversation
        self.history.clear()
        self.event({"type": "chat", "kind": "reset", "seed": seed})
        self.server.send_poses(self)


class FleetServer:
    MAX_CONNS_PER_IP = 8
    WATCH_PER_SEC = 2.0     # history replays are up to ~1 MB, so rate-limit them per connection
    MAX_BAD_HELLOS = 5      # wrong invite codes per connection before it is closed

    def __init__(self, dev: bool = False):
        self.ledger = Ledger(ROOT / "data" / "spend.json", cap=CAP)
        self.access = Access(ROOT, dev=dev)
        self.info: dict = {}  # ws -> {"ip", "control"}
        self.units = [Unit(i, sid, self) for i, sid in enumerate(SCENES)]
        self.by_id = {u.id: u for u in self.units}
        self.clients: dict[web.WebSocketResponse, str | None] = {}
        self.loop: asyncio.AbstractEventLoop | None = None
        self.ledger.listeners.append(lambda c: self.broadcast({"type": "budget", **self.budget()}))

    def budget(self):
        return {"spent": round(self.ledger.spent, 4), "cap": self.ledger.cap, "model": MODEL,
                "models": [{"id": k, "label": v} for k, v in MODELS.items()]}

    # thread-safe senders -------------------------------------------------
    def _send(self, ws, payload):
        async def go():
            try:
                if isinstance(payload, bytes):
                    await ws.send_bytes(payload)
                else:
                    await ws.send_str(payload)
            except Exception:
                pass
        if self.loop:
            asyncio.run_coroutine_threadsafe(go(), self.loop)

    def broadcast(self, obj: dict):
        s = json.dumps(obj)
        for ws in list(self.clients):
            self._send(ws, s)

    def broadcast_fleet(self):
        self.broadcast({"type": "fleet", "units": [u.card() for u in self.units], "budget": self.budget()})

    def auth_msg(self, ip: str, control: bool) -> str:
        a = self.access
        return json.dumps({"type": "auth", "public": a.public, "control": control,
                           "remaining": a.remaining(ip), "cap": a.per_ip_cap})

    def send_auth(self, ip: str):
        for ws, inf in list(self.info.items()):
            if inf["ip"] == ip:
                self._send(ws, self.auth_msg(ip, inf["control"]))

    def send_poses(self, unit: Unit):
        b = unit.pose_bytes()
        for ws, watching in list(self.clients.items()):
            if watching == unit.id:
                self._send(ws, b)

    # http ----------------------------------------------------------------
    async def index(self, request):
        return web.FileResponse(WEB / "index.html")

    async def model(self, request):
        u = self.by_id.get(request.match_info["id"])
        if u is None:
            raise web.HTTPNotFound()
        if u.model_cache is None:
            u.model_cache = json.dumps(model_json(u.sim))
        resp = web.Response(text=u.model_cache, content_type="application/json",
                            headers={"Cache-Control": "max-age=600"})
        resp.enable_compression()
        return resp

    def client_ip(self, request) -> str:
        fwd = request.headers.get("X-Forwarded-For")
        if fwd and request.remote in ("127.0.0.1", "::1"):  # only trust the header from the local Caddy proxy
            return fwd.split(",")[0].strip()
        return request.remote or "unknown"

    async def ws(self, request):
        if not self.access.origin_ok(request.headers.get("Origin")):
            return web.Response(status=403, text="origin not allowed")
        ip = self.client_ip(request)
        if self.access.public and sum(1 for i in self.info.values() if i["ip"] == ip) >= self.MAX_CONNS_PER_IP:
            return web.Response(status=429, text="too many connections")
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=1 << 16)
        await ws.prepare(request)
        self.clients[ws] = None
        self.info[ws] = {"ip": ip, "control": not self.access.public}
        await ws.send_str(json.dumps({"type": "fleet", "units": [u.card() for u in self.units], "budget": self.budget()}))
        await ws.send_str(self.auth_msg(ip, self.info[ws]["control"]))
        loop = asyncio.get_running_loop()

        def notify(text, robot=None):
            self._send(ws, json.dumps({"type": "notice", "robot": robot, "text": text}))
        bad_hellos = 0
        watch_tokens, watch_t = 3.0, time.monotonic()
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    data = json.loads(msg.data)
                except Exception:
                    continue
                t = data.get("type")
                if t == "hello":
                    ok = self.access.code_ok(str(data.get("code") or "")[:32], ip)
                    self.info[ws]["control"] = ok
                    await ws.send_str(self.auth_msg(ip, ok))
                    if not ok and self.access.public:
                        bad_hellos += 1
                        if bad_hellos >= self.MAX_BAD_HELLOS:
                            await ws.close()
                            break
                    continue
                u = self.by_id.get(data.get("id"))
                if u is None:
                    continue
                if t == "watch":
                    now = time.monotonic()
                    watch_tokens = min(3.0, watch_tokens + (now - watch_t) * self.WATCH_PER_SEC)
                    watch_t = now
                    if watch_tokens < 1:
                        continue
                    watch_tokens -= 1
                    self.clients[ws] = u.id
                    await ws.send_str(json.dumps({"type": "history", "robot": u.id, "events": u.history}))
                    await ws.send_bytes(u.pose_bytes())
                    continue
                if not self.info[ws]["control"]:
                    notify("This is a view-only link. You need an invite link to send commands.", u.id)
                    continue
                if t == "say":
                    text = str(data.get("text", "")).strip()[:1000]
                    if text:
                        await loop.run_in_executor(None, u.say, text, ip, lambda m: notify(m, u.id))
                elif t == "stop":
                    if not self.access.public or u.driver == ip:
                        u.stop()
                elif t == "model":
                    err = await loop.run_in_executor(None, u.set_model, str(data.get("model") or "")[:64])
                    if err:
                        notify(err, u.id)
                elif t in ("reset", "shuffle"):
                    if not await loop.run_in_executor(None, u.reset, t == "shuffle"):
                        notify("Wait for the current run to finish before resetting.", u.id)
        finally:
            self.clients.pop(ws, None)
            self.info.pop(ws, None)
        return ws

    def app(self):
        app = web.Application()
        app.router.add_get("/", self.index)
        app.router.add_get("/model/{id}.json", self.model)
        app.router.add_get("/ws", self.ws)
        app.router.add_static("/static", WEB)
        replay = ROOT / "site" / "replay"

        async def replay_index(request):
            return web.FileResponse(replay / "index.html")
        app.router.add_get("/replay/", replay_index)
        if replay.exists():
            app.router.add_static("/replay", replay)

        async def on_start(app):
            self.loop = asyncio.get_running_loop()
        app.on_startup.append(on_start)
        return app


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--dev", action="store_true", help="local open mode when data/access.json is absent")
    a = ap.parse_args()
    web.run_app(FleetServer(dev=a.dev).app(), host=a.host, port=a.port)


if __name__ == "__main__":
    main()
