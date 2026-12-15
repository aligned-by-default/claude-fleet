"""Run user instructions through inspect-robots' LLM agent on a FleetEmbodiment.

One ChatAgentPolicy lives per robot, so a new instruction continues the same Claude
conversation (Claude remembers what it did and what you said) instead of starting fresh.
"""

from __future__ import annotations

import json
import os
import queue
import time
from pathlib import Path
from typing import Callable

from inspect_robots import eval as ir_eval
from inspect_robots.console import ConsolePoll, EndRequest
from inspect_robots.logging.sink import NullSink
from inspect_robots.scene import Scene
from inspect_robots.scorer import success_at_end
from inspect_robots.task import Task
from inspect_robots_agent import LLMAgentPolicy

from .budget import BudgetTransport, Ledger
from .embodiment import FleetEmbodiment

ROOT = Path(__file__).resolve().parent.parent
# Models a console visitor may pick per robot (id -> friendly name). The server rejects anything else.
MODELS = {
    "claude-opus-5-5": "Opus 5.5",
    "claude-sonnet-5-5": "Sonnet 5.5",
    "claude-haiku-5-5": "Haiku 5.5",
}
MODEL = os.environ.get("FLEET_MODEL", "claude-opus-5-5")  # default for every robot
if MODEL not in MODELS:  # an operator-chosen default stays selectable
    MODELS[MODEL] = MODEL
EFFORT = os.environ.get("FLEET_EFFORT", "low")
MAX_CARRY = 260  # messages; beyond this a new instruction starts a fresh conversation


def api_key() -> str:
    k = os.environ.get("ANTHROPIC_API_KEY")
    if k:
        return k
    return (Path.home() / ".config/anthropic/api_key").read_text().strip()


class ChatAgentPolicy(LLMAgentPolicy):
    """LLMAgentPolicy whose reset() appends the next goal to the existing conversation."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.carry = True
        self.turns = 0  # instructions handled in this conversation

    def reset(self, scene: Scene) -> None:
        prior = list(self._messages) if (self.carry and len(self._messages) > 2) else None
        if prior and len(prior) > MAX_CARRY:
            prior = None
        super().reset(scene)
        if prior:
            goal = (f"New goal from the operator. The scene continues from where you left it; "
                    f"use the next observation for current poses. Goal: {scene.instruction}")
            self._messages = [self._messages[0]] + prior[1:] + [{"role": "user", "content": goal}]
            self._delta_cursor = len(self._messages) - 1
        else:
            self.turns = 0
        self.turns += 1


def make_policy(ledger: Ledger, tag: str, model: str = MODEL, effort: str = EFFORT,
                max_llm_calls: int = 60, pre_check=None) -> ChatAgentPolicy:
    transport = BudgetTransport(ledger, tag=tag)
    pol = ChatAgentPolicy(
        model=f"anthropic/{model}",
        wire="messages",
        effort=effort,
        max_output_tokens=4096,
        max_llm_calls=max_llm_calls,
        images="always",  # no cameras are declared, so observations are text-only poses
        depth="off",
        transport=transport,
        env={"ANTHROPIC_API_KEY": api_key()},
        max_retries=2,
        timeout_s=120,
        pre_check=pre_check,
    )
    pol.budget = transport
    return pol


class Operator:
    """OperatorInput fed by the chat box while Claude is running."""

    def __init__(self, limit=None):
        self.q: queue.Queue = queue.Queue()
        self.stop = False
        self.limit = limit  # callable -> True when the visitor's spend limit is reached

    def poll(self) -> ConsolePoll:
        msgs = []
        while True:
            try:
                msgs.append(self.q.get_nowait())
            except queue.Empty:
                break
        if self.limit is not None and not self.stop and self.limit():
            self.stop = True
            self.limited = True
        end = EndRequest(verdict=None, note="stopped by user") if self.stop else None
        return ConsolePoll(messages=tuple(msgs), end=end, sources=tuple("chat" for _ in msgs))

    def begin_trial(self) -> None:
        self.stop = False


class StreamSink(NullSink):
    """Forwards Claude's transcript (tool calls, notes, results, observations) to a callback."""

    def __init__(self, emit: Callable[[dict], None]):
        self.emit = emit

    def log_policy_messages(self, t, messages):
        for m in messages:
            role = m.get("role")
            if role == "assistant":
                text = m.get("content")
                if isinstance(text, list):
                    text = " ".join(p.get("text", "") for p in text if isinstance(p, dict))
                if text and text.strip():
                    self.emit({"kind": "text", "text": text.strip(), "t": t})
                for tc in m.get("tool_calls") or []:
                    fn = tc.get("function", {})
                    try:
                        args = json.loads(fn.get("arguments") or "{}")
                    except Exception:
                        args = {"raw": fn.get("arguments")}
                    self.emit({"kind": "tool", "name": fn.get("name"), "args": args, "t": t})
            elif role == "tool":
                c = m.get("content")
                if isinstance(c, list):
                    c = " ".join(p.get("text", "") for p in c if isinstance(p, dict))
                self.emit({"kind": "result", "text": str(c)[:600], "t": t})
            elif role == "user":
                c = m.get("content")
                if isinstance(c, list):
                    c = "\n".join(p.get("text", "") for p in c if isinstance(p, dict) and p.get("type") == "text")
                self.emit({"kind": "obs", "text": str(c)[:2500], "t": t})


def run_instruction(
    emb: FleetEmbodiment,
    policy: ChatAgentPolicy,
    text: str,
    ledger: Ledger,
    emit: Callable[[dict], None],
    operator: Operator | None,
    *,
    check=None,
    fresh: bool = False,
    layout_seed: int | None = None,
    max_seconds: float = 420.0,
) -> dict:
    emb.task_check = check
    if fresh:
        policy.carry = False
    emb.stopped = None
    scene = Scene(id="chat", instruction=text, metadata={"continue": not fresh, "layout_seed": layout_seed, "check": check})
    task = Task(name="fleet-chat", scenes=[scene], scorer=[success_at_end()], max_steps=int(max_seconds * 10))
    spent0 = policy.budget.spent
    t0 = time.time()
    err = None
    status = "?"
    try:
        logs = ir_eval(task, policy, emb, log_dir=str(ROOT / "logs"), sinks=[StreamSink(emit)], guard=["clamp"],
                       operator_input=operator, store_frames=False)
        status = logs[0].status
        try:
            rec = logs[0].samples[0]
            status = rec.termination_reason or status
        except Exception:
            pass
    except Exception as exc:  # budget cap, API errors
        err = f"{type(exc).__name__}: {exc}"
    finally:
        policy.carry = True
    ok = bool(check(emb.sim)) if check else None
    if emb.stopped:
        status = "protective_stop"
    return {"status": status, "error": err, "success": ok, "cost": policy.budget.spent - spent0,
            "seconds": time.time() - t0, "turn": policy.turns}
