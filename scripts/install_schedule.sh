#!/bin/zsh
# Installs two launchd jobs (local time; this Mac is set to Europe/Warsaw):
#   com.jobhunter.weekly     Monday  14:00  `jh run`      parse sites -> filter -> tailor CVs -> report
#   com.jobhunter.discovery  Tuesday 14:00  `jh discover` open-web search for new vacancies (job-discovery skill)
# If the Mac is asleep at 14:00, launchd runs the job right after it wakes up.
# Remove both with: scripts/install_schedule.sh --uninstall
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
AGENTS="$HOME/Library/LaunchAgents"

remove() {
  launchctl bootout "gui/$(id -u)/$1" 2>/dev/null || true
  rm -f "$AGENTS/$1.plist"
}

install_job() {  # label weekday(1=Mon) command logname
  local label=$1 weekday=$2 cmd=$3 log=$4
  cat > "$AGENTS/$label.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$label</string>
  <key>ProgramArguments</key>
  <array><string>$ROOT/jh</string><string>$cmd</string></array>
  <key>WorkingDirectory</key><string>$ROOT</string>
  <key>StartCalendarInterval</key>
  <dict><key>Weekday</key><integer>$weekday</integer><key>Hour</key><integer>14</integer><key>Minute</key><integer>0</integer></dict>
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

if [[ "$1" == "--uninstall" ]]; then
  remove com.jobhunter.weekly
  remove com.jobhunter.discovery
  echo "Removed Job Hunter schedules"
  exit 0
fi

mkdir -p "$ROOT/data/logs" "$AGENTS"
install_job com.jobhunter.weekly 1 run weekly
install_job com.jobhunter.discovery 2 discover discovery
TZ_NAME=$(readlink /etc/localtime | sed 's#.*/zoneinfo/##')
echo "Installed: Monday 14:00 jh run · Tuesday 14:00 jh discover ($TZ_NAME)"
echo "Run now for a test: launchctl kickstart gui/$(id -u)/com.jobhunter.weekly (or .discovery)"
