"""Hard dollar cap on Anthropic API spend, enforced in the httpx transport used by the agent."""

from __future__ import annotations

import fcntl
import json
import threading
import time
from pathlib import Path

import httpx

# $ per million tokens for claude-opus-5-5. Cache reads billed conservatively.
PRICES = {
    "claude-opus-5-5": dict(inp=4.0, out=20.0, cache_write=5.0, cache_read=0.40),
    "claude-sonnet-5-5": dict(inp=2.0, out=10.0, cache_write=2.5, cache_read=0.20),
    "claude-haiku-5-5": dict(inp=0.10, out=0.50, cache_write=0.125, cache_read=0.01),
}


class BudgetExceeded(RuntimeError):
    pass


class Ledger:
    """Cumulative API spend in a JSON file, shared safely between processes (flock)."""

    def __init__(self, path: Path, cap: float):
        self.path = path
        self.cap = cap
        self.lock = threading.Lock()
        self.listeners: list = []
        path.parent.mkdir(parents=True, exist_ok=True)
        self.lockfile = path.with_suffix(".lock")
        if not path.exists():
            path.write_text(json.dumps(self._empty()))

    @staticmethod
    def _empty():
        return {"spent": 0.0, "calls": 0, "input_tokens": 0, "output_tokens": 0, "cache_read": 0, "log": []}

    def _read(self) -> dict:
        """The ledger, or LedgerUnreadable. Never a silent empty ledger: that would reset spend to $0."""
        try:
            d = json.loads(self.path.read_text())
            float(d["spent"])
            return d
        except Exception as exc:
            raise LedgerUnreadable(f"spend ledger {self.path} is unreadable ({exc}); refusing API calls") from exc

    @property
    def data(self) -> dict:
        return self._read()

    @property
    def spent(self) -> float:
        try:
            return float(self._read()["spent"])
        except LedgerUnreadable:
            return float("inf")  # fail closed: an unreadable ledger counts as over the cap

    def check(self):
        spent = self.spent
        if spent >= self.cap:
            raise BudgetExceeded(f"API budget cap ${self.cap:.2f} reached (spent ${spent:.2f})")

    def add(self, model: str, usage: dict, tag: str = ""):
        p = PRICES.get(model, PRICES["claude-opus-5-5"])
        inp = usage.get("input_tokens", 0)
        out = usage.get("output_tokens", 0)
        cw = usage.get("cache_creation_input_tokens", 0) or 0
        cr = usage.get("cache_read_input_tokens", 0) or 0
        cost = (inp * p["inp"] + out * p["out"] + cw * p["cache_write"] + cr * p["cache_read"]) / 1e6
        with self.lock, open(self.lockfile, "w") as lf:
            fcntl.flock(lf, fcntl.LOCK_EX)
            d = self._read()
            d["spent"] += cost
            d["calls"] += 1
            d["input_tokens"] += inp + cw + cr
            d["output_tokens"] += out
            d["cache_read"] += cr
            d["log"].append([round(time.time()), tag, model, inp, cw, cr, out, round(cost, 5)])
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(d))
            tmp.replace(self.path)
        for fn in list(self.listeners):
            try:
                fn(cost)
            except Exception:
                pass
        return cost


class LedgerUnreadable(RuntimeError):
    pass


class BudgetTransport(httpx.BaseTransport):
    """Refuses requests once the cap is hit; records usage from every Messages response."""

    def __init__(self, ledger: Ledger, tag: str = ""):
        self.inner = httpx.HTTPTransport(retries=1)
        self.ledger = ledger
        self.tag = tag
        self.spent = 0.0  # this transport's own spend (the shared ledger mixes concurrent runs)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.ledger.check()
        model = ""
        try:
            model = json.loads(request.content or b"{}").get("model", "")
        except Exception:
            pass
        resp = self.inner.handle_request(request)
        body = resp.read()
        try:
            payload = json.loads(body)
            if isinstance(payload, dict) and isinstance(payload.get("usage"), dict):
                self.spent += self.ledger.add(model or payload.get("model", ""), payload["usage"], self.tag)
        except Exception:
            pass
        headers = [(k, v) for k, v in resp.headers.items() if k.lower() not in ("content-encoding", "content-length", "transfer-encoding")]
        return httpx.Response(resp.status_code, headers=headers, content=body, request=request)

    def close(self):
        self.inner.close()
