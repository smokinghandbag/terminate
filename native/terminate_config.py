"""Settings, Tailscale facts and the switches behind the Home screen. No GTK imports."""
import copy
import json
import os
import subprocess

HERE = os.path.dirname(os.path.realpath(__file__))
CONFIG_HOME = os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config')
PATH = os.path.join(CONFIG_HOME, 'terminate', 'config.json')
UNIT = 'terminate-web.service'
UNIT_PATH = os.path.join(CONFIG_HOME, 'systemd', 'user', UNIT)
AUTOSTART_PATH = os.path.join(CONFIG_HOME, 'autostart', 'terminate.desktop')

DEFAULTS = {
    'scale': 1.0,  # text size in the desktop app
    'remote': {
        'port': 3017,
        'typing': False,  # off: browsers can only watch. On: they type, open terminals, end sessions
        'devices': {},    # Tailscale node id -> name, for the devices allowed to connect
        'names': [],      # other DNS names that point at this machine's Tailscale address
        'proxy_key': '',  # shared with a reverse proxy in front of those names; empty: no proxy is trusted
    },
}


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

def _json(command, *args):
    """`tailscale <command> --json <args>`, parsed. The flag goes before the arguments: after them,
    tailscale takes it for one more argument and refuses."""
    try:
        out = subprocess.run(['tailscale', command, '--json', *args], capture_output=True, text=True, timeout=5)
        return json.loads(out.stdout) if out.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def tailnet():
    """This machine on its tailnet, or None when Tailscale is not running:
    {'ips', 'name' (MagicDNS), 'login', 'devices': [{'id', 'name', 'os', 'online'}]}.
    Devices are the other machines signed in as the same person. Tagged machines (servers) belong
    to no one and are left out: they can never be allowed in."""
    status = _json('status')
    if not status or status.get('BackendState') != 'Running':
        return None
    me = status['Self']
    ips = me.get('TailscaleIPs') or []
    if not ips:
        return None
    user = me.get('UserID')
    login = (status.get('User') or {}).get(str(user), {}).get('LoginName', '')
    devices = [
        {'id': p['ID'], 'name': p['DNSName'].split('.')[0] or p['HostName'], 'os': p.get('OS', ''),
         'online': bool(p.get('Online'))}
        for p in (status.get('Peer') or {}).values()
        if p.get('UserID') == user and not p.get('Tags')
    ]
    return {'ips': ips, 'name': me.get('DNSName', '').rstrip('.'), 'login': login,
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
