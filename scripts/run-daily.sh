#!/bin/zsh
# Daily collection run. Called by launchd at 08:00 (see launchd/), or run by hand.
set -euo pipefail
ROOT="${0:A:h:h}"
cd "$ROOT/collector"
exec "$ROOT/collector/.venv/bin/python" -m sfjobs.run "$@"
