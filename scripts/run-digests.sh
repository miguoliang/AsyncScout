#!/bin/zsh
# Local AsyncScout digest runner for launchd (Asia/Shanghai calendar times).
# Does not print secrets. Loads repo .env via scout scripts' load_dotenv().
# On finish (success or failure), posts a macOS Notification Center alert.

set -euo pipefail

REPO="${ASYNCSCOUT_REPO:-$HOME/Repositories/AsyncScout}"
PYTHON="${ASYNCSCOUT_PYTHON:-/opt/anaconda3/bin/python3.12}"
GIT="${ASYNCSCOUT_GIT:-/usr/bin/git}"
LOG_DIR="${ASYNCSCOUT_LOG_DIR:-$HOME/Library/Logs/AsyncScout}"

mkdir -p "$LOG_DIR"
cd "$REPO"

export PATH="/opt/anaconda3/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin${PATH:+:$PATH}"
export TZ="Asia/Shanghai"
export LANG="${LANG:-en_US.UTF-8}"
export LC_ALL="${LC_ALL:-en_US.UTF-8}"

stamp="$(date '+%Y-%m-%d %H:%M:%S %Z')"
day="$(date '+%Y-%m-%d')"
echo "===== AsyncScout digests start: $stamp ====="
echo "repo=$REPO"
echo "python=$PYTHON ($("$PYTHON" --version 2>&1))"
echo "pwd=$(pwd)"
echo "tz=$(date +%Z) localtime=$(readlink /etc/localtime 2>/dev/null || true)"

# Fast-forward only; .env is gitignored and preserved.
echo "--- git pull --ff-only origin main ---"
"$GIT" pull --ff-only origin main

status=0
echo "--- python3 scout.py ---"
if ! "$PYTHON" scout.py; then
  status=$?
fi

echo "--- python3 bounty_scout.py ---"
if ! "$PYTHON" bounty_scout.py; then
  status=$?
fi

echo "===== AsyncScout digests done: $(date '+%Y-%m-%d %H:%M:%S %Z') (exit=$status) ====="

# --- macOS Notification Center (never fail the job) ---
notify_digest_done() {
  local code="$1"
  local slot="${ASYNCSCOUT_SLOT:-}"
  if [[ -z "$slot" ]]; then
    local hour
    hour="$(date '+%H')"
    if (( hour < 12 )); then
      slot="morning"
    else
      slot="afternoon"
    fi
  fi

  local digest="$REPO/digests/digest_${day}.md"
  local bounty="$REPO/digests/bounty_${day}.md"
  local opp="?"
  local bounties="?"
  if [[ -f "$digest" ]]; then
    opp="$(sed -nE 's/.*·[[:space:]]*([0-9]+)[[:space:]]+kept after score.*/\1/p' "$digest" | head -1)"
    [[ -n "$opp" ]] || opp="?"
  fi
  if [[ -f "$bounty" ]]; then
    bounties="$(sed -nE 's/.*·[[:space:]]*([0-9]+)[[:space:]]+kept after score.*/\1/p' "$bounty" | head -1)"
    [[ -n "$bounties" ]] || bounties="?"
  fi

  local body
  if (( code == 0 )); then
    body="${slot} OK · ${opp} opps · ${bounties} bounties · digests/${day}"
  else
    body="${slot} FAILED (exit ${code}) · digests/${day} · see ~/Library/Logs/AsyncScout/"
  fi

  # Escape for AppleScript double-quoted string; never let notify abort the job.
  local escaped
  escaped="$(printf '%s' "$body" | sed 's/\\/\\\\/g; s/"/\\"/g')"
  /usr/bin/osascript -e "display notification \"${escaped}\" with title \"AsyncScout\"" >/dev/null 2>&1 || true
}

notify_digest_done "$status"
exit "$status"
