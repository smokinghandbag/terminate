#!/bin/sh
# Installs Terminate's browser view on a Mac for the current user: no root, nothing outside
# ~/.local and one LaunchAgent. It starts at login and serves this Mac's tmux sessions on
# port 3017, to this Mac and to the tailnet devices you allow. There is no desktop app on a Mac.
#   ./install-mac.sh             your everyday tmux server
#   TERMINATE_SOCKET=name ./install-mac.sh    a tmux server of its own (tmux -L name)
#   ./install-mac.sh remove      stop it and take it away (settings stay in ~/.config/terminate)
# Needs tmux (brew install tmux) and the python3 that comes with Apple's command line tools.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
share="$HOME/.local/share/terminate"
label=space.terminate.web
plist="$HOME/Library/LaunchAgents/$label.plist"
domain="gui/$(id -u)"
launchctl bootout "$domain/$label" 2>/dev/null || true
if [ "${1:-}" = remove ]; then
  rm -rf "$share" "$plist" "$HOME/.local/bin/terminate-web"
  echo "Removed."
  exit 0
fi
python=$(command -v python3)
socket=${TERMINATE_SOCKET:-default}
mkdir -p "$share/web/vendor" "$HOME/.local/bin" "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
install -m 644 "$here"/terminate_tmux.py "$here"/terminate_claude.py "$here"/terminate_config.py \
  "$here"/terminate_stats.py "$share/"
install -m 755 "$here/terminate_web.py" "$share/"
install -m 644 "$here"/web/index.html "$here"/web/app.js "$here"/web/style.css \
  "$here"/web/icon.svg "$here"/web/icon-alert.svg "$here"/web/icon.png "$share/web/"
install -m 644 "$here"/web/vendor/* "$share/web/vendor/"
ln -sf "$share/terminate_web.py" "$HOME/.local/bin/terminate-web"
cat > "$plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$label</string>
  <key>ProgramArguments</key><array><string>$python</string><string>$share/terminate_web.py</string></array>
  <key>EnvironmentVariables</key><dict>
    <key>TERMINATE_SOCKET</key><string>$socket</string>
    <key>PATH</key><string>$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ProcessType</key><string>Interactive</string>
  <key>StandardOutPath</key><string>$HOME/Library/Logs/terminate-web.log</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/terminate-web.log</string>
</dict></plist>
PLIST
launchctl bootstrap "$domain" "$plist"
echo "Installed (tmux server: $socket). On this Mac: http://127.0.0.1:3017"
echo "From another device on the tailnet: terminate-web devices, then terminate-web allow NAME."
