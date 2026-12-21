#!/bin/sh
# Installs Terminate (native) for the current user: no root, nothing outside ~/.local.
# TERMINATE_SOCKET=default ./install.sh makes the menu entry open your everyday tmux server.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
share="$HOME/.local/share/terminate"
icons="$HOME/.local/share/icons/hicolor/256x256/apps"
mkdir -p "$share" "$HOME/.local/bin" "$HOME/.local/share/applications" "$icons"
mkdir -p "$share/web/vendor"
install -m 644 "$here"/terminate_tmux.py "$here"/terminate_claude.py "$here"/terminate_config.py \
  "$here"/terminate_home.py "$here"/terminate_stats.py "$share/"
install -m 755 "$here/terminate.py" "$here/terminate_web.py" "$share/"
install -m 644 "$here"/web/index.html "$here"/web/app.js "$here"/web/style.css \
  "$here"/web/icon.svg "$here"/web/icon-alert.svg "$here"/web/icon.png "$share/web/"
install -m 644 "$here/web/icon.png" "$icons/terminate.png"
install -m 644 "$here"/web/vendor/* "$share/web/vendor/"
ln -sf "$share/terminate.py" "$HOME/.local/bin/terminate"
socket=${TERMINATE_SOCKET:-terminate}
cat > "$HOME/.local/share/applications/terminate.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Terminate
Comment=Tabbed tmux terminal
Exec=env TERMINATE_SOCKET=$socket $share/terminate.py
Icon=terminate
Terminal=false
Categories=System;TerminalEmulator;
StartupWMClass=terminate.py
DESKTOP
# A running remote view keeps serving the old files until it restarts.
if systemctl --user is-active --quiet terminate-web.service 2>/dev/null; then
  systemctl --user restart terminate-web.service
fi
echo "Installed. Run 'terminate' or pick Terminate from the menu (tmux server: $socket)."
