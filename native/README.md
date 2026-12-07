# Terminate, native (Linux)

The same app without Electron: Python, GTK 3 and VTE, the terminal widget
gnome-terminal uses. Nothing to build, and nothing bundled but xterm.js for
the remote view.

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
a menu entry. To remove it, switch Remote view and Open at login off on Home,
then delete those three and `~/.config/terminate`. Or run it in place:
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

### Home

The first tab (Ctrl+Shift+H) is Home: how many sessions are running, which
Claude Code sessions are working or idle, which sessions have no tab, and the
app's switches (remote view, typing from the browser, open at login, text
size). Closing the last tab leaves you on Home.

### Remote view

Home → **Remote view** starts a small web server (`terminate_web.py`, a systemd
user service, so it runs with the app closed and after a reboot) that shows the
same tabs in a browser on your other devices.

Who can open it:

- It listens only on this machine's Tailscale addresses and on loopback, port
  3017 (`remote.port` in `~/.config/terminate/config.json`). Nothing listens
  on the LAN.
- The device must be one Tailscale vouches for, signed in as the same person
  as this machine, **and** switched on under "Devices that may connect".
  Servers (tagged machines) and other people's accounts are always refused.
- The page only answers to its own addresses and its own pages, so a site
  open in an allowed device's browser cannot reach it.

What it can do:

- **Watch** (default): the browser sees the session's window exactly as it is
  and cannot type, resize or scroll it. The text shrinks to fit the screen's
  width; A− / A+ pick a size instead.
- **Typing from the browser** (a switch on Home): the browser becomes an
  ordinary tmux client. The window then follows the size of whichever client
  typed last, as tmux always does.

The server needs nothing beyond Python's standard library; xterm.js is
vendored in `web/vendor/`.

Shortcuts are the Electron app's Linux ones, plus Ctrl+Shift+R, Ctrl+Shift+S
and Ctrl+Shift+H. Dragging in tmux copies to the
clipboard (VTE ignores OSC 52, so the app watches tmux's paste buffers); hold
Shift while dragging for a plain selection.

## Tests

```bash
python3 -m unittest test_terminate_tmux test_terminate_web test_terminate_settings
```
