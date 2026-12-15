#!/bin/sh
# Start Claude Fleet on 127.0.0.1:8765 (API key from $ANTHROPIC_API_KEY or ~/.config/anthropic/api_key)
set -e
cd "$(dirname "$0")"

if [ ! -x .venv/bin/python ]; then
  echo "run.sh: .venv is missing; run uv sync first" >&2
  exit 1
fi

# Robot models: the three MuJoCo Menagerie arms the scenes use (see MENAGERIE in fleet/sim.py),
# fetched once as a shallow, blob-filtered sparse checkout pinned to a fixed commit.
MENAGERIE_URL=https://github.com/google-deepmind/mujoco_menagerie.git
MENAGERIE_REV=c78175e250ba36b0c131b8886bdce64eb77bb22a
MENAGERIE_DIR=third_party/mujoco_menagerie
MENAGERIE_ARMS="franka_emika_panda ufactory_xarm7 robotstudio_so101"
missing=
for d in $MENAGERIE_ARMS; do [ -d "$MENAGERIE_DIR/$d" ] || missing=1; done
if [ -n "$missing" ]; then
  command -v git >/dev/null 2>&1 || { echo "run.sh: git is required to fetch the robot models" >&2; exit 1; }
  echo "run.sh: fetching robot models ($MENAGERIE_ARMS) from mujoco_menagerie@$MENAGERIE_REV into $MENAGERIE_DIR"
  if ! {
    rm -rf "$MENAGERIE_DIR" && mkdir -p "$MENAGERIE_DIR" &&
    git -C "$MENAGERIE_DIR" init -q &&
    git -C "$MENAGERIE_DIR" remote add origin "$MENAGERIE_URL" &&
    git -C "$MENAGERIE_DIR" sparse-checkout set $MENAGERIE_ARMS &&
    git -C "$MENAGERIE_DIR" fetch -q --depth 1 --filter=blob:none origin "$MENAGERIE_REV" &&
    git -C "$MENAGERIE_DIR" -c advice.detachedHead=false checkout -q FETCH_HEAD
  }; then
    rm -rf "$MENAGERIE_DIR"
    echo "run.sh: failed to fetch mujoco_menagerie from $MENAGERIE_URL (check your network and retry)" >&2
    exit 1
  fi
fi

exec .venv/bin/python -m fleet.server --dev --port "${PORT:-8765}" "$@"
