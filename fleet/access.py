"""Public-access controls for the Claude Fleet backend.

data/access.json is required unless the server runs with --dev (local open mode: everyone may control, no limits):
{
  "codes": ["k7q2xz"],                  # short codes; control needs one (passed in the share link as #k=CODE)
  "per_ip_cap": 3.0,                    # dollars of API spend per visitor IP
  "runs_per_hour_per_ip": 20,
  "allowed_origins": ["https://aligned-by-default.github.io", "http://localhost:8765"]
}
Per-IP spend persists in data/ip_spend.json.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path


class AccessConfigMissing(RuntimeError):
    pass


class Access:
    MAX_BAD_CODES = 10          # failed invite-code attempts per IP ...
    BAD_CODE_WINDOW = 600.0     # ... per 10 minutes

    def __init__(self, root: Path, dev: bool = False):
        self.cfg_path = root / "data" / "access.json"
        self.spend_path = root / "data" / "ip_spend.json"
        self.lock = threading.Lock()
        if self.cfg_path.exists():
            self.cfg = json.loads(self.cfg_path.read_text())  # a broken file is an error, never open mode
        elif dev:
            self.cfg = None
        else:
            raise AccessConfigMissing(f"{self.cfg_path} is missing; run with --dev for local open mode")
        self.spend = json.loads(self.spend_path.read_text()) if self.spend_path.exists() else {}
        self.runs: dict[str, list[float]] = {}
        self.active: set[str] = set()   # IPs with a run in progress (one at a time per visitor)
        self.bad_codes: dict[str, list[float]] = {}

    @property
    def public(self) -> bool:
        return self.cfg is not None

    @property
    def per_ip_cap(self) -> float | None:
        return self.cfg.get("per_ip_cap") if self.cfg else None

    def origin_ok(self, origin: str | None) -> bool:
        if not self.public:
            return True
        allowed = self.cfg.get("allowed_origins", [])
        return origin is None or origin in allowed  # None: non-browser client (needs a code to do anything)

    def code_ok(self, code: str | None, ip: str = "") -> bool:
        if not self.public:
            return True
        with self.lock:
            now = time.time()
            recent = [t for t in self.bad_codes.get(ip, []) if now - t < self.BAD_CODE_WINDOW]
            if len(recent) >= self.MAX_BAD_CODES:
                self.bad_codes[ip] = recent
                return False  # too many wrong guesses: refuse even a right code for a while
            ok = bool(code) and code in self.cfg.get("codes", [])
            if not ok:
                recent.append(now)
            self.bad_codes[ip] = recent
            return ok

    def spent(self, ip: str) -> float:
        return float(self.spend.get(ip, 0.0))

    def charge(self, ip: str, dollars: float):
        if dollars <= 0:
            return
        with self.lock:
            self.spend[ip] = self.spent(ip) + dollars
            tmp = self.spend_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.spend))
            tmp.replace(self.spend_path)

    def begin_run(self, ip: str) -> str | None:
        """Atomically check limits and claim this IP's single run slot. None = go ahead; else the reason."""
        with self.lock:
            reason = self.can_start(ip)
            if reason is None and self.public:
                self.active.add(ip)
                self.runs.setdefault(ip, []).append(time.time())
            return reason

    def end_run(self, ip: str):
        with self.lock:
            self.active.discard(ip)

    def can_start(self, ip: str) -> str | None:
        """None if this IP may start a new run, else a reason shown to the visitor."""
        if not self.public:
            return None
        if ip in self.active:
            return "You already have a run going on another robot. Wait for it to finish (or stop it) first."
        cap = self.per_ip_cap
        if cap is not None and self.spent(ip) >= cap:
            return f"You've used your ${cap:.2f} of Claude API time on this demo. Thanks for trying it! Recorded runs are on the Replays page."
        now = time.time()
        recent = [t for t in self.runs.get(ip, []) if now - t < 3600]
        self.runs[ip] = recent
        if len(recent) >= self.cfg.get("runs_per_hour_per_ip", 20):
            return "That's a lot of runs in the last hour. Please try again in a little while."
        return None

    def remaining(self, ip: str) -> float | None:
        cap = self.per_ip_cap
        return None if cap is None else max(0.0, cap - self.spent(ip))
