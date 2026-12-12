#!/bin/zsh
# Build, install LaunchAgent, seed status.json, and start the floating panel.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
SUPPORT="${ASYNCSCOUT_SUPPORT_DIR:-$HOME/Library/Application Support/AsyncScout}"
LAUNCH_AGENTS="$HOME/Library/LaunchAgents"
LABEL="com.miguoliang.asyncscout.widget"
PLIST_SRC="$ROOT/$LABEL.plist"
PLIST_DST="$LAUNCH_AGENTS/$LABEL.plist"
REPO="${ASYNCSCOUT_REPO:-$HOME/Repositories/AsyncScout}"
UID_NUM="$(id -u)"

mkdir -p "$SUPPORT" "$LAUNCH_AGENTS" "$HOME/Library/Logs/AsyncScout"

echo "==> Building widget"
chmod +x "$ROOT/build.sh"
"$ROOT/build.sh" "$SUPPORT"

echo "==> Installing LaunchAgent → $PLIST_DST"
sed \
  -e "s|/Users/frankmi/Library/Application Support/AsyncScout|$SUPPORT|g" \
  -e "s|/Users/frankmi/Library/Logs/AsyncScout|$HOME/Library/Logs/AsyncScout|g" \
  "$PLIST_SRC" > "$PLIST_DST"

echo "==> Seeding status.json from today's digests (if present)"
export TZ="Asia/Shanghai"
DAY="$(date '+%Y-%m-%d')"
DIGEST="$REPO/digests/digest_${DAY}.md"
BOUNTY="$REPO/digests/bounty_${DAY}.md"
opp="?"
bounties="?"
if [[ -f "$DIGEST" ]]; then
  opp="$(sed -nE 's/.*·[[:space:]]*([0-9]+)[[:space:]]+kept after score.*/\1/p' "$DIGEST" | head -1)"
  [[ -n "$opp" ]] || opp="?"
fi
if [[ -f "$BOUNTY" ]]; then
  bounties="$(sed -nE 's/.*·[[:space:]]*([0-9]+)[[:space:]]+kept after score.*/\1/p' "$BOUNTY" | head -1)"
  [[ -n "$bounties" ]] || bounties="?"
fi
FINISHED="$(date '+%Y-%m-%d %H:%M:%S %Z')"
HOUR="$(date '+%H')"
if (( HOUR < 12 )); then SLOT="morning"; else SLOT="afternoon"; fi

/usr/bin/python3 - <<PY
import json, os, time
path = os.path.expanduser("$SUPPORT/status.json")
payload = {
  "slot": "$SLOT",
  "status": "OK",
  "exit_code": 0,
  "finished_at": "$FINISHED",
  "day": "$DAY",
  "opportunities": "$opp",
  "bounties": "$bounties",
  "digests_dir": "$REPO/digests",
  "digest_path": "$DIGEST",
  "bounty_path": "$BOUNTY",
  "hint": "digests/$DAY",
  "updated_at_unix": int(time.time()),
}
with open(path, "w") as f:
    json.dump(payload, f, indent=2)
    f.write("\n")
print("wrote", path)
PY

echo "==> (Re)loading LaunchAgent gui/$UID_NUM/$LABEL"
launchctl bootout "gui/$UID_NUM/$LABEL" >/dev/null 2>&1 || true
launchctl bootstrap "gui/$UID_NUM" "$PLIST_DST"
launchctl enable "gui/$UID_NUM/$LABEL" >/dev/null 2>&1 || true
launchctl kickstart -k "gui/$UID_NUM/$LABEL"

sleep 1
launchctl print "gui/$UID_NUM/$LABEL" 2>/dev/null | head -40 || true
echo
echo "Panel should be visible (top-right). Menu bar shows AS."
echo "Click the panel to open today's digests as a web page."
echo "Hide: panel Hide button (restore via AS menu → Show Panel)"
echo "Quit: panel Quit (stays unloaded until next login / kickstart)"
echo "Unload now: launchctl bootout gui/$UID_NUM/$LABEL"
echo "Reload: launchctl bootstrap gui/$UID_NUM $PLIST_DST && launchctl kickstart -k gui/$UID_NUM/$LABEL"
