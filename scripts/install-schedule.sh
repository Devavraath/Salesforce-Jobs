#!/bin/zsh
# Install (or reinstall) the 08:00 daily launchd job for this checkout.
set -euo pipefail
ROOT="${0:A:h:h}"
PLIST="$HOME/Library/LaunchAgents/com.sfjobs.daily.plist"
mkdir -p "$ROOT/logs" "$HOME/Library/LaunchAgents"
sed "s|__ROOT__|$ROOT|g" "$ROOT/launchd/com.sfjobs.daily.plist.template" > "$PLIST"
launchctl bootout "gui/$(id -u)/com.sfjobs.daily" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Installed $PLIST"
launchctl print "gui/$(id -u)/com.sfjobs.daily" | grep -E "state|path" | head -5
