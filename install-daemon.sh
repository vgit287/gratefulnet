#!/bin/bash
# Install the GratefulNet dashboard and 12-hour LLM probe as macOS LaunchDaemons.
# Run from the checkout: sudo bash install-daemon.sh [macOS username]
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Run with sudo: sudo bash install-daemon.sh [macOS username]" >&2
  exit 1
fi

HERE="$(cd "$(dirname "$0")" && pwd)"
USER_NAME="${1:-}"
if [ -z "$USER_NAME" ]; then USER_NAME="${SUDO_USER:-}"; fi
if [ -z "$USER_NAME" ] || [ "$USER_NAME" = "root" ]; then
  echo "Specify the non-root macOS user that should run GratefulNet." >&2
  exit 1
fi
USER_UID="$(id -u "$USER_NAME")"
USER_HOME="$(/usr/bin/python3 -c 'import pwd,sys; print(pwd.getpwnam(sys.argv[1]).pw_dir)' "$USER_NAME")"
PYTHON_BIN="/usr/bin/python3"
if [ -x /opt/homebrew/bin/python3 ]; then PYTHON_BIN=/opt/homebrew/bin/python3; fi
if [ -n "${GRATEFULNET_PYTHON:-}" ]; then PYTHON_BIN="$GRATEFULNET_PYTHON"; fi
LABEL="local.gratefulnet.dashboard"
PROBE_LABEL="local.gratefulnet.llm-probe"
LOGDIR="$USER_HOME/Library/Logs"
DAEMON_DST="/Library/LaunchDaemons/$LABEL.plist"
PROBE_DST="/Library/LaunchDaemons/$PROBE_LABEL.plist"

for f in server.py llm_probe.py collector.py settings.py render_launchd.py config.example.json; do
  if [ ! -f "$HERE/$f" ]; then echo "Missing $HERE/$f" >&2; exit 1; fi
done

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
"$PYTHON_BIN" "$HERE/render_launchd.py" --mode daemon --user "$USER_NAME" --python "$PYTHON_BIN" --output-dir "$TMP"
plutil -lint "$TMP/$LABEL.plist"
plutil -lint "$TMP/$PROBE_LABEL.plist"

echo "==> Unloading user LaunchAgents to avoid duplicate services"
for service in "$LABEL" "$PROBE_LABEL"; do
  launchctl bootout "gui/$USER_UID/$service" 2>/dev/null || true
  agent="$USER_HOME/Library/LaunchAgents/$service.plist"
  if [ -f "$agent" ]; then mv "$agent" "$agent.disabled-by-daemon"; fi
done

install -d -o "$USER_NAME" -g staff -m 755 "$LOGDIR"
install -d -o "$USER_NAME" -g staff -m 755 "$HERE/data"
install -o root -g wheel -m 644 "$TMP/$LABEL.plist" "$DAEMON_DST"
install -o root -g wheel -m 644 "$TMP/$PROBE_LABEL.plist" "$PROBE_DST"

launchctl bootout "system/$LABEL" 2>/dev/null || true
launchctl bootstrap system "$DAEMON_DST"
launchctl enable "system/$LABEL" || true

launchctl bootout "system/$PROBE_LABEL" 2>/dev/null || true
launchctl bootstrap system "$PROBE_DST"
launchctl enable "system/$PROBE_LABEL" || true

echo "==> Installed and started $LABEL and $PROBE_LABEL"
echo "Open the dashboard from another device on your tailnet:"
echo "  http://<your-dashboard-host-or-Tailscale-IP>:8787"
echo
echo "To remove the system services:"
echo "  sudo launchctl bootout system/$LABEL"
echo "  sudo launchctl bootout system/$PROBE_LABEL"
echo "  sudo rm -f $DAEMON_DST $PROBE_DST"
echo "Restore any *.disabled-by-daemon files in $USER_HOME/Library/LaunchAgents to return to user LaunchAgents."
