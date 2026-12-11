# Terminate, native (Linux)

The same app without Electron: Python, GTK 3 and VTE, the terminal widget
gnome-terminal uses. About 300 lines, nothing to build, nothing bundled.

## Requirements

Already on a stock Ubuntu or Debian desktop:

```bash
sudo apt install tmux python3-gi gir1.2-gtk-3.0 gir1.2-vte-2.91
```

## Install

```bash
./install.sh                            # private tmux server, as the Electron app
TERMINATE_SOCKET=default ./install.sh   # your everyday tmux server
```

Copies the app to `~/.local/share/terminate`, adds `~/.local/bin/terminate` and
a menu entry. To remove it, delete those three. Or run it in place:
`./terminate.py`.

## Behaviour

As the Electron app, including `TERMINATE_SOCKET`. On a shared server
(`TERMINATE_SOCKET` set), closing a tab detaches and sessions started in other
terminals join as tabs within a second. A session closed here stays closed
until the app restarts.

Shortcuts are the Electron app's Linux ones. Dragging in tmux copies to the
clipboard (VTE ignores OSC 52, so the app watches tmux's paste buffers); hold
Shift while dragging for a plain selection.

## Tests

```bash
python3 -m unittest -v test_terminate_tmux
```
