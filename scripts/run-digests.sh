#!/bin/zsh
# Local AsyncScout digest runner for launchd (Asia/Shanghai calendar times).
# Does not print secrets. Loads repo .env via scout scripts' load_dotenv().
# On finish: writes status.json for the desktop panel (primary) and optionally
# posts a macOS Notification Center alert (secondary).

set -euo pipefail

REPO="${ASYNCSCOUT_REPO:-$HOME/Repositories/AsyncScout}"
PYTHON="${ASYNCSCOUT_PYTHON:-/opt/anaconda3/bin/python3.12}"
GIT="${ASYNCSCOUT_GIT:-/usr/bin/git}"
LOG_DIR="${ASYNCSCOUT_LOG_DIR:-$HOME/Library/Logs/AsyncScout}"
SUPPORT_DIR="${ASYNCSCOUT_SUPPORT_DIR:-$HOME/Library/Application Support/AsyncScout}"
STATUS_FILE="${ASYNCSCOUT_STATUS_FILE:-$SUPPORT_DIR/status.json}"
# Set ASYNCSCOUT_NOTIFY=0 to skip Notification Center (panel remains primary).
NOTIFY_NC="${ASYNCSCOUT_NOTIFY:-1}"

mkdir -p "$LOG_DIR" "$SUPPORT_DIR"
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

# NOTE: do not use a variable named `status` — zsh reserves it as read-only ($?).
job_status=0
echo "--- python3 scout.py ---"
if ! "$PYTHON" scout.py; then
  job_status=$?
fi

echo "--- python3 bounty_scout.py ---"
if ! "$PYTHON" bounty_scout.py; then
  job_status=$?
fi

echo "===== AsyncScout digests done: $(date '+%Y-%m-%d %H:%M:%S %Z') (exit=$job_status) ====="

resolve_slot() {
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
  printf '%s' "$slot"
}

count_kept() {
  local file="$1"
  local n="?"
  if [[ -f "$file" ]]; then
    n="$(sed -nE 's/.*·[[:space:]]*([0-9]+)[[:space:]]+kept after score.*/\1/p' "$file" | head -1)"
    [[ -n "$n" ]] || n="?"
  fi
  printf '%s' "$n"
}

json_escape() {
  # Minimal JSON string escape for status.json fields.
  printf '%s' "$1" | /usr/bin/python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()), end="")'
}

write_status_file() {
  local code="$1"
  local slot
  slot="$(resolve_slot)"
  local digest="$REPO/digests/digest_${day}.md"
  local bounty="$REPO/digests/bounty_${day}.md"
  local opp bounties
  opp="$(count_kept "$digest")"
  bounties="$(count_kept "$bounty")"
  local finished
  finished="$(date '+%Y-%m-%d %H:%M:%S %Z')"
  local state="OK"
  if (( code != 0 )); then
    state="FAILED"
  fi
  local digests_dir="$REPO/digests"
  local hint="digests/${day}"
  if (( code != 0 )); then
    hint="FAILED · see ~/Library/Logs/AsyncScout/"
  fi

  local tmp
  tmp="$(mktemp "$SUPPORT_DIR/status.json.XXXXXX")"
  cat > "$tmp" <<EOF
{
  "slot": $(json_escape "$slot"),
  "status": $(json_escape "$state"),
  "exit_code": ${code},
  "finished_at": $(json_escape "$finished"),
  "day": $(json_escape "$day"),
  "opportunities": $(json_escape "$opp"),
  "bounties": $(json_escape "$bounties"),
  "digests_dir": $(json_escape "$digests_dir"),
  "digest_path": $(json_escape "$digest"),
  "bounty_path": $(json_escape "$bounty"),
  "hint": $(json_escape "$hint"),
  "updated_at_unix": $(date '+%s')
}
EOF
  mv -f "$tmp" "$STATUS_FILE"
  echo "status_file=$STATUS_FILE ($state slot=$slot opp=$opp bounties=$bounties)"

  # Soft signal: touch so FSEvents/pollers notice even if content identical.
  /usr/bin/touch "$STATUS_FILE" >/dev/null 2>&1 || true
}

# --- macOS Notification Center (optional / secondary; never fail the job) ---
notify_digest_done() {
  local code="$1"
  [[ "$NOTIFY_NC" == "1" ]] || return 0

  local slot
  slot="$(resolve_slot)"
  local digest="$REPO/digests/digest_${day}.md"
  local bounty="$REPO/digests/bounty_${day}.md"
  local opp bounties
  opp="$(count_kept "$digest")"
  bounties="$(count_kept "$bounty")"

  local body
  if (( code == 0 )); then
    body="${slot} OK · ${opp} opps · ${bounties} bounties · digests/${day}"
  else
    body="${slot} FAILED (exit ${code}) · digests/${day} · see ~/Library/Logs/AsyncScout/"
  fi

  local escaped
  escaped="$(printf '%s' "$body" | sed 's/\\/\\\\/g; s/"/\\"/g')"
  /usr/bin/osascript -e "display notification \"${escaped}\" with title \"AsyncScout\"" >/dev/null 2>&1 || true
}

write_status_file "$job_status" || true
notify_digest_done "$job_status"
exit "$job_status"
