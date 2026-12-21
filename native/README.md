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

Copies the app to `~/.local/share/terminate`, adds `~/.local/bin/terminate`, a
menu entry and its icon (`~/.local/share/icons/hicolor/256x256/apps/terminate.png`).
To remove it, switch Remote view and Open at login off on Home, then delete
those four and `~/.config/terminate`. Or run it in place: `./terminate.py`.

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

The first tab (Ctrl+Shift+H) is Home: tiles in up to three columns (two in a
narrower window, one in a narrow one). Drag a tile by its header to move it up,
down or into another column; the arrangement is kept (`tiles` in
`~/.config/terminate/config.json`). Closing the last tab leaves you on Home.

- **The computer**: a line of words ("Light work", "Busy", "Flat out"), the
  CPU's last two minutes, and a meter each for CPU, GPU, memory, swap and the
  system disk. A meter is blue, turns amber when it runs high and red when it
  is nearly full; point at a row for more. Running libvirt virtual machines
  get a row each: how busy their own cores are, and how much of this
  computer's memory they hold. The GPU row needs a driver that says how busy
  the card is (amdgpu does).
- **Activity**: how many sessions there are, and how many are waiting for
  you, working, idle, or plain shells. Below it, the tokens each Claude Code
  session used today, the hungriest first. The figure is what a session read
  for the first time plus what it wrote; re-reading its own cached
  conversation is left out and given when you point at a row, with the
  conversation's size. Sub-agents count towards their session.
- **Sessions**: every session, the ones waiting for you first, then the ones
  at work, then the rest; a session moves up as soon as its state changes.
  Click one to open it. **End** asks first, then closes the tmux session for
  good.
- **History**: Claude Code sessions that have closed, the latest first.
  **Reopen** starts one again in a new session, in its folder, with
  `claude --resume` and the options it was started with (permissions, model
  and so on), and with remote control if it had that on, however it was
  switched on. Terminate notes these for every Claude session it sees running
  (`~/.config/terminate/history.json`), so only sessions that ran since it was
  installed are listed. The tile also says which version of Claude Code is
  installed and how many open sessions still run an older one: end such a
  session, reopen it here, and it runs the new version.
- **Containers**, where Docker runs any: how many, the memory they hold, any
  that are unhealthy or restarting by name, and the few working hardest.
- **New sessions**: a starter command, typed at the prompt of every session
  you open with + (here or in the browser). It waits there for Enter, unless
  "Run it straight away" is on. "A plain shell" opens one session without it.
  Sessions started outside Terminate are left alone.
- **Options** (remote view, control from the browser, open at login, text
  size) and **Shortcuts**.

The readings come from `/proc` and `/sys` on this computer
(`terminate_stats.py`) and from the files Claude Code keeps under `~/.claude`
(`terminate_claude.py`). Nothing is asked of a virtual machine or a container
itself, so what is free inside one is not shown; only the containers' names
and health come from `docker ps`.

### Mouse

Terminate turns tmux's mouse mode on for every session it opens, so the wheel
scrolls the session's history (scroll back down, or press `q`, to return).
Without it a terminal turns the wheel into arrow keys, which only walk
through the program's input history. With it, dragging selects in tmux and
copies on release; hold Shift while dragging for a plain selection.

### Remote view

Home → **Remote view** starts a small web server (`terminate_web.py`, a systemd
user service, so it runs with the app closed and after a reboot) that shows the
same tabs in a browser on your other devices. Its Home page has the same
tiles (all but Options and Shortcuts), and each browser keeps its own
arrangement of them. The starter command shows there too; a browser can
change it, and reopen a session from History, only while control is on. To
reopen, it names the session; the command is put together on this computer.

While a session waits for you, the browser says so wherever you are: an amber
dot on that session's pill and on Home, and, to be seen from another tab, a dot
on the tab's icon and a count in its title.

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

#### Behind a reverse proxy

A proxy hides who is calling: every request arrives from the proxy, and the
address it passes along in the usual headers (`X-Real-IP`, `X-Forwarded-For`)
can be forged by anything the proxy trusts (its LAN, other containers, a CDN).
So by default nothing is served through one. A request for one of your names
that arrives without the port, which is what a proxy on 80/443 sends, is only
redirected to the direct address.

To serve `https://term.example.com` through a proxy and keep the device check,
the proxy has to do two things, and Terminate has to know its key:

```json
{ "remote": { "names": ["term.example.com"], "proxy_key": "a long random string" } }
```

```nginx
location / {
    proxy_set_header Host $host;
    proxy_set_header X-Terminate-Peer $realip_remote_addr;  # the address on the wire, not a header's claim
    proxy_set_header X-Terminate-Key "the same long random string";
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection $http_connection;
    proxy_http_version 1.1;
    proxy_read_timeout 3600s;
    proxy_pass http://100.x.y.z:3017;                       # this machine's Tailscale address
}
```

(In Nginx Proxy Manager this goes in the proxy host's Advanced tab; a
`location /` there replaces its own.) Terminate then asks Tailscale about the
address the proxy saw. Two things must be true for that to mean anything:

- The proxy sees real tailnet addresses. In a container it will not until
  Tailscale stops rewriting them: `sudo tailscale set --snat-subnet-routes=false`.
- Nothing else can read the key. Without the right key the request is treated
  as above and only redirected.

Through a proxy nothing counts as "this computer", whatever address the proxy
reports: a tunnel or another proxy on the same machine would look identical.

The server needs nothing beyond Python's standard library; xterm.js is
vendored in `web/vendor/`.

Shortcuts are the Electron app's Linux ones, plus Ctrl+Shift+R, Ctrl+Shift+S
and Ctrl+Shift+H. Dragging in tmux copies to the
clipboard (VTE ignores OSC 52, so the app watches tmux's paste buffers); hold
Shift while dragging for a plain selection.

## On a Mac

There is no desktop app for a Mac yet: GTK and VTE are Linux parts. The browser view runs there
(tried on macOS 27, Apple silicon, Python 3.9 from Apple's command line tools, tmux 3.8a).

```sh
./install-mac.sh                  # serves your everyday tmux server at http://127.0.0.1:3017
terminate-web devices             # the tailnet devices, and which are allowed in
terminate-web allow my-laptop     # let one in; `deny` takes it out again
terminate-web control on          # allowed devices may type, open and end sessions (off: watch only)
./install-mac.sh remove
```

It installs under `~/.local` and as one LaunchAgent (`space.terminate.web`), which starts at login.
Its log is `~/Library/Logs/terminate-web.log`. The `terminate-web` commands stand in for the
switches the desktop app has on Home.

- The computer's tile shows CPU, memory, swap, disk and uptime. Temperatures, graphics cards,
  virtual machines and containers are not read on a Mac.
- A tmux server has to be running already: start one in a terminal (`tmux`). The browser view never
  starts it, because a server started from a service stops with that service.
- On a shared Mac (one with a Tailscale tag, so it belongs to no person) any person's device can be
  allowed. On your own Mac, as on Linux, only your own devices can.

## Icon

A small robot with a prompt for a face, drawn on a 16 × 16 grid in
`make_icon.py`. Running it writes `web/icon.svg` (the browser's tab icon),
`web/icon-alert.svg` (the same with an amber dot, shown while a session waits
for you) and `web/icon.png` (the desktop app's window and menu icon).

## Tests

```bash
python3 -m unittest test_terminate_tmux test_terminate_web test_terminate_settings test_terminate_stats
```
