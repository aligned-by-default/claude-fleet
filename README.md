# Claude Fleet

**Write-up:** https://aligned-by-default.github.io/claude-fleet/ · **Live robots:** https://aligned-by-default.github.io/claude-fleet/live/ · **Replays & benchmark:** https://aligned-by-default.github.io/claude-fleet/replay/

A Claude-Code-style console for a fleet of simulated robot arms. Physics runs server-side in
MuJoCo, and the browser gets only **6-DoF body poses** (about 40 Hz over a WebSocket), which it renders
locally with three.js. Claude gets the same poses as text each turn instead of camera images, so
there are no image tokens. Typical tasks cost $0.06–0.14 with `claude-opus-5-5` at effort `low`.

| Robot (MuJoCo Menagerie) | Scene | Suggested tasks |
|---|---|---|
| Franka Emika Panda | Sorting bench: 3 cubes + bin | pick up red · red in bin · stack green on blue · clear table into bin |
| UFactory xArm 7 | Kitchen counter: plate, apple, lime, soda can | apple on plate · both fruits on plate · can next to plate |
| SO-101 (LeRobot) | Hobby desk: 2 small cubes + tray | pick up yellow · yellow in tray · both in tray |
| Franka Emika Panda | Two-bin sorter: 6-cube pile, red + blue bins | pick blue_b from the pile · sort by color |
| UFactory xArm 7 | Workshop: drawer cabinet, crate, target zone | open drawer · cube in drawer + close · push crate onto target |

Every scene supports seeded random layouts (Shuffle in the UI). Each robot keeps one Claude conversation
across instructions, so follow-ups like "now put it back" work. Reset or Shuffle starts a fresh one.

## Benchmark (Dec 14, 2026)
8 harder tasks × 3 random layouts, effort `low`, success decided by the simulator's task check.
Opus 5.5 passed 24/24 ($0.24/run), Sonnet 5.5 22/24 ($0.12/run), Haiku 5.5 8/24 (<$0.01/run).
Run it with `tools/bench.py MODEL --seeds 1,2,3`. Results go to `data/bench.jsonl` and recordings to `recordings/bench/`.

## Replay site
`tools/build_replay.py` builds `site/replay/`: the benchmark matrix plus a player that replays the recorded pose
streams and transcripts in the same three.js viewer. It is served at `/replay/` and published as a claude.ai artifact.

Free-text instructions work too. Text you send while Claude is working reaches it on its next turn,
via inspect-robots operator messages.

## How it works
- `fleet/sim.py` builds each scene with `MjSpec` (Menagerie robot + table + props). It adds gravity
  compensation and a TCP site, and does damped-least-squares top-down IK (x, y, z, yaw).
- `fleet/embodiment.py` is an [inspect-robots](https://github.com/robocurve/inspect-robots)
  Embodiment with action space `eef_abs_pose` `[x, y, z, yaw, gripper]` and no cameras. Its state is
  `eef_pose` plus `<object>_pose = [x, y, z, roll, pitch, yaw]` for every prop.
- `fleet/agent.py` runs each instruction through `inspect_robots.eval` with `LLMAgentPolicy`
  (tools: `move_to`, `sleep`, `done`, `give_up`). Its `StreamSink` forwards the transcript to the UI.
- `fleet/budget.py` is an httpx transport that prices every Messages response and refuses requests
  past the cap (`FLEET_CAP`, default $14, persisted in `data/spend.json`).
- `fleet/server.py` (aiohttp) serves `/model/<id>.json` (meshes, sent once and gzipped), `/ws`
  (binary pose frames + chat events) and `web/index.html` (three.js: PBR, IBL, soft shadows,
  procedural wood/stone textures).

## Run
```sh
git clone https://github.com/aligned-by-default/claude-fleet && cd claude-fleet
uv sync                                    # Python 3.12 + pinned deps into .venv
ANTHROPIC_API_KEY=sk-ant-... ./run.sh        # then open http://127.0.0.1:8765
```
On first start `run.sh` fetches the three robot arms it uses from MuJoCo Menagerie (a pinned sparse clone into
`third_party/`, needs `git`). The key can also live in `~/.config/anthropic/api_key`.
Watching works without a key; giving instructions needs `ANTHROPIC_API_KEY`. The total spend cap defaults to $14 and
can be changed with `FLEET_CAP=<dollars>`. Without `--dev` the server refuses to start unless `data/access.json` exists.

**Tests** (no API calls): `uv run pytest`. They cover scripted solutions of the scene tasks with the safety monitor
on, the access and spend guards, the public server with Claude stubbed out (view-only links, one driver per robot,
one run per visitor, charging crashed runs), and a browser smoke test of the built `docs/` site, which is skipped
when Playwright's Chromium cannot launch. `tools/drive.py` drives a scene by hand through the same tools Claude gets;
`tools/run_one.py SCENE TASK` runs one headless Claude run (spends API credit).

## Public deployment
- **Frontend:** GitHub Pages serves `docs/`, built by `tools/build_replay.py` then `tools/build_pages.py wss://HOST/ws`. Meshes and models are static files there.
- **Backend:** a `fleet-backend` VM (e2-medium, no GCP service account) runs `fleet.server` under systemd behind Caddy, which serves HTTPS with an `sslip.io` hostname via Let's Encrypt. Caddy proxies only `/ws`.
- **Access:** `data/access.json` on the VM (not in git). Anyone can watch. Sending commands needs a short code passed in the share link (`#k=CODE`). Each visitor IP can spend a capped amount of API time (`per_ip_cap`), enforced mid-run too, with one run at a time and at most 20 runs per hour. Wrong invite codes are rate-limited. Only the visitor who started a run can steer or stop it, and WebSocket connections must come from the Pages origin. The global cap in `data/spend.json` still applies to all spend combined.
