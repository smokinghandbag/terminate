"""Settings and the words on the Home screen. Run: python3 -m unittest -v test_terminate_settings."""
import json
import os
import stat
import subprocess
import tempfile
import unittest

os.environ['XDG_CONFIG_HOME'] = tempfile.mkdtemp(prefix='terminate-test-')  # never the real settings
import terminate_claude as claude  # noqa: E402
import terminate_config as config  # noqa: E402


class SettingsTest(unittest.TestCase):
    def test_defaults_are_the_careful_ones(self):
        if os.path.exists(config.PATH):
            os.remove(config.PATH)
        remote = config.load()['remote']
        self.assertEqual((remote['typing'], remote['devices']), (False, {}))

    def test_saved_settings_come_back_and_are_private(self):
        settings = config.load()
        settings['scale'] = 1.21
        settings['remote']['devices']['nABC'] = 'my-laptop'
        before = config.mtime()
        config.save(settings)
        self.assertNotEqual(config.mtime(), before)
        self.assertEqual(config.load(), settings)
        self.assertEqual(stat.S_IMODE(os.stat(config.PATH).st_mode), 0o600)
        config.load()['remote']['devices']['nXYZ'] = 'x'  # a loaded copy never changes the defaults
        self.assertEqual(config.DEFAULTS['remote']['devices'], {})

    def test_a_damaged_file_falls_back_to_defaults(self):
        os.makedirs(os.path.dirname(config.PATH), exist_ok=True)
        with open(config.PATH, 'w') as f:
            f.write('{not json')
        self.assertEqual(config.load(), config.DEFAULTS)
        with open(config.PATH, 'w') as f:
            f.write('{"remote": {"typing": true}}')  # an older file without every key
        self.assertEqual(config.load()['remote'], {**config.DEFAULTS['remote'], 'typing': True})


class TailscaleTest(unittest.TestCase):
    """The real command lines, with tailscale itself stood in for."""

    def run_with(self, stdout, returncode=0):
        calls = []

        def fake(argv, **_kwargs):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, returncode, stdout, '')

        real, config.subprocess.run = config.subprocess.run, fake
        self.addCleanup(setattr, config.subprocess, 'run', real)
        return calls

    def test_whois_asks_with_the_flag_before_the_address(self):
        calls = self.run_with(json.dumps({
            'Node': {'StableID': 'nABC', 'ComputedName': 'my-laptop', 'Name': 'my-laptop.tail0.ts.net.', 'Tags': None},
            'UserProfile': {'LoginName': 'me@example.test'}}))
        self.assertEqual(config.whois('100.64.0.9'),
                         {'id': 'nABC', 'name': 'my-laptop', 'login': 'me@example.test', 'tagged': False})
        self.assertEqual(calls, [['tailscale', 'whois', '--json', '100.64.0.9']])

    def test_whois_of_a_stranger_is_nothing(self):
        self.run_with('peer not found', returncode=1)
        self.assertIsNone(config.whois('192.168.1.20'))
        self.run_with('too many arguments, expected at most one peer')  # says so, yet exits 0
        self.assertIsNone(config.whois('100.64.0.9'))

    def test_tailnet_lists_only_this_persons_untagged_devices(self):
        peer = lambda i, name, user, tags=None: {'ID': i, 'DNSName': f'{name}.tail0.ts.net.', 'HostName': name,
                                                 'OS': 'linux', 'Online': True, 'UserID': user, 'Tags': tags}
        calls = self.run_with(json.dumps({
            'BackendState': 'Running',
            'Self': {'TailscaleIPs': ['100.64.0.1', 'fd7a::1'], 'DNSName': 'box.tail0.ts.net.', 'UserID': 1},
            'User': {'1': {'LoginName': 'me@example.test'}},
            'Peer': {'a': peer('nA', 'laptop', 1), 'b': peer('nB', 'server', 1, ['tag:prod']),
                     'c': peer('nC', 'theirs', 2)}}))
        net = config.tailnet()
        self.assertEqual(calls, [['tailscale', 'status', '--json']])
        self.assertEqual((net['ips'], net['name'], net['login']),
                         (['100.64.0.1', 'fd7a::1'], 'box.tail0.ts.net', 'me@example.test'))
        self.assertEqual([d['id'] for d in net['devices']], ['nA'])


class WordsTest(unittest.TestCase):
    S = {'pane_pid': '10', 'title': 'bash — tmp', 'label': ''}

    def test_names(self):
        info = {'10': {'name': 'cc Pulse', 'status': 'busy', 'since': 0}}
        self.assertEqual(claude.describe(self.S, {}), ('bash — tmp', 'bash — tmp'))
        self.assertEqual(claude.describe(self.S, info), ('cc Pulse', 'cc Pulse'))
        self.assertEqual(claude.describe({**self.S, 'label': 'Mine'}, info), ('Mine', 'cc Pulse'))

    def test_states(self):
        self.assertEqual(claude.state(self.S, {}), ('shell', 'bash — tmp'))
        self.assertEqual(claude.state(self.S, {'10': {'name': 'x', 'status': 'busy', 'since': 0}})[0], 'working')
        self.assertEqual(claude.state(self.S, {'10': {'name': 'x', 'status': 'idle', 'since': 0}}),
                         ('idle', 'Claude is idle'))

    def test_ago(self):
        now = 1_000_000
        for seconds, words in ((30, 'just now'), (600, '10 min'), (3 * 3600, '3 h'), (4 * 86400, '4 days')):
            self.assertEqual(claude.ago(now - seconds, now), words)
        self.assertEqual(claude.ago(0, now), '')


if __name__ == '__main__':
    unittest.main()
