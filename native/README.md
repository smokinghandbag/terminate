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
app's switches (remote view, control from the browser, open at login, text
size). Each session has an **End** button, which asks first and then closes
the tmux session for good. Closing the last tab leaves you on Home.

### Mouse

Terminate turns tmux's mouse mode on for every session it opens, so the wheel
scrolls the session's history (scroll back down, or press `q`, to return).
Without it a terminal turns the wheel into arrow keys, which only walk
through the program's input history. With it, dragging selects in tmux and
copies on release; hold Shift while dragging for a plain selection.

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
  and cannot type, resize or scroll it. The whole window is scaled to fit the
  screen; A− / A+ pick a text size instead, and then the terminal scrolls.
- **Control from the browser** (a switch on Home): the browser becomes an
  ordinary tmux client and can type, open a new terminal (+) and end a session
  from its Home page (End, then a second press). The window then follows the
  size of whichever client typed last, as tmux always does.
- Either way, each browser arranges its own strip: drag a pill to move it, ×
  closes a tab in that browser only (the session keeps running and stays on
  its Home page). The arrangement is kept in that browser.

#### Your own name for it

Point a DNS name at this machine's Tailscale address and list it:

```json
{ "remote": { "names": ["term.example.com"] } }
```

`http://term.example.com:3017` is then answered like the Tailscale name.

Do not put a reverse proxy in front of it. A proxy hides who is calling: every
request arrives from the proxy, and the address it passes along in a header
can be forged by anything the proxy trusts (its LAN, other containers, a CDN).
If a request for one of your names arrives without the port, which is what a
proxy on 80/443 sends, Terminate serves nothing and redirects the browser to
the direct address, where Tailscale says exactly which device is asking. So a
proxy host for the name still works as a shortcut to type.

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
