#!/bin/zsh
# Installs launchd jobs (this Mac's local time; days/hours from config.json "schedule", default Mon/Tue 14:00):
#   com.jobhunter.weekly     `jh run`          parse sites -> filter -> tailor CVs -> report
#   com.jobhunter.discovery  `jh discover`     open-web search for new vacancies (job-discovery skill)
#   com.jobhunter.mail       every hour     `jh mail --daily` mailbox check; real work once a day, as soon as the
#                                           Mac is awake and online (skips when already done today).
#                                           Installed only after ./jh mail-setup.
#   com.jobhunter.bot        always running `jh bot`  answers commands sent to your Telegram bot (/help there).
#                                           Installed only after ./jh telegram.
# If the Mac is asleep at a scheduled time, launchd runs the job right after it wakes up.
# With "schedule": {"on_claude_open": true} in config.json the first two are not installed:
# com.jobhunter.onopen runs them once a day, when the Claude desktop app is open (scripts/on_claude_open.sh).
# Remove all with: scripts/install_schedule.sh --uninstall
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
AGENTS="$HOME/Library/LaunchAgents"
PY="$ROOT/.venv/bin/python"
# "run_weekday run_hour discover_weekday discover_hour on_claude_open claude_dir"
read RUN_D RUN_H DSC_D DSC_H ON_OPEN CLAUDE_DIR <<< "$(cd "$ROOT" && "$PY" -c '
import os
from jobhunter import config
try: c = config.load()
except Exception: c = {}
s = c.get("schedule") or {}
r, d = s.get("run") or {}, s.get("discover") or {}
print(r.get("weekday", 1), r.get("hour", 14), d.get("weekday", 2), d.get("hour", 14), int(bool(s.get("on_claude_open"))), os.path.dirname(config.claude_bin(c)))
')"

remove() {
  launchctl bootout "gui/$(id -u)/$1" 2>/dev/null || true
  rm -f "$AGENTS/$1.plist"
}

# install_job <label> <log name> <schedule xml> <jh args...>
install_job() {
  local label=$1 log=$2 schedule=$3
  shift 3
  local args="<string>$ROOT/jh</string>"
  for a in "$@"; do args="$args<string>$a</string>"; done
  cat > "$AGENTS/$label.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$label</string>
  <key>ProgramArguments</key>
  <array>$args</array>
  <key>WorkingDirectory</key><string>$ROOT</string>
  $schedule
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key><string>$CLAUDE_DIR:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
    <key>HOME</key><string>$HOME</string>
    <key>LANG</key><string>en_US.UTF-8</string>
  </dict>
  <key>StandardOutPath</key><string>$ROOT/data/logs/$log.log</string>
  <key>StandardErrorPath</key><string>$ROOT/data/logs/$log.log</string>
</dict>
</plist>
EOF
  launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$AGENTS/$label.plist"
}

weekly() {  # weekday (1 = Monday) at hour
  echo "<key>StartCalendarInterval</key><dict><key>Weekday</key><integer>$1</integer><key>Hour</key><integer>$2</integer><key>Minute</key><integer>0</integer></dict>"
}

if [[ "$1" == "--uninstall" ]]; then
  remove com.jobhunter.weekly
  remove com.jobhunter.discovery
  remove com.jobhunter.onopen
  remove com.jobhunter.mail
  remove com.jobhunter.bot
  echo "Removed Job Hunter schedules"
  exit 0
fi

mkdir -p "$ROOT/data/logs" "$AGENTS"
if [[ "$ON_OPEN" == 1 ]]; then
  remove com.jobhunter.weekly
  remove com.jobhunter.discovery
  install_job com.jobhunter.onopen onopen "<key>StartInterval</key><integer>60</integer><key>RunAtLoad</key><true/>"
  # this job runs the script, not jh
  plutil -replace ProgramArguments -json "[\"$ROOT/scripts/on_claude_open.sh\"]" "$AGENTS/com.jobhunter.onopen.plist"
  launchctl bootout "gui/$(id -u)/com.jobhunter.onopen" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$AGENTS/com.jobhunter.onopen.plist"
  echo "Installed: jh discover + jh run once a day, when the Claude app is open"
else
  remove com.jobhunter.onopen
  install_job com.jobhunter.weekly weekly "$(weekly $RUN_D $RUN_H)" run
  install_job com.jobhunter.discovery discovery "$(weekly $DSC_D $DSC_H)" discover
  TZ_NAME=$(readlink /etc/localtime | sed 's#.*/zoneinfo/##')
  DAYS=(Sun Mon Tue Wed Thu Fri Sat Sun)
  echo "Installed: ${DAYS[$((RUN_D+1))]} $RUN_H:00 jh run · ${DAYS[$((DSC_D+1))]} $DSC_H:00 jh discover ($TZ_NAME)"
fi

if [[ -f "$ROOT/data/mail.json" ]]; then
  install_job com.jobhunter.mail mail "<key>StartInterval</key><integer>3600</integer><key>RunAtLoad</key><true/>" mail --daily
  echo "Installed: mailbox check once a day (hourly attempts while the Mac is awake)"
else
  echo "Mailbox check not enabled yet: run ./jh mail-setup, then this script again"
fi

if [[ -f "$ROOT/data/telegram.json" ]]; then
  install_job com.jobhunter.bot bot "<key>RunAtLoad</key><true/><key>KeepAlive</key><true/><key>ThrottleInterval</key><integer>30</integer>" bot
  echo "Installed: Telegram commands (always on while the Mac is awake; send /help to your bot)"
else
  echo "Telegram commands not enabled yet: run ./jh telegram, then this script again"
fi
