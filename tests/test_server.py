"""Public server behaviour with Claude stubbed out: access control, one driver per robot, spend charging."""
import asyncio
import json
import threading
import time
from types import SimpleNamespace

import aiohttp
import pytest

import fleet.server as srvmod

ORIGIN = "https://aligned-by-default.github.io"


class FakeRuns:
    """Stands in for make_policy/run_instruction: no API, a configurable run length, optional crash."""

    def __init__(self):
        self.calls = 0
        self.delay = 0.4
        self.spend = 0.0
        self.crash = False
        self.lock = threading.Lock()
        self.models: list[str] = []  # model passed to each make_policy call

    def make_policy(self, ledger, tag, **kw):
        self.models.append(kw.get("model"))
        return SimpleNamespace(budget=SimpleNamespace(spent=0.0), turns=0, carry=True)

    def run_instruction(self, emb, pol, text, ledger, emit, operator, **kw):
        with self.lock:
            self.calls += 1
        t0 = time.time()
        while time.time() - t0 < self.delay and not operator.stop:
            time.sleep(0.02)
        pol.budget.spent += self.spend
        if self.crash:
            raise RuntimeError("boom")
        return {"status": "done", "error": None, "success": False, "cost": self.spend, "seconds": self.delay, "turn": 1}




@pytest.fixture
def server(tmp_path, monkeypatch):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "access.json").write_text(json.dumps({
        "codes": ["goodcode"], "per_ip_cap": 5.0, "runs_per_hour_per_ip": 50, "allowed_origins": [ORIGIN]}))
    fake = FakeRuns()
    monkeypatch.setattr(srvmod, "ROOT", tmp_path)
    monkeypatch.setattr(srvmod, "make_policy", fake.make_policy)
    monkeypatch.setattr(srvmod, "run_instruction", fake.run_instruction)
    s = srvmod.FleetServer()
    s.fake = fake
    return s


async def connect(client, ip="10.0.0.1", code=None, origin=ORIGIN):
    ws = await client.ws_connect("/ws", headers={"Origin": origin, "X-Forwarded-For": ip})
    msgs = []
    if code is not None:
        await ws.send_str(json.dumps({"type": "hello", "code": code}))
    return ws, msgs


async def read_until(ws, pred, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        msg = await asyncio.wait_for(ws.receive(), max(0.05, end - time.time()))
        if msg.type != aiohttp.WSMsgType.TEXT:
            if msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.CLOSING):
                return None
            continue
        d = json.loads(msg.data)
        if pred(d):
            return d
    raise AssertionError("expected message never arrived")


def test_missing_access_file_refuses_to_start(tmp_path, monkeypatch):
    monkeypatch.setattr(srvmod, "ROOT", tmp_path)
    with pytest.raises(Exception, match="access.json"):
        srvmod.FleetServer()


async def test_bad_origin_rejected(server, aiohttp_client):
    client = await aiohttp_client(server.app())
    with pytest.raises(aiohttp.WSServerHandshakeError) as e:
        await client.ws_connect("/ws", headers={"Origin": "https://evil.example"})
    assert e.value.status == 403


async def test_unknown_model_is_404(server, aiohttp_client):
    client = await aiohttp_client(server.app())
    assert (await client.get("/model/nope.json")).status == 404


async def test_watcher_cannot_instruct(server, aiohttp_client):
    client = await aiohttp_client(server.app())
    ws, _ = await connect(client)
    await ws.send_str(json.dumps({"type": "say", "id": "sort", "text": "pick up the red cube"}))
    note = await read_until(ws, lambda d: d.get("type") == "notice")
    assert "view-only" in note["text"]
    assert server.fake.calls == 0


async def test_wrong_codes_close_the_connection(server, aiohttp_client):
    client = await aiohttp_client(server.app())
    ws, _ = await connect(client, ip="10.0.0.9")
    for i in range(srvmod.FleetServer.MAX_BAD_HELLOS):
        await ws.send_str(json.dumps({"type": "hello", "code": f"bad{i}"}))
    assert await read_until(ws, lambda d: False, timeout=3.0) is None  # closed by the server


async def test_driver_runs_and_others_cannot_stop_it(server, aiohttp_client):
    server.fake.delay = 6.0  # long enough to outlast a slow CI box; the driver stops it at the end
    client = await aiohttp_client(server.app())
    a, _ = await connect(client, ip="10.0.0.1", code="goodcode")
    await read_until(a, lambda d: d.get("type") == "auth" and d["control"])
    b, _ = await connect(client, ip="10.0.0.2", code="goodcode")
    await read_until(b, lambda d: d.get("type") == "auth" and d["control"])
    await a.send_str(json.dumps({"type": "say", "id": "sort", "text": "go"}))
    await read_until(a, lambda d: d.get("type") == "fleet" and any(u["id"] == "sort" and u["status"] == "running" for u in d["units"]))
    await b.send_str(json.dumps({"type": "stop", "id": "sort"}))
    await b.send_str(json.dumps({"type": "say", "id": "sort", "text": "me too"}))
    note = await read_until(b, lambda d: d.get("type") == "notice")
    assert "Someone else is driving" in note["text"]
    assert server.by_id["sort"].operator.stop is False  # b's stop was ignored
    assert server.fake.calls == 1
    await a.send_str(json.dumps({"type": "stop", "id": "sort"}))
    await read_until(a, lambda d: d.get("kind") == "end")


async def test_one_run_per_visitor_across_robots(server, aiohttp_client):
    server.fake.delay = 6.0
    client = await aiohttp_client(server.app())
    a, _ = await connect(client, ip="10.0.0.3", code="goodcode")
    await read_until(a, lambda d: d.get("type") == "auth" and d["control"])
    await a.send_str(json.dumps({"type": "say", "id": "sort", "text": "go"}))
    await read_until(a, lambda d: d.get("type") == "fleet" and any(u["id"] == "sort" and u["status"] == "running" for u in d["units"]))
    await a.send_str(json.dumps({"type": "say", "id": "desk", "text": "go too"}))
    note = await read_until(a, lambda d: d.get("type") == "notice")
    assert "already have a run" in note["text"]
    assert server.fake.calls == 1
    await a.send_str(json.dumps({"type": "stop", "id": "sort"}))
    await read_until(a, lambda d: d.get("kind") == "end")


def test_simultaneous_starts_on_one_robot(server):
    server.fake.delay = 1.0
    unit = server.by_id["desk"]
    notes = []
    barrier = threading.Barrier(4)

    def go(ip):
        barrier.wait()
        unit.say("pick it up", ip, notes.append)

    threads = [threading.Thread(target=go, args=(f"10.1.0.{i}",)) for i in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    time.sleep(0.2)
    assert server.fake.calls == 1
    assert len(notes) == 3 and all("Someone else is driving" in n for n in notes)
    unit.thread.join(5)
    assert unit.status == "idle"


def test_crashed_run_still_charges_the_visitor(server):
    server.fake.delay = 0.1
    server.fake.spend = 0.42
    server.fake.crash = True
    unit = server.by_id["desk"]
    unit.say("pick it up", "10.2.0.1", lambda m: None)
    unit.thread.join(5)
    assert server.access.spent("10.2.0.1") == pytest.approx(0.42)
    assert unit.status == "idle" and "10.2.0.1" not in server.access.active


def unit_card(msg, rid):
    return next(u for u in msg["units"] if u["id"] == rid)


async def test_model_switch_updates_card_and_resets_conversation(server, aiohttp_client):
    unit = server.by_id["desk"]
    unit.policy = server.fake.make_policy(None, "desk")  # an existing conversation
    client = await aiohttp_client(server.app())
    a, _ = await connect(client, ip="10.3.0.1", code="goodcode")
    await read_until(a, lambda d: d.get("type") == "auth" and d["control"])
    w, _ = await connect(client, ip="10.3.0.2")  # a view-only watcher sees the change too
    first = await read_until(w, lambda d: d.get("type") == "fleet")
    assert unit_card(first, "desk")["model"] == srvmod.MODEL
    assert {m["id"] for m in first["budget"]["models"]} >= {"claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"}
    await w.send_str(json.dumps({"type": "watch", "id": "desk"}))
    await a.send_str(json.dumps({"type": "model", "id": "desk", "model": "claude-haiku-5-5"}))
    ev = await read_until(w, lambda d: d.get("type") == "chat" and d.get("kind") == "model")
    assert ev["model"] == "claude-haiku-5-5" and ev["label"] == "Haiku 5.5"
    fl = await read_until(w, lambda d: d.get("type") == "fleet" and unit_card(d, "desk")["model"] == "claude-haiku-5-5")
    assert unit_card(fl, "desk")["turns"] == 0
    assert unit.policy is None and unit.model == "claude-haiku-5-5"
    assert server.by_id["sort"].model == srvmod.MODEL  # per robot


async def test_unknown_model_rejected(server, aiohttp_client):
    client = await aiohttp_client(server.app())
    a, _ = await connect(client, ip="10.3.0.3", code="goodcode")
    await read_until(a, lambda d: d.get("type") == "auth" and d["control"])
    await a.send_str(json.dumps({"type": "model", "id": "desk", "model": "claude-mythical-9"}))
    note = await read_until(a, lambda d: d.get("type") == "notice")
    assert "Unknown model" in note["text"]
    assert server.by_id["desk"].model == srvmod.MODEL


async def test_view_only_cannot_switch_model(server, aiohttp_client):
    client = await aiohttp_client(server.app())
    w, _ = await connect(client, ip="10.3.0.4")
    await w.send_str(json.dumps({"type": "model", "id": "desk", "model": "claude-sonnet-5-5"}))
    note = await read_until(w, lambda d: d.get("type") == "notice")
    assert "view-only" in note["text"]
    assert server.by_id["desk"].model == srvmod.MODEL


async def test_model_switch_refused_while_running(server, aiohttp_client):
    server.fake.delay = 6.0
    client = await aiohttp_client(server.app())
    a, _ = await connect(client, ip="10.3.0.5", code="goodcode")
    await read_until(a, lambda d: d.get("type") == "auth" and d["control"])
    await a.send_str(json.dumps({"type": "say", "id": "sort", "text": "go"}))
    await read_until(a, lambda d: d.get("type") == "fleet" and unit_card(d, "sort")["status"] == "running")
    pol = server.by_id["sort"].policy
    await a.send_str(json.dumps({"type": "model", "id": "sort", "model": "claude-sonnet-5-5"}))
    note = await read_until(a, lambda d: d.get("type") == "notice")
    assert "finish" in note["text"]
    assert server.by_id["sort"].model == srvmod.MODEL and server.by_id["sort"].policy is pol
    await a.send_str(json.dumps({"type": "stop", "id": "sort"}))
    await read_until(a, lambda d: d.get("kind") == "end")


def test_chosen_model_reaches_make_policy_and_recording(server):
    server.fake.delay = 0.05
    unit = server.by_id["desk"]
    assert unit.set_model("claude-sonnet-5-5") is None
    unit.say("pick it up", "10.4.0.1", lambda m: None)
    unit.thread.join(5)
    assert server.fake.models == ["claude-sonnet-5-5"]
    rec = json.loads(next((srvmod.ROOT / "recordings" / "desk").glob("*.json")).read_text())
    assert rec["model"] == "claude-sonnet-5-5"
