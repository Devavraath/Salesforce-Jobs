#!/bin/zsh
set -euo pipefail
launchctl bootout "gui/$(id -u)/com.sfjobs.daily" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/com.sfjobs.daily.plist"
echo "Removed the daily job."
