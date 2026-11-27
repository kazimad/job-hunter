#!/bin/zsh
# Installs launchd jobs (local time; this Mac is set to Europe/Warsaw):
#   com.jobhunter.weekly     Monday  14:00  `jh run`          parse sites -> filter -> tailor CVs -> report
#   com.jobhunter.discovery  Tuesday 14:00  `jh discover`     open-web search for new vacancies (job-discovery skill)
#   com.jobhunter.mail       every hour     `jh mail --daily` mailbox check; real work once a day, as soon as the
#                                           Mac is awake and online (skips when already done today).
#                                           Installed only after ./jh mail-setup.
# If the Mac is asleep at a scheduled time, launchd runs the job right after it wakes up.
# Remove all with: scripts/install_schedule.sh --uninstall
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
AGENTS="$HOME/Library/LaunchAgents"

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
    <key>PATH</key><string>$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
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

weekly() {  # weekday (1 = Monday) at 14:00
  echo "<key>StartCalendarInterval</key><dict><key>Weekday</key><integer>$1</integer><key>Hour</key><integer>14</integer><key>Minute</key><integer>0</integer></dict>"
}

if [[ "$1" == "--uninstall" ]]; then
  remove com.jobhunter.weekly
  remove com.jobhunter.discovery
  remove com.jobhunter.mail
  echo "Removed Job Hunter schedules"
  exit 0
fi

mkdir -p "$ROOT/data/logs" "$AGENTS"
install_job com.jobhunter.weekly weekly "$(weekly 1)" run
install_job com.jobhunter.discovery discovery "$(weekly 2)" discover
TZ_NAME=$(readlink /etc/localtime | sed 's#.*/zoneinfo/##')
echo "Installed: Monday 14:00 jh run · Tuesday 14:00 jh discover ($TZ_NAME)"

if [[ -f "$ROOT/data/mail.json" ]]; then
  install_job com.jobhunter.mail mail "<key>StartInterval</key><integer>3600</integer><key>RunAtLoad</key><true/>" mail --daily
  echo "Installed: mailbox check once a day (hourly attempts while the Mac is awake)"
else
  echo "Mailbox check not enabled yet: run ./jh mail-setup, then this script again"
fi
