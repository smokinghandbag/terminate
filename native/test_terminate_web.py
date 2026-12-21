"""The remote view: who gets in, the WebSocket framing, and a real browser-style connection against a
throwaway tmux server. Run: python3 -m unittest -v test_terminate_web (from native/)."""
import base64
import http.client
import json
import os
import socket
import struct
import subprocess
import tempfile
import threading
import time
import unittest

SOCKET = f'terminate-webtest-{os.getpid()}'
os.environ['TERMINATE_SOCKET'] = SOCKET
os.environ['XDG_CONFIG_HOME'] = tempfile.mkdtemp(prefix='terminate-test-')  # never the real settings
import make_icon  # noqa: E402
import terminate_config as config  # noqa: E402
import terminate_web as web  # noqa: E402

NET = {'ips': ['100.64.0.1', 'fd7a::1'], 'name': 'box.tail0.ts.net', 'login': 'me@example.test', 'devices': []}
MINE = {'id': 'nMINE', 'name': 'my-laptop', 'login': 'me@example.test', 'tagged': False}


def raw(*args):
    return subprocess.run([web.Tmux(SOCKET).bin, '-L', SOCKET, *args], check=True, capture_output=True,
                          text=True, env=web.Tmux(SOCKET).env).stdout.strip()


class AccessTest(unittest.TestCase):
    def test_this_computer_is_let_in(self):
        self.assertEqual(web.access('127.0.0.1', None, None, {}), 'ok')
        self.assertEqual(web.access('::1', None, NET, {}), 'ok')
        self.assertEqual(web.access('100.64.0.1', None, NET, {}), 'ok')

    def test_a_device_must_be_switched_on(self):
        self.assertEqual(web.access('100.64.0.9', MINE, NET, {}), 'not-allowed')
        self.assertEqual(web.access('100.64.0.9', MINE, NET, {'nMINE': 'my-laptop'}), 'ok')

    def test_everyone_else_is_refused_even_if_listed(self):
        listed = {'nMINE': 'x'}
        self.assertEqual(web.access('192.168.1.20', None, NET, listed), 'outside')
        self.assertEqual(web.access('100.64.0.9', None, NET, listed), 'outside')
        self.assertEqual(web.access('100.64.0.9', MINE, None, listed), 'outside')  # Tailscale is down
        self.assertEqual(web.access('100.64.0.9', {**MINE, 'tagged': True}, NET, listed), 'server')
        self.assertEqual(web.access('100.64.0.9', {**MINE, 'login': 'you@example.test'}, NET, listed), 'other-person')
        self.assertEqual(web.access('100.64.0.9', {**MINE, 'login': ''}, NET, listed), 'other-person')

    def test_a_shared_machine_goes_by_its_list_alone(self):
        shared = {**NET, 'shared': True}  # a tagged machine: it belongs to no one
        yours = {**MINE, 'login': 'you@example.test'}
        self.assertEqual(web.access('100.64.0.9', yours, shared, {'nMINE': 'x'}), 'ok')
        self.assertEqual(web.access('100.64.0.9', yours, shared, {}), 'not-allowed')
        self.assertEqual(web.access('100.64.0.9', {**yours, 'tagged': True}, shared, {'nMINE': 'x'}), 'server')
        self.assertEqual(web.access('192.168.1.20', None, shared, {'nMINE': 'x'}), 'outside')

    def test_hosts(self):
        hosts = web.allowed_hosts(NET, 3017)
        for good in ('127.0.0.1:3017', 'localhost:3017', '100.64.0.1:3017', '[fd7a::1]:3017',
                     'box.tail0.ts.net:3017', 'box:3017'):
            self.assertIn(good, hosts)
        for bad in ('evil.example:3017', '100.64.0.1:80', '100.64.0.1', 'box.tail0.ts.net'):
            self.assertNotIn(bad, hosts)
        self.assertEqual(web.allowed_hosts(None, 1), {'127.0.0.1:1', 'localhost:1'})


def masked(payload, opcode=1, final=True):
    """A frame as a browser sends it."""
    mask = os.urandom(4)
    n = len(payload)
    head = bytes([(0x80 if final else 0) | opcode])
    if n < 126:
        head += bytes([0x80 | n])
    elif n < 65536:
        head += bytes([0x80 | 126]) + struct.pack('!H', n)
    else:
        head += bytes([0x80 | 127]) + struct.pack('!Q', n)
    return head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload))


class FramingTest(unittest.TestCase):
    def test_accept_key(self):  # the example in RFC 6455
        self.assertEqual(web.ws_accept('dGhlIHNhbXBsZSBub25jZQ=='), 's3pPLMBiTxaQ9kYGzzhZRbK+xOo=')

    def test_round_trip_at_every_length_form(self):
        for n in (0, 5, 125, 126, 65535, 65536, 100000):
            payload = os.urandom(n)
            buffer = bytearray(masked(payload, 2))
            self.assertEqual(web.ws_parse(buffer), [(True, 2, payload)])
            self.assertEqual(buffer, b'')
            frame = web.ws_frame(payload, 2)
            self.assertEqual(frame[0], 0x82)
            self.assertTrue(frame.endswith(payload))

    def test_partial_and_back_to_back_frames(self):
        both = masked(b'one') + masked(b'two', final=False)
        buffer = bytearray(both[:4])
        self.assertEqual(web.ws_parse(buffer), [])
        buffer += both[4:] + masked(b'x' * 300)[:50]
        self.assertEqual(web.ws_parse(buffer), [(True, 1, b'one'), (False, 1, b'two')])
        self.assertEqual(len(buffer), 50)

    def test_rejects_what_no_browser_sends(self):
        with self.assertRaises(ValueError):
            web.ws_parse(bytearray(web.ws_frame(b'unmasked', 1)))
        with self.assertRaises(ValueError):
            web.ws_parse(bytearray(masked(b'x' * (web.MAX_FRAME + 1))))


class Browser:
    """Just enough of a browser's WebSocket to talk to the server."""

    def __init__(self, port, sid, origin=None, host=None, headers=None):
        self.sock = socket.create_connection(('127.0.0.1', port), timeout=5)
        key = base64.b64encode(os.urandom(16)).decode()
        host = host or f'127.0.0.1:{port}'
        extra = ''.join(f'{k}: {v}\r\n' for k, v in (headers or {}).items())
        self.sock.sendall((f'GET /ws?session=%24{sid[1:]} HTTP/1.1\r\nHost: {host}\r\n'
                           f'Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n'
                           f'Sec-WebSocket-Version: 13\r\nOrigin: {origin or f"http://{host}"}\r\n{extra}\r\n').encode())
        head = b''
        while b'\r\n\r\n' not in head:
            head += self.sock.recv(1)
        self.status = int(head.split()[1])
        self.accepted = web.ws_accept(key).encode() in head
        self.buffer, self.screen, self.messages = bytearray(), b'', []

    def read(self, until, seconds=5):
        """Collect frames until until() is true. Server frames are unmasked."""
        end = time.time() + seconds
        while not until():
            self.sock.settimeout(max(0.05, end - time.time()))
            try:
                chunk = self.sock.recv(65536)
            except socket.timeout:
                return False
            if not chunk:
                return until()
            self.buffer += chunk
            while len(self.buffer) >= 2:
                n, at = self.buffer[1] & 0x7F, 2
                if n == 126:
                    n, at = struct.unpack_from('!H', self.buffer, 2)[0], 4
                elif n == 127:
                    n, at = struct.unpack_from('!Q', self.buffer, 2)[0], 10
                if len(self.buffer) < at + n:
                    break
                opcode, data = self.buffer[0] & 0x0F, bytes(self.buffer[at:at + n])
                del self.buffer[:at + n]
                if opcode == 1:
                    self.messages.append(json.loads(data))
                elif opcode == 2:
                    self.screen += data
        return True

    def got(self, kind):
        return lambda: any(m['type'] == kind for m in self.messages)

    def send(self, **message):
        self.sock.sendall(masked(json.dumps(message).encode()))

    def close(self):
        self.sock.close()


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        web.tailnet = lambda: None  # no Tailscale in the test: only this computer can connect
        cls.server = web.Server('127.0.0.1', 0)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.sid = raw('new-session', '-d', '-P', '-F', '#{session_id}', '-x', '90', '-y', '30', '-c', '/tmp')

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        try:
            path = raw('display-message', '-p', '#{socket_path}')
            raw('kill-server')
            os.remove(path)
        except Exception:
            pass

    def get(self, path, host=None, headers=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        conn.request('GET', path, headers={'Host': host or f'127.0.0.1:{self.port}', **(headers or {})})
        response = conn.getresponse()
        body = response.read()
        conn.close()
        return response.status, body, response

    def post(self, path, body=None, origin=None, host=None, headers=None):
        host = host or f'127.0.0.1:{self.port}'
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        conn.request('POST', path, body=json.dumps(body or {}),
                     headers={'Host': host, 'Origin': origin or f'http://{host}', 'Content-Type': 'application/json',
                              **(headers or {})})
        response = conn.getresponse()
        text = response.read()
        conn.close()
        try:
            return response.status, json.loads(text)
        except ValueError:
            return response.status, text

    def typing(self, on):
        settings = config.load()
        settings['remote']['typing'] = on
        config.save(settings)

    def pane(self):
        return raw('capture-pane', '-p', '-t', self.sid)

    def test_1_pages_and_state(self):
        status, body, response = self.get('/')
        self.assertEqual(status, 200)
        self.assertIn(b'Terminate', body)
        self.assertIn("default-src 'self'", response.getheader('Content-Security-Policy'))
        for path in web.STATIC:
            self.assertEqual(self.get(path)[0], 200, path)
        self.assertEqual(self.get('/icon.svg')[1].decode(), make_icon.svg())  # the icon files match their grid
        self.assertEqual(self.get('/icon-alert.svg')[1].decode(), make_icon.svg(alert=True))
        self.assertEqual(self.get('/icon.png')[1], make_icon.png())
        self.assertEqual(self.get('/../terminate_web.py')[0], 404)
        self.assertEqual(self.get('/vendor/../../terminate_web.py')[0], 404)
        status, body, _ = self.get('/api/state')
        state = json.loads(body)
        self.assertEqual([s['id'] for s in state['sessions']], [self.sid])
        self.assertEqual((state['typing'], state['device']), (False, 'this computer'))
        self.assertEqual(state['sessions'][0]['rank'], 0)  # its place in Home's list
        self.assertEqual(state['computer']['meters'][0]['name'], 'CPU')  # how hard the computer is working
        self.assertLessEqual({'machines', 'containers', 'history', 'summary'}, set(state['computer']))
        self.assertEqual(set(state['usage']), {'total', 'rows'})  # tokens today

    def test_2_a_page_elsewhere_cannot_reach_it(self):
        self.assertEqual(self.get('/', host='evil.example')[0], 421)  # a name pointed at us
        self.assertEqual(self.get('/api/state', host=f'evil.example:{self.port}')[0], 421)
        for origin, sid, status in (('http://evil.example', self.sid, 403),  # a socket from another site
                                    (None, '$999', 404)):
            browser = Browser(self.port, sid, origin=origin)
            self.assertEqual(browser.status, status)
            browser.close()

    def test_3_watching_cannot_type_or_resize(self):
        browser = Browser(self.port, self.sid)
        self.assertEqual(browser.status, 101)
        self.assertTrue(browser.accepted)
        self.assertTrue(browser.read(browser.got('hello')))
        hello = browser.messages[0]
        self.assertEqual((hello['typing'], hello['cols'], hello['rows']), (False, 90, 31))  # window + status line
        self.assertTrue(browser.read(lambda: b'$' in browser.screen))  # the shell prompt arrived
        flags = raw('list-clients', '-t', self.sid, '-F', '#{client_flags}')
        self.assertIn('read-only', flags)
        self.assertIn('ignore-size', flags)
        browser.send(type='input', data='echo typed-while-watching\r')
        browser.send(type='resize', cols=40, rows=10)
        time.sleep(0.6)
        self.assertNotIn('typed-while-watching', self.pane())
        self.assertEqual(raw('display-message', '-p', '-t', self.sid, '#{window_width}'), '90')
        # The window changing size elsewhere reaches the browser.
        raw('resize-window', '-t', self.sid, '-x', '100', '-y', '28')
        self.assertTrue(browser.read(browser.got('size')))
        self.assertEqual(browser.messages[-1], {'type': 'size', 'cols': 100, 'rows': 29})
        # Switching typing on sends every browser back to reconnect.
        self.typing(True)
        self.assertTrue(browser.read(browser.got('again')))
        browser.close()

    def test_4_typing_when_switched_on(self):
        self.typing(True)
        browser = Browser(self.port, self.sid)
        self.assertTrue(browser.read(browser.got('hello')))
        self.assertTrue(browser.messages[0]['typing'])
        self.assertNotIn('read-only', raw('list-clients', '-t', self.sid, '-F', '#{client_flags}'))
        browser.send(type='resize', cols=70, rows=20)
        browser.send(type='input', data='echo typed-in-the-browser\r')
        self.assertTrue(browser.read(lambda: browser.screen.count(b'typed-in-the-browser') >= 2))
        self.assertIn('typed-in-the-browser', self.pane())
        self.typing(False)
        self.assertTrue(browser.read(browser.got('again')))
        browser.close()

    def test_5_a_session_ending_is_told(self):
        sid = raw('new-session', '-d', '-P', '-F', '#{session_id}')
        browser = Browser(self.port, sid)
        self.assertTrue(browser.read(browser.got('hello')))
        raw('kill-session', '-t', sid)
        self.assertTrue(browser.read(browser.got('gone')))
        browser.close()


    def test_6_own_names_are_answered_directly_and_only_redirected_through_a_proxy(self):
        settings = config.load()
        settings['remote']['names'] = ['term.example.test']
        config.save(settings)
        direct = f'term.example.test:{self.port}'
        self.assertEqual(self.get('/', host=direct)[0], 200)
        self.assertEqual(self.get('/api/state', host=direct.upper())[0], 200)
        # Without our port the request came through a reverse proxy, which hides who is calling:
        # nothing is served, the browser is sent to the direct address.
        for proxied in ('term.example.test', 'term.example.test:443', 'TERM.example.test'):
            status, body, response = self.get('/#%241', host=proxied)
            self.assertEqual((status, body), (302, b''))
            self.assertEqual(response.getheader('Location'), f'http://term.example.test:{self.port}/#%241')
        self.assertEqual(self.get('/api/state', host='term.example.test')[0], 302)
        self.assertEqual(self.post('/api/sessions', host='term.example.test')[0], 421)
        self.assertEqual(self.get('/', host='other.example.test')[0], 421)
        self.assertEqual(self.get('/', host='term.example.test:8080')[0], 421)

    def test_7_changes_need_control_and_our_own_page(self):
        before = raw('list-sessions', '-F', '#{session_id}').split()
        self.typing(False)
        self.assertEqual(self.post('/api/sessions'), (403, {'error': 'watch-only'}))
        self.assertEqual(self.post('/api/sessions/end', {'id': self.sid}), (403, {'error': 'watch-only'}))
        self.typing(True)
        self.assertEqual(self.post('/api/sessions', origin='http://evil.example'), (403, {'error': 'another-site'}))
        self.assertEqual(self.post('/api/sessions', host='evil.example')[0], 421)
        self.assertEqual(raw('list-sessions', '-F', '#{session_id}').split(), before)  # nothing got through

        status, made = self.post('/api/sessions')
        self.assertEqual(status, 200)
        self.assertRegex(made['id'], r'^\$\d+$')
        self.assertIn(made['id'], raw('list-sessions', '-F', '#{session_id}').split())
        self.assertEqual(raw('show-options', '-t', made['id'], '-v', 'mouse'), 'on')
        state = json.loads(self.get('/api/state')[1])
        self.assertTrue(all(s['created'].isdigit() for s in state['sessions']))

        # The starter command: set from here only with control on, typed into what + opens.
        self.assertEqual(self.post('/api/starter', {'command': 7, 'run': False})[0], 400)
        self.assertEqual(self.post('/api/starter', {'command': 'echo web-$((6*7))\n', 'run': True}),
                         (200, {'command': 'echo web-$((6*7))', 'run': True}))
        self.assertEqual(json.loads(self.get('/api/state')[1])['starter'], {'command': 'echo web-$((6*7))', 'run': True})
        started, plain = self.post('/api/sessions')[1]['id'], self.post('/api/sessions', {'plain': True})[1]['id']
        deadline = time.time() + 5
        while 'web-42' not in raw('capture-pane', '-p', '-t', started) and time.time() < deadline:
            time.sleep(0.1)
        self.assertIn('web-42', raw('capture-pane', '-p', '-t', started))
        self.assertNotIn('web-', raw('capture-pane', '-p', '-t', plain))  # a plain shell stays plain
        for sid in (started, plain):
            self.post('/api/sessions/end', {'id': sid})
        self.typing(False)
        self.assertEqual(self.post('/api/starter', {'command': 'rm -rf ~', 'run': True}), (403, {'error': 'watch-only'}))
        self.assertEqual(config.starter()['command'], 'echo web-$((6*7))')  # a watching browser changed nothing
        self.typing(True)
        config.set_starter('', False)

        # Reopening takes the id of a closed session in the history, never a command.
        self.assertEqual(self.post('/api/sessions', {'reopen': 'no-such-session'}), (404, {'error': 'no-session'}))
        self.assertEqual(self.post('/api/sessions', {'reopen': ['claude', '--resume']}), (404, {'error': 'no-session'}))
        self.assertEqual(set(json.loads(self.get('/api/state')[1])['history']), {'note', 'rows'})

        self.assertEqual(self.post('/api/sessions/end', {'id': '$999'}), (404, {'error': 'no-session'}))
        self.assertEqual(self.post('/api/sessions/end', {'id': f"{made['id']}; kill-server"})[0], 404)
        self.assertEqual(self.post('/api/sessions/end', {'id': made['id']}), (200, {'ended': made['id']}))
        self.assertEqual(raw('list-sessions', '-F', '#{session_id}').split(), before)
        self.typing(False)

    def test_8_a_typing_browser_gets_the_wheel(self):
        sid = raw('new-session', '-d', '-P', '-F', '#{session_id}')
        self.assertEqual(raw('display-message', '-p', '-t', sid, '#{mouse}'), '0')
        self.typing(True)
        browser = Browser(self.port, sid)
        self.assertTrue(browser.read(browser.got('hello')))
        self.assertEqual(raw('display-message', '-p', '-t', sid, '#{mouse}'), '1')
        browser.close()
        self.typing(False)
        raw('kill-session', '-t', sid)


    def test_9_a_proxy_is_believed_only_with_the_key_and_only_about_tailnet_devices(self):
        KEY, NAME = 'k' * 40, 'term.example.test'
        settings = config.load()
        settings['remote'].update(names=[NAME], proxy_key=KEY, devices={'nMINE': 'my-laptop'}, typing=False)
        config.save(settings)
        known = {'100.64.0.9': MINE, '100.64.0.7': {**MINE, 'id': 'nOTHER', 'name': 'not-switched-on'},
                 '100.64.0.5': {**MINE, 'id': 'nSRV', 'name': 'a-server', 'tagged': True}}
        real_tailnet, real_whois = web.tailnet, web.whois
        web.tailnet, web.whois = (lambda: NET), known.get
        self.addCleanup(setattr, web, 'tailnet', real_tailnet)
        self.addCleanup(setattr, web, 'whois', real_whois)

        def via(peer, key=KEY, **more):
            return {'X-Terminate-Key': key, 'X-Terminate-Peer': peer, **more}

        # The allowed device, as the proxy saw it on the wire.
        status, body, _ = self.get('/api/state', host=NAME, headers=via('100.64.0.9'))
        self.assertEqual((status, json.loads(body)['device']), (200, 'my-laptop'))
        self.assertEqual(self.get('/', host=NAME, headers=via('100.64.0.9'))[0], 200)
        # Everyone else the proxy can see is refused, whatever the usual headers claim.
        claims = {'X-Real-IP': '100.64.0.9', 'X-Forwarded-For': '100.64.0.9'}
        for peer in ('192.168.1.20', '172.17.0.1', '100.64.0.7', '100.64.0.5', '100.64.0.250', 'nonsense', ''):
            self.assertEqual(self.get('/api/state', host=NAME, headers=via(peer, **claims))[0], 403, peer)
        # Through a proxy nothing counts as "this computer": a tunnel on this machine would look the same.
        for peer in ('127.0.0.1', '::1', '100.64.0.1'):
            self.assertEqual(self.get('/api/state', host=NAME, headers=via(peer))[0], 403, peer)
        # Without the right key the proxy is not believed: nothing is served, only the redirect.
        for key in ('', 'wrong', KEY[:-1], KEY + 'x'):
            status, body, response = self.get('/api/state', host=NAME, headers=via('100.64.0.9', key=key))
            self.assertEqual((status, body), (302, b''), key)
        # The key is no pass for other names or for the direct address.
        self.assertEqual(self.get('/', host='other.example.test', headers=via('100.64.0.9'))[0], 421)
        self.assertEqual(self.get('/', host=f'{NAME}:{self.port}', headers=via('100.64.0.9'))[0], 421)

        # Sockets and changes work through it, from our own page only.
        browser = Browser(self.port, self.sid, host=NAME, origin=f'https://{NAME}', headers=via('100.64.0.9'))
        self.assertEqual(browser.status, 101)
        self.assertTrue(browser.read(browser.got('hello')))
        evil = Browser(self.port, self.sid, host=NAME, origin='https://evil.example', headers=via('100.64.0.9'))
        self.assertEqual(evil.status, 403)
        evil.close()
        stranger = Browser(self.port, self.sid, host=NAME, origin=f'https://{NAME}', headers=via('192.168.1.20'))
        self.assertEqual(stranger.status, 403)
        stranger.close()
        self.assertEqual(self.post('/api/sessions', host=NAME, origin=f'https://{NAME}', headers=via('100.64.0.9')),
                         (403, {'error': 'watch-only'}))
        self.typing(True)
        self.assertTrue(browser.read(browser.got('again')))  # the rules changed under it
        browser.close()
        status, made = self.post('/api/sessions', host=NAME, origin=f'https://{NAME}', headers=via('100.64.0.9'))
        self.assertEqual(status, 200)
        self.assertEqual(self.post('/api/sessions', host=NAME, origin=f'https://{NAME}', headers=via('192.168.1.20'))[0], 403)
        self.assertEqual(self.post('/api/sessions/end', {'id': made['id']}, host=NAME, origin=f'https://{NAME}',
                                   headers=via('100.64.0.9'))[0], 200)
        # Switching the device off drops its open line.
        browser = Browser(self.port, self.sid, host=NAME, origin=f'https://{NAME}', headers=via('100.64.0.9'))
        self.assertTrue(browser.read(browser.got('hello')))
        settings = config.load()
        settings['remote']['devices'] = {}
        config.save(settings)
        self.assertTrue(browser.read(browser.got('again')))
        browser.close()
        self.assertEqual(self.get('/api/state', host=NAME, headers=via('100.64.0.9'))[0], 403)
        self.typing(False)


class ProxyTest(unittest.TestCase):
    def test_vouching_needs_the_exact_key(self):
        peer = {'X-Terminate-Peer': ' 100.64.0.9 '}
        self.assertEqual(web.vouched({**peer, 'X-Terminate-Key': 'secret'}, 'secret'), '100.64.0.9')
        for sent, key in (('secret', ''), ('', 'secret'), ('', ''), ('Secret', 'secret'), ('secret ', 'secret')):
            self.assertIsNone(web.vouched({**peer, 'X-Terminate-Key': sent}, key), (sent, key))
        self.assertIsNone(web.vouched(peer, 'secret'))
        self.assertEqual(web.vouched({'X-Terminate-Key': 'secret'}, 'secret'), '')  # believed, but about no one

    def test_a_vouched_request_is_never_this_computer(self):
        self.assertEqual(web.access('127.0.0.1', None, NET, {}, direct=False), 'outside')
        self.assertEqual(web.access('100.64.0.1', None, NET, {}, direct=False), 'outside')
        self.assertEqual(web.access('100.64.0.9', MINE, NET, {'nMINE': 'x'}, direct=False), 'ok')

    def test_which_requests_came_through_a_proxy(self):
        names = ['Term.Example.test']
        for host in ('term.example.test', 'term.example.test:443', 'term.example.test:80', 'TERM.EXAMPLE.TEST'):
            self.assertEqual(web.via_proxy(host, names), 'term.example.test')
        for host in ('term.example.test:3017', 'other.example.test', 'term.example.test.evil.example', ''):
            self.assertIsNone(web.via_proxy(host, names))
        self.assertIsNone(web.via_proxy('term.example.test', []))


if __name__ == '__main__':
    unittest.main()
