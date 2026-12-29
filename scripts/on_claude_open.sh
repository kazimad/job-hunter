#!/bin/zsh
# Runs `jh discover`, then `jh run`, at most once a day each, when the Claude desktop app is open.
# launchd (com.jobhunter.onopen) calls this every minute; it does nothing unless the app is running
# and a command is still due today. It waits for a real wake-up: a sleeping Mac wakes for a few seconds every
# ~15 min (DarkWake), and a run started then has no network or drags on for hours. While a command works,
# caffeinate keeps the Mac from idle sleep (closing the lid still puts it to sleep).
# Installed by install_schedule.sh when config.json has "schedule": {"on_claude_open": true}.
# JH_AUTORUN_DRY=1 only prints what would happen.
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STATE="$ROOT/data/autorun"
say() { [[ -n "$JH_AUTORUN_DRY" ]] && echo "$*"; }
# DarkWake reports its capabilities without Graphics. If pmset says nothing useful, treat the Mac as awake.
asleep() { local s="$(pmset -g systemstate 2>/dev/null)"; [[ "$s" == *Capabilities* && "$s" != *Graphics* ]]; }

pgrep -a -x Claude >/dev/null || { say "skip: Claude app is not open"; exit 0; }
# A run started by hand is still going: leave it, try again in a minute.
pgrep -f "jobhunter (run|discover|fetch|tailor)" >/dev/null && { say "skip: jh is already running"; exit 0; }

mkdir -p "$STATE" "$ROOT/data/logs"
for c in discover run; do  # discover first, so that `run` makes CVs for what it found
  [[ "$(cat "$STATE/$c" 2>/dev/null)" == "$(date +%F)" ]] && { say "$c: done today"; continue; }
  # Checked before each command: the Mac may have gone to sleep during the previous one.
  asleep && { say "$c: skip, the Mac is asleep"; exit 0; }
  [[ -n "$JH_AUTORUN_DRY" ]] && { say "$c: would run"; continue; }
  # No network yet (laptop just woke up): don't spend today's attempt.
  curl -s -m 10 -o /dev/null https://api.anthropic.com || exit 0
  date +%F > "$STATE/$c"
  log=$([[ $c == run ]] && echo weekly || echo discovery)
  caffeinate -i "$ROOT/jh" $c >> "$ROOT/data/logs/$log.log" 2>&1
done
