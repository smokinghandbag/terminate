#!/usr/bin/env python3
"""Terminate remote view: the tmux sessions in a browser, for chosen devices on the tailnet.

Who gets in, checked on every request:
- It listens on this machine's Tailscale addresses and on loopback, never on the LAN.
- A caller must be a device Tailscale vouches for (`tailscale whois`), signed in as the same person as
  this machine, and switched on in Terminate's Home screen. Tagged machines (servers) never get in.
- The Host and Origin headers must name this server, so a web page elsewhere cannot reach it through
  the browser of an allowed device.
- Browsers watch. They can type, open terminals and end sessions only while "Control from the
  browser" is on.
- A reverse proxy hides who is calling, so nothing is served through one unless it proves itself with
  a shared key and passes the caller's address as it saw it on the wire: see vouched().

Standard library only."""
import base64
import fcntl
import hashlib
import hmac
import html
import ipaddress
import json
import os
import pty
import re
import select
import signal
import socket
import struct
import sys
import termios
import threading
import time
import warnings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import terminate_claude as claude  # noqa: E402
import terminate_config as config  # noqa: E402
import terminate_stats as stats  # noqa: E402
from terminate_tmux import Tmux  # noqa: E402

SOCKET = os.environ.get('TERMINATE_SOCKET', 'terminate')
WEB = os.path.join(HERE, 'web')
STATIC = {
    '/': ('index.html', 'text/html; charset=utf-8'),
    '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
    '/style.css': ('style.css', 'text/css; charset=utf-8'),
    '/icon.svg': ('icon.svg', 'image/svg+xml'),
    '/icon-alert.svg': ('icon-alert.svg', 'image/svg+xml'),
    '/icon.png': ('icon.png', 'image/png'),
    '/vendor/xterm.js': ('vendor/xterm.js', 'text/javascript; charset=utf-8'),
    '/vendor/xterm.css': ('vendor/xterm.css', 'text/css; charset=utf-8'),
    '/vendor/addon-fit.js': ('vendor/addon-fit.js', 'text/javascript; charset=utf-8'),
}
WS_GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
MAX_FRAME = 256 * 1024
MAX_VIEWERS = 12
viewers = threading.BoundedSemaphore(MAX_VIEWERS)
monitor = stats.Monitor()
tokens = claude.Tokens()
history = claude.History()

# The child only execs tmux, so forking from a threaded server is safe here.
warnings.filterwarnings('ignore', category=DeprecationWarning, message='.*fork.*')


def log(*parts):
    print(*parts, flush=True)


# Who is asking

class Cached:
    """A slow lookup, remembered for a while per key."""
    def __init__(self, fetch, seconds):
        self.fetch, self.seconds, self.values, self.lock = fetch, seconds, {}, threading.Lock()

    def __call__(self, key=None):
        now = time.monotonic()
        with self.lock:
            hit = self.values.get(key)
            if hit and now - hit[0] < self.seconds:
                return hit[1]
        value = self.fetch(key) if key is not None else self.fetch()
        with self.lock:
            self.values[key] = (now, value)
        return value


tailnet = Cached(config.tailnet, 20)
whois = Cached(config.whois, 30)


def allowed_hosts(net, port, names=()):
    """Every way this server may be addressed. Anything else in a Host header is a page elsewhere
    pointing a name at us. names are the owner's own DNS names for this machine's Tailscale address."""
    hosts = {f'127.0.0.1:{port}', f'localhost:{port}'} | {f'{name}:{port}'.lower() for name in names}
    if net:
        for ip in net['ips']:
            hosts.add(f'[{ip}]:{port}' if ':' in ip else f'{ip}:{port}')
        if net['name']:
            hosts.add(f"{net['name']}:{port}".lower())
            hosts.add(f"{net['name'].split('.')[0]}:{port}".lower())
    return hosts


def via_proxy(host, names):
    """The name a request came in under when it reached us through a reverse proxy: one of our names
    without our port (a proxy listens on 80 or 443), else None."""
    bare = host.lower()
    for suffix in (':443', ':80'):
        bare = bare.removesuffix(suffix)
    return bare if bare in [n.lower() for n in names] else None


def vouched(headers, key):
    """The caller's address according to a reverse proxy we trust, or None.

    A proxy hides who is calling: every request arrives from the proxy itself. The usual headers for
    the caller's address (X-Real-IP, X-Forwarded-For) will not do, because a proxy fills them from
    whatever the networks it trusts tell it. So the proxy must be set up to send two headers of ours:
    X-Terminate-Key, the shared key that proves it is our proxy, and X-Terminate-Peer, the address of
    the connection as the proxy itself saw it (nginx: $realip_remote_addr). Tailscale then says which
    device that address is. Without the key the request is not served: see gate()."""
    sent = headers.get('X-Terminate-Key', '')
    if not key or not sent or not hmac.compare_digest(sent.encode(), key.encode()):
        return None
    return headers.get('X-Terminate-Peer', '').strip()


def is_local(ip, net):
    return ipaddress.ip_address(ip).is_loopback or bool(net and ip in net['ips'])


def access(ip, who, net, devices, direct=True):
    """Decide one request. Returns 'ok', or why not: 'outside' (not a tailnet device), 'server' (a
    tagged machine), 'other-person', 'not-allowed' (the owner's device, not switched on).
    A shared machine (itself tagged) has no owner: there the allow-list alone decides, for any
    person's device. direct is False for a request a proxy vouched for: that is never "this computer", whatever
    address the proxy reports, since a tunnel or another proxy on this machine would look the same."""
    if direct and is_local(ip, net):
        return 'ok'  # this computer
    if not net or not who:
        return 'outside'
    if who['tagged']:
        return 'server'
    if not net.get('shared') and (not who['login'] or who['login'] != net['login']):
        return 'other-person'
    return 'ok' if who['id'] in devices else 'not-allowed'


# WebSocket (RFC 6455), the little of it a terminal needs

def ws_accept(key):
    return base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()


def ws_frame(payload, opcode):
    """One whole server frame. 1 = text, 2 = bytes, 8 = close, 9 = ping, 10 = pong."""
    n = len(payload)
    if n < 126:
        head = struct.pack('!BB', 0x80 | opcode, n)
    elif n < 65536:
        head = struct.pack('!BBH', 0x80 | opcode, 126, n)
    else:
        head = struct.pack('!BBQ', 0x80 | opcode, 127, n)
    return head + payload


def ws_parse(buffer):
    """Take every complete client frame off the front of buffer: [(final, opcode, payload)].
    ValueError for a frame no browser sends: unmasked, or too large."""
    frames = []
    while len(buffer) >= 2:
        first, second = buffer[0], buffer[1]
        if not second & 0x80:
            raise ValueError('unmasked frame')
        n, at = second & 0x7F, 2
        if n == 126:
            if len(buffer) < 4:
                break
            n, at = struct.unpack_from('!H', buffer, 2)[0], 4
        elif n == 127:
            if len(buffer) < 10:
                break
            n, at = struct.unpack_from('!Q', buffer, 2)[0], 10
        if n > MAX_FRAME:
            raise ValueError('frame too large')
        if len(buffer) < at + 4 + n:
            break
        mask = buffer[at:at + 4]
        data = bytes(b ^ mask[i % 4] for i, b in enumerate(buffer[at + 4:at + 4 + n]))
        frames.append((bool(first & 0x80), first & 0x0F, data))
        del buffer[:at + 4 + n]
    return frames


# One browser watching one session

def set_size(fd, cols, rows):
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', rows, cols, 0, 0))


def write_all(fd, data):
    while data:
        data = data[os.write(fd, data):]


class Viewer:
    """A tmux client on a PTY, with a WebSocket on the other side."""

    def __init__(self, sock, sid, device, allowed):
        self.sock, self.sid, self.device, self.allowed = sock, sid, device, allowed
        self.tmux = Tmux(SOCKET)
        self.typing = bool(config.load()['remote']['typing'])
        self.stamp = config.mtime()

    def send(self, **message):
        self.sock.sendall(ws_frame(json.dumps(message).encode(), 1))

    def run(self):
        size = self.tmux.client_size(self.sid)
        if not size:
            self.send(type='gone')
            return
        if self.typing:
            for s in self.tmux.sessions():
                if s['id'] == self.sid:
                    self.tmux.mouse_on(s)  # the wheel scrolls the session's history
        # Watching: our terminal is exactly the window's size and never changes it.
        # Typing: an ordinary client, sized by the browser.
        cols, rows = size
        pid, fd = pty.fork()
        if pid == 0:
            try:
                os.execve(self.tmux.bin, self.tmux.attach_argv(self.sid, watch=not self.typing), self.tmux.env)
            finally:
                os._exit(127)
        try:
            set_size(fd, cols, rows)
            self.send(type='hello', typing=self.typing, cols=cols, rows=rows)
            self.loop(fd, cols, rows)
        except (OSError, ValueError):
            pass  # the browser went away, or sent something that is not a browser's
        finally:
            os.close(fd)
            # Ending the client only detaches. The session keeps running.
            for sig in (signal.SIGHUP, signal.SIGKILL):
                try:
                    os.kill(pid, sig)
                except ProcessLookupError:
                    break
                for _ in range(20):
                    if os.waitpid(pid, os.WNOHANG)[0]:
                        return
                    time.sleep(0.05)

    def loop(self, fd, cols, rows):
        buffer, message, tick, quiet = bytearray(), bytearray(), time.monotonic(), 0
        while True:
            readable, _, _ = select.select([self.sock, fd], [], [], 1.0)
            if fd in readable:
                try:
                    data = os.read(fd, 65536)
                except OSError:
                    data = b''
                if not data:  # the session ended, or was killed
                    self.send(type='gone')
                    return
                self.sock.sendall(ws_frame(data, 2))
            if self.sock in readable:
                chunk = self.sock.recv(65536)
                if not chunk:
                    return
                buffer += chunk
                for final, opcode, data in ws_parse(buffer):
                    if opcode == 8:
                        self.sock.sendall(ws_frame(data[:2], 8))
                        return
                    if opcode == 9:
                        self.sock.sendall(ws_frame(data, 10))
                    elif opcode in (0, 1):
                        message += data
                        if len(message) > MAX_FRAME:
                            raise ValueError('message too large')
                        if final:
                            cols, rows = self.handle(fd, json.loads(bytes(message)), cols, rows)
                            message.clear()
            now = time.monotonic()
            if now - tick < 1:
                continue
            tick, quiet = now, quiet + 1
            if config.mtime() != self.stamp:  # a switch moved on the Home screen
                self.stamp = config.mtime()
                remote = config.load()['remote']
                if bool(remote['typing']) != self.typing or not self.allowed(remote['devices']):
                    self.send(type='again')  # the browser reconnects under the new rules
                    return
            if not self.typing:
                size = self.tmux.client_size(self.sid)
                if size and size != (cols, rows):
                    cols, rows = size
                    set_size(fd, cols, rows)
                    self.send(type='size', cols=cols, rows=rows)
            if quiet % 25 == 0:
                self.sock.sendall(ws_frame(b'', 9))  # keeps phone networks from dropping an idle line

    def handle(self, fd, message, cols, rows):
        """A message from the browser. Everything is ignored unless typing is on."""
        if not self.typing or not isinstance(message, dict):
            return cols, rows
        if message.get('type') == 'input' and isinstance(message.get('data'), str):
            write_all(fd, message['data'].encode())
        elif message.get('type') == 'resize':
            cols = max(20, min(500, int(message.get('cols', cols))))
            rows = max(5, min(200, int(message.get('rows', rows))))
            set_size(fd, cols, rows)
        return cols, rows


# HTTP

REFUSED = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Terminate</title>
<body style="margin:0;display:grid;place-items:center;min-height:100vh;background:#1b1b1f;color:#d7d7de;font:16px/1.5 system-ui,sans-serif">
<div style="max-width:26rem;padding:2rem"><h1 style="font-size:1.3rem;margin:0 0 .6rem">{title}</h1><p style="margin:0;color:#a9a9b4">{text}</p></div>"""


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    timeout = 30

    def version_string(self):
        return 'Terminate'

    def log_message(self, fmt, *args):
        pass  # viewers are logged where they connect; the rest is noise

    def reply(self, status, body, ctype='text/plain; charset=utf-8'):
        body = body if isinstance(body, bytes) else body.encode()
        self.send_response(status)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy',
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         f"connect-src 'self' ws://{self.headers.get('Host', '')} wss://{self.headers.get('Host', '')}; "
                         "frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def gate(self, page):
        """Let the request in, or answer it with a refusal. Returns (device name, still-allowed check)
        or None."""
        net = tailnet()
        port = self.server.server_address[1]
        host = self.headers.get('Host', '').lower()
        remote = config.load()['remote']
        names = remote['names']
        peer = vouched(self.headers, remote['proxy_key'])
        direct = peer is None
        if direct:
            if host not in allowed_hosts(net, port, names):
                name = via_proxy(host, names)
                if name and self.command == 'GET' and self.path.startswith('/'):
                    # Through a proxy that does not vouch for its callers: serve nothing, and send
                    # the browser to the direct address, where Tailscale says who it is.
                    self.send_response(302)
                    self.send_header('Location', f'http://{name}:{port}{self.path}')
                    self.send_header('Content-Length', '0')
                    self.send_header('Cache-Control', 'no-store')
                    self.end_headers()
                else:
                    self.reply(421, 'This is not an address Terminate answers to.')
                return None
            ip = self.client_address[0]
            self.origins = {f'http://{host}'}
        else:
            if not via_proxy(host, names):
                self.reply(421, 'This is not an address Terminate answers to.')
                return None
            try:
                ip = str(ipaddress.ip_address(peer))
            except ValueError:
                log(f'refused: the proxy vouched for {peer!r}, which is not an address')
                self.reply(403, json.dumps({'error': 'outside'}), 'application/json')
                return None
            self.origins = {f'https://{host}', f'http://{host}'}
        local = direct and is_local(ip, net)
        who = None if local else whois(ip)

        def allowed(devices):
            return access(ip, who, net, devices, direct) == 'ok'

        verdict = access(ip, who, net, remote['devices'], direct)
        if verdict == 'ok':
            return ('this computer' if local else who['name']), allowed
        log(f'refused {ip} ({who["name"] if who else "unknown"}): {verdict}')
        if not page:
            self.reply(403, json.dumps({'error': verdict}), 'application/json')
        elif not direct and is_local(ip, net):
            self.reply(403, REFUSED.format(
                title='On this computer, open Terminate itself',
                text=f'This address is for your other devices. Here, use the Terminate app, or '
                     f'<b>http://127.0.0.1:{port}</b>.'), 'text/html; charset=utf-8')
        elif verdict == 'not-allowed':
            host = html.escape(socket.gethostname())
            self.reply(403, REFUSED.format(
                title='This device is not switched on yet',
                text=f'On <b>{host}</b>, open Terminate, go to Home, and under Remote view switch on '
                     f'<b>{html.escape(who["name"])}</b>. Then reload this page.'
                if sys.platform != 'darwin' else
                f'On <b>{host}</b>, run <b>terminate-web allow {html.escape(who["name"])}</b> in a terminal. '
                f'Then reload this page.'), 'text/html; charset=utf-8')
        else:
            self.reply(403, REFUSED.format(title='Terminate is not available here',
                                           text='This device may not see these terminals.'),
                       'text/html; charset=utf-8')
        return None

    def do_GET(self):
        url = urlsplit(self.path)
        gate = self.gate(page=url.path == '/')
        if not gate:
            return
        device, allowed = gate
        if url.path in STATIC:
            name, ctype = STATIC[url.path]
            with open(os.path.join(WEB, name), 'rb') as f:
                self.reply(200, f.read(), ctype)
        elif url.path == '/api/state':
            self.reply(200, json.dumps(self.state(device)), 'application/json')
        elif url.path == '/ws':
            self.websocket(parse_qs(url.query).get('session', [''])[0], device, allowed)
        else:
            self.reply(404, 'Not found')

    def do_POST(self):
        """Changes: open a terminal, end a session. Only while control from the browser is on, and
        only from our own pages."""
        gate = self.gate(page=False)
        if not gate:
            return
        device, _allowed = gate
        if self.headers.get('Origin', '') not in self.origins:
            log(f'refused {self.client_address[0]}: change sent from {self.headers.get("Origin", "nowhere")!r}')
            return self.reply(403, json.dumps({'error': 'another-site'}), 'application/json')
        if not config.load()['remote']['typing']:
            return self.reply(403, json.dumps({'error': 'watch-only'}), 'application/json')
        try:
            length = int(self.headers.get('Content-Length') or 0)
            body = json.loads(self.rfile.read(length) or b'{}') if 0 <= length <= 4096 else None
        except ValueError:
            body = None
        if not isinstance(body, dict):
            return self.reply(400, json.dumps({'error': 'bad-request'}), 'application/json')
        tmux = Tmux(SOCKET)
        path = urlsplit(self.path).path
        if path == '/api/sessions':
            if not tmux.running():  # a tmux server started from this service would die with it
                return self.reply(409, json.dumps({'error': 'no-server'}), 'application/json')
            if 'reopen' in body:  # a closed Claude session from the history, by its id; never a command of the browser's
                found = history.reopen(body['reopen']) if isinstance(body['reopen'], str) else None
                if not found:
                    return self.reply(404, json.dumps({'error': 'no-session'}), 'application/json')
                sid = tmux.create(found[0], True, found[1])
            else:
                starter = {} if body.get('plain') is True else config.starter()
                sid = tmux.create(starter.get('command', ''), starter.get('run', False))
            log(f'{device} opened session {sid}')
            self.reply(200, json.dumps({'id': sid}), 'application/json')
        elif path == '/api/starter':
            command, run = body.get('command'), body.get('run')
            if not isinstance(command, str) or not isinstance(run, bool):
                return self.reply(400, json.dumps({'error': 'bad-request'}), 'application/json')
            log(f'{device} changed the starter command')
            self.reply(200, json.dumps(config.set_starter(command, run)), 'application/json')
        elif path == '/api/sessions/end':
            sid = body.get('id')
            if not isinstance(sid, str) or not re.fullmatch(r'\$\d+', sid) \
                    or sid not in [s['id'] for s in tmux.sessions()]:
                return self.reply(404, json.dumps({'error': 'no-session'}), 'application/json')
            tmux.kill(sid)
            log(f'{device} ended session {sid}')
            self.reply(200, json.dumps({'ended': sid}), 'application/json')
        else:
            self.reply(404, 'Not found')

    def state(self, device):
        info = claude.sessions()
        live = Tmux(SOCKET).sessions()
        rank = {s['id']: at for at, s in enumerate(claude.order(live, info))}  # the order Home lists them in
        sessions = []
        for s in live:
            text, auto = claude.describe(s, info)
            kind, about = claude.state(s, info)
            sessions.append({'id': s['id'], 'name': s['name'], 'text': text, 'auto': auto, 'kind': kind,
                             'about': about, 'color': s['color'], 'clients': int(s['clients'] or 0),
                             'created': s['created'], 'rank': rank[s['id']]})
        return {'host': socket.gethostname(), 'device': device, 'sessions': sessions,
                'typing': bool(config.load()['remote']['typing']), 'starter': config.starter(),
                'history': history.rows(),
                'computer': monitor.snapshot(), 'usage': tokens.rows(live, info)}

    def websocket(self, sid, device, allowed):
        headers = self.headers
        key = headers.get('Sec-WebSocket-Key', '')
        if headers.get('Upgrade', '').lower() != 'websocket' or not key:
            return self.reply(400, 'A WebSocket is expected here.')
        # A browser always says which page opened the socket. It has to be ours.
        if headers.get('Origin', '') not in self.origins:
            log(f'refused {self.client_address[0]}: socket opened from {headers.get("Origin", "nowhere")!r}')
            return self.reply(403, 'Opened from another site.')
        if not re.fullmatch(r'\$\d+', sid) or sid not in [s['id'] for s in Tmux(SOCKET).sessions()]:
            return self.reply(404, 'No such session.')
        if not viewers.acquire(blocking=False):
            return self.reply(503, 'Too many viewers.')
        try:
            self.send_response(101)
            self.send_header('Upgrade', 'websocket')
            self.send_header('Connection', 'Upgrade')
            self.send_header('Sec-WebSocket-Accept', ws_accept(key))
            self.end_headers()
            self.wfile.flush()
            self.connection.settimeout(20)  # a browser that stops reading is let go
            viewer = Viewer(self.connection, sid, device, allowed)
            log(f'{device} {"typing in" if viewer.typing else "watching"} session {sid}')
            viewer.run()
            log(f'{device} left session {sid}')
        finally:
            viewers.release()
            self.close_connection = True


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, port):
        self.address_family = socket.AF_INET6 if ':' in address else socket.AF_INET
        super().__init__((address, port), Handler)

    def handle_error(self, request, client_address):
        pass  # a dropped connection is not news


def main():
    port = int(config.load()['remote']['port'])
    servers = {}
    log(f'Terminate remote view for tmux server "{SOCKET}", port {port}')
    threading.Thread(target=monitor.watch, args=(tokens.refresh, history.record), daemon=True).start()
    while True:
        # Tailscale can come up after us, or change address: keep the listeners matching it.
        net = config.tailnet()
        wanted = ['127.0.0.1'] + (net['ips'] if net else [])
        for address in [a for a in servers if a not in wanted]:
            servers.pop(address).shutdown()
            log(f'stopped listening on {address}')
        for address in wanted:
            if address in servers:
                continue
            try:
                servers[address] = server = Server(address, port)
            except OSError as error:
                log(f'cannot listen on {address}:{port}: {error}')
                continue
            threading.Thread(target=server.serve_forever, daemon=True).start()
            log(f'listening on {address}:{port}')
        time.sleep(20)


def manage(words):
    """The switches the desktop app has on Home, for a machine without it (a Mac):
    devices | allow NAME | deny NAME | control on|off. Returns what to print."""
    settings, net = config.load(), tailnet()
    remote = settings['remote']
    known = {d['name']: d for d in (net['devices'] if net else [])}
    if words[:1] in (['allow'], ['deny']) and len(words) == 2:
        name = words[1]
        if words[0] == 'deny':
            remote['devices'] = {i: n for i, n in remote['devices'].items() if n != name}
        elif name in known:
            remote['devices'][known[name]['id']] = name
        else:
            return f'No device called {name!r} on this tailnet. Devices: {", ".join(sorted(known)) or "none"}'
    elif words[:1] == ['control'] and words[1:] in (['on'], ['off']):
        remote['typing'] = words[1] == 'on'
    elif words != ['devices']:
        return 'Use: devices | allow NAME | deny NAME | control on|off'
    config.save(settings)
    allowed = set(remote['devices'])
    lines = [f"{'allowed ' if d['id'] in allowed else '        '}{name}  {d.get('login', '')}".rstrip()
             for name, d in sorted(known.items())]
    lines += [f'allowed {n}  (not on the tailnet now)' for i, n in remote['devices'].items()
              if i not in {d['id'] for d in known.values()}]
    control = 'on: allowed devices can type, open and end sessions' if remote['typing'] else 'off: they can only watch'
    return '\n'.join(lines + [f'Control is {control}.'])


if __name__ == '__main__':
    if sys.argv[1:]:
        print(manage(sys.argv[1:]))
        sys.exit(0)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    main()
