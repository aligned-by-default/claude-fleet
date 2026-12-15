"""Access control and spend ledger: the guards on the public server. No API calls."""
import json
import threading

import httpx
import pytest

from fleet.access import Access, AccessConfigMissing
from fleet.budget import BudgetExceeded, BudgetTransport, Ledger


def make_access(tmp_path, **cfg):
    (tmp_path / "data").mkdir(exist_ok=True)
    base = {"codes": ["goodcode"], "per_ip_cap": 1.0, "runs_per_hour_per_ip": 3,
            "allowed_origins": ["https://aligned-by-default.github.io"]}
    (tmp_path / "data" / "access.json").write_text(json.dumps({**base, **cfg}))
    return Access(tmp_path)


def test_missing_config_refuses_public_mode(tmp_path):
    with pytest.raises(AccessConfigMissing):
        Access(tmp_path)
    assert Access(tmp_path, dev=True).public is False


def test_codes_and_origins(tmp_path):
    a = make_access(tmp_path)
    assert a.code_ok("goodcode", "1.1.1.1")
    assert not a.code_ok("nope", "1.1.1.1") and not a.code_ok("", "1.1.1.1")
    assert a.origin_ok("https://aligned-by-default.github.io")
    assert not a.origin_ok("https://evil.example")


def test_code_guessing_is_locked_out(tmp_path):
    a = make_access(tmp_path)
    for i in range(Access.MAX_BAD_CODES):
        assert not a.code_ok(f"guess{i}", "6.6.6.6")
    assert not a.code_ok("goodcode", "6.6.6.6")  # locked out, even with the right code
    assert a.code_ok("goodcode", "7.7.7.7")      # other visitors unaffected


def test_one_run_at_a_time_per_visitor(tmp_path):
    a = make_access(tmp_path)
    assert a.begin_run("1.1.1.1") is None
    assert "already have a run" in a.begin_run("1.1.1.1")
    assert a.begin_run("2.2.2.2") is None
    a.end_run("1.1.1.1")
    assert a.begin_run("1.1.1.1") is None


def test_per_ip_cap_and_hourly_limit(tmp_path):
    a = make_access(tmp_path)
    a.charge("1.1.1.1", 1.0)
    assert "used your $1.00" in a.begin_run("1.1.1.1")
    assert json.loads((tmp_path / "data" / "ip_spend.json").read_text())["1.1.1.1"] == 1.0
    for _ in range(3):
        assert a.begin_run("3.3.3.3") is None
        a.end_run("3.3.3.3")
    assert "a lot of runs" in a.begin_run("3.3.3.3")


def test_ledger_prices_and_caps(tmp_path):
    led = Ledger(tmp_path / "spend.json", cap=0.01)
    cost = led.add("claude-opus-5-5", {"input_tokens": 1000, "output_tokens": 100})
    assert cost > 0 and led.spent == pytest.approx(cost)
    led.add("claude-opus-5-5", {"input_tokens": 1_000_000, "output_tokens": 0})
    with pytest.raises(BudgetExceeded):
        led.check()


def test_corrupt_ledger_fails_closed(tmp_path):
    path = tmp_path / "spend.json"
    led = Ledger(path, cap=100.0)
    path.write_text("{not json")
    assert led.spent == float("inf")
    with pytest.raises(BudgetExceeded):
        led.check()
    with pytest.raises(Exception):
        led.add("claude-opus-5-5", {"input_tokens": 10, "output_tokens": 10})
    assert path.read_text() == "{not json"  # history is not overwritten


def test_concurrent_ledger_writes_add_up(tmp_path):
    led = Ledger(tmp_path / "spend.json", cap=100.0)
    one = Ledger(tmp_path / "other.json", cap=100.0).add("claude-opus-5-5", {"input_tokens": 100, "output_tokens": 10})
    threads = [threading.Thread(target=lambda: [led.add("claude-opus-5-5", {"input_tokens": 100, "output_tokens": 10}) for _ in range(20)])
               for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert led.data["calls"] == 80
    assert led.spent == pytest.approx(80 * one)


def test_budget_transport_records_usage_and_refuses_past_cap(tmp_path):
    led = Ledger(tmp_path / "spend.json", cap=0.05)
    t = BudgetTransport(led, tag="test")
    t.inner = httpx.MockTransport(lambda req: httpx.Response(200, json={
        "model": "claude-opus-5-5", "usage": {"input_tokens": 5000, "output_tokens": 500}}))
    client = httpx.Client(transport=t)
    r = client.post("https://api.example/v1/messages", json={"model": "claude-opus-5-5"})
    assert r.status_code == 200 and t.spent > 0 and led.spent == pytest.approx(t.spent)
    while led.spent < 0.05:
        client.post("https://api.example/v1/messages", json={"model": "claude-opus-5-5"})
    with pytest.raises(BudgetExceeded):
        client.post("https://api.example/v1/messages", json={"model": "claude-opus-5-5"})
