"""Settings, Tailscale facts and the switches behind the Home screen. No GTK imports."""
import copy
import json
import os
import shutil
import subprocess

HERE = os.path.dirname(os.path.realpath(__file__))
CONFIG_HOME = os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config')
PATH = os.path.join(CONFIG_HOME, 'terminate', 'config.json')
UNIT = 'terminate-web.service'
UNIT_PATH = os.path.join(CONFIG_HOME, 'systemd', 'user', UNIT)
AUTOSTART_PATH = os.path.join(CONFIG_HOME, 'autostart', 'terminate.desktop')

DEFAULTS = {
    'scale': 1.0,  # text size in the desktop app
    'tiles': [],   # the desktop Home's tiles, a list per column; empty: where they start
    'starter': {'command': '', 'run': False},  # typed into each new session; run: Enter is pressed too
    'remote': {
        'port': 3017,
        'typing': False,  # off: browsers can only watch. On: they type, open terminals, end sessions
        'devices': {},    # Tailscale node id -> name, for the devices allowed to connect
        'names': [],      # other DNS names that point at this machine's Tailscale address
        'proxy_key': '',  # shared with a reverse proxy in front of those names; empty: no proxy is trusted
    },
}


def tiles(saved, start):
    """Home's tiles, a list per column: what was saved, with each known tile once. A tile that is new
    since then takes its starting place."""
    known = [name for names in start for name in names]
    seen, columns = set(), []
    for at in range(len(start)):
        names = saved[at] if isinstance(saved, list) and at < len(saved) and isinstance(saved[at], list) else []
        columns.append([n for n in names if n in known and not (n in seen or seen.add(n))])
    for at, names in enumerate(start):
        columns[at] += [n for n in names if n not in seen]
    return columns


def move_tile(columns, shared, tile, to, before=None):
    """The arrangement after a tile is dropped in the `to`-th column on screen, above the tile
    `before` (or at the end). `shared` says which columns share one on a narrow screen. Tiles stay in
    their own column; the moved one joins the column of the tile above it, or at the top, of the one below."""
    home = {name: at for at, names in enumerate(columns) for name in names}
    shown = [[name for at in group for name in columns[at] if name != tile] for group in shared]
    names = shown[to]
    names.insert(names.index(before) if before in names else len(names), tile)
    at = names.index(tile)
    home[tile] = home[names[at - 1]] if at else home[names[1]] if len(names) > 1 else shared[to][0]
    after = [[] for _ in columns]
    for names in shown:
        for name in names:
            after[home[name]].append(name)
    return after


def one_line(text):
    """Text a keyboard could type on one line: no control characters (a newline would press Enter),
    and not endless."""
    return ''.join(ch if ch.isprintable() else ' ' for ch in str(text)).strip()[:500]


def starter():
    """What Terminate types into each session it opens: {'command', 'run'}."""
    saved = load().get('starter')
    saved = saved if isinstance(saved, dict) else {}
    return {'command': one_line(saved.get('command') or ''), 'run': saved.get('run') is True}


def set_starter(command, run):
    settings = load()
    settings['starter'] = {'command': one_line(command), 'run': run is True}
    save(settings)
    return settings['starter']


def load():
    config = copy.deepcopy(DEFAULTS)
    try:
        with open(PATH) as f:
            saved = json.load(f)
    except (OSError, ValueError):
        return config
    if isinstance(saved, dict):
        config.update({k: v for k, v in saved.items() if k != 'remote'})
        if isinstance(saved.get('remote'), dict):
            config['remote'].update(saved['remote'])
    return config


def save(config):
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    tmp = PATH + '.tmp'
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as f:
        json.dump(config, f, indent=2)
    os.replace(tmp, PATH)  # readers never see half a file


def mtime():
    try:
        return os.stat(PATH).st_mtime_ns
    except OSError:
        return 0


# Tailscale

# On a Mac the command comes inside the app, and is on no PATH.
TAILSCALE = shutil.which('tailscale') or next(
    (p for p in ('/usr/local/bin/tailscale', '/opt/homebrew/bin/tailscale',
                 '/Applications/Tailscale.app/Contents/MacOS/Tailscale') if os.path.exists(p)), 'tailscale')


def _json(command, *args):
    """`tailscale <command> --json <args>`, parsed. The flag goes before the arguments: after them,
    tailscale takes it for one more argument and refuses."""
    try:
        # The Mac app's program is the app and the command in one. Started by a service it takes
        # itself for the app, unless told.
        out = subprocess.run([TAILSCALE, command, '--json', *args], capture_output=True, text=True, timeout=5,
                             env={**os.environ, 'TAILSCALE_BE_CLI': '1'})
        return json.loads(out.stdout) if out.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def tailnet():
    """This machine on its tailnet, or None when Tailscale is not running:
    {'ips', 'name' (MagicDNS), 'login', 'shared', 'devices': [{'id', 'name', 'os', 'online', 'login'}]}.
    Devices are the other machines signed in as the same person. Tagged machines (servers) belong
    to no one and are left out: they can never be allowed in.
    A machine that is itself tagged is 'shared': it belongs to no one, so nobody is "the same
    person". Its devices are every person's machines, and the allow-list alone says who gets in."""
    status = _json('status')
    if not status or status.get('BackendState') != 'Running':
        return None
    me = status['Self']
    ips = me.get('TailscaleIPs') or []
    if not ips:
        return None
    user = me.get('UserID')
    login = (status.get('User') or {}).get(str(user), {}).get('LoginName', '')
    shared = bool(me.get('Tags'))
    users = status.get('User') or {}
    devices = [
        {'id': p['ID'], 'name': p['DNSName'].split('.')[0] or p['HostName'], 'os': p.get('OS', ''),
         'online': bool(p.get('Online')), 'login': users.get(str(p.get('UserID')), {}).get('LoginName', '')}
        for p in (status.get('Peer') or {}).values()
        if (shared or p.get('UserID') == user) and not p.get('Tags')
    ]
    return {'ips': ips, 'name': me.get('DNSName', '').rstrip('.'), 'login': login, 'shared': shared,
            'devices': sorted(devices, key=lambda d: d['name'])}


def whois(ip):
    """Who is behind a tailnet address: {'id', 'name', 'login', 'tagged'}, or None for an address
    Tailscale does not know (anything from outside the tailnet)."""
    info = _json('whois', ip)
    if not info or 'Node' not in info:
        return None
    node = info['Node']
    return {'id': node.get('StableID', ''), 'name': node.get('ComputedName') or node.get('Name', ''),
            'login': (info.get('UserProfile') or {}).get('LoginName', ''), 'tagged': bool(node.get('Tags'))}


# Remote view: a systemd user service, so it runs with the app closed and after a reboot.

def _systemctl(*args):
    try:
        return subprocess.run(['systemctl', '--user', *args], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None


def remote_running():
    out = _systemctl('is-active', UNIT)
    return bool(out) and out.stdout.strip() == 'active'


def remote_set(on, socket):
    """Start the remote view now and at every login, or stop it. Returns an error text, or ''."""
    if on:
        os.makedirs(os.path.dirname(UNIT_PATH), exist_ok=True)
        with open(UNIT_PATH, 'w') as f:
            f.write(f"""[Unit]
Description=Terminate remote view (tailnet only)
After=network-online.target tailscaled.service

[Service]
ExecStart=/usr/bin/env python3 {os.path.join(HERE, 'terminate_web.py')}
Environment=TERMINATE_SOCKET={socket}
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
""")
        _systemctl('daemon-reload')
        out = _systemctl('enable', '--now', UNIT)
        if out and out.returncode == 0:
            out = _systemctl('restart', UNIT)  # pick up a changed unit file
    else:
        out = _systemctl('disable', '--now', UNIT)
    if out is None:
        return 'systemd did not answer'
    return '' if out.returncode == 0 else (out.stderr.strip() or 'systemd refused')


# Open at login

def autostart_enabled():
    return os.path.exists(AUTOSTART_PATH)


def autostart_set(on, socket):
    if not on:
        try:
            os.remove(AUTOSTART_PATH)
        except FileNotFoundError:
            pass
        return
    os.makedirs(os.path.dirname(AUTOSTART_PATH), exist_ok=True)
    with open(AUTOSTART_PATH, 'w') as f:
        f.write(f"""[Desktop Entry]
Type=Application
Name=Terminate
Comment=Tabbed tmux terminal
Exec=env TERMINATE_SOCKET={socket} {os.path.join(HERE, 'terminate.py')}
Icon=utilities-terminal
Terminal=false
X-GNOME-Autostart-enabled=true
""")
