#!/bin/sh
# Installs Terminate (native) for the current user: no root, nothing outside ~/.local.
# TERMINATE_SOCKET=default ./install.sh makes the menu entry open your everyday tmux server.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
share="$HOME/.local/share/terminate"
mkdir -p "$share" "$HOME/.local/bin" "$HOME/.local/share/applications"
install -m 644 "$here/terminate_tmux.py" "$share/"
install -m 755 "$here/terminate.py" "$share/"
ln -sf "$share/terminate.py" "$HOME/.local/bin/terminate"
socket=${TERMINATE_SOCKET:-terminate}
cat > "$HOME/.local/share/applications/terminate.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Terminate
Comment=Tabbed tmux terminal
Exec=env TERMINATE_SOCKET=$socket $share/terminate.py
Icon=utilities-terminal
Terminal=false
Categories=System;TerminalEmulator;
StartupWMClass=terminate.py
DESKTOP
echo "Installed. Run 'terminate' or pick Terminate from the menu (tmux server: $socket)."
