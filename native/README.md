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

### Tabs

- Each tab is a coloured pill. A new tab takes the colour fewest open tabs use.
- **Rename and recolour:** double-click or right-click a pill, or Ctrl+Shift+R.
  Enter or clicking away saves, Escape cancels, an empty name goes back to the
  automatic one. Names and colours are kept on the tmux session itself (user
  options `@terminate-name`, `@terminate-color`), so every Terminate window
  sees them; they last as long as the session.
- **Automatic names:** a tab running Claude Code shows that session's name
  (read from `~/.claude/sessions/`), otherwise what is running and where.
- **Sessions list** (the list button, or Ctrl+Shift+S): every session on the
  server, open or hidden. Click one to open it. The button shows how many are
  hidden.

Shortcuts are the Electron app's Linux ones, plus Ctrl+Shift+R and Ctrl+Shift+S. Dragging in tmux copies to the
clipboard (VTE ignores OSC 52, so the app watches tmux's paste buffers); hold
Shift while dragging for a plain selection.

## Tests

```bash
python3 -m unittest -v test_terminate_tmux
```
