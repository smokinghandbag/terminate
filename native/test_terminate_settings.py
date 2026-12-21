"""Settings and the words on the Home screen. Run: python3 -m unittest -v test_terminate_settings."""
import datetime
import json
import os
import stat
import subprocess
import sys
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
        self.assertEqual(calls, [[config.TAILSCALE, 'whois', '--json', '100.64.0.9']])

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
        self.assertEqual(calls, [[config.TAILSCALE, 'status', '--json']])
        self.assertEqual((net['ips'], net['name'], net['login']),
                         (['100.64.0.1', 'fd7a::1'], 'box.tail0.ts.net', 'me@example.test'))
        self.assertEqual([d['id'] for d in net['devices']], ['nA'])


class StarterTest(unittest.TestCase):
    def test_the_starter_command_is_one_typeable_line(self):
        self.assertEqual(config.starter(), {'command': '', 'run': False})
        self.assertEqual(config.set_starter('  claude --resume\nrm -rf x\t\x1b[A ', True),
                         {'command': 'claude --resume rm -rf x  [A', 'run': True})  # a newline would press Enter
        self.assertEqual(config.starter(), {'command': 'claude --resume rm -rf x  [A', 'run': True})
        self.assertEqual(len(config.set_starter('x' * 2000, 'yes')['command']), 500)
        self.assertIs(config.starter()['run'], False)  # only a plain yes switches running on
        settings = config.load()
        settings['starter'] = 'nonsense'
        config.save(settings)
        self.assertEqual(config.starter(), {'command': '', 'run': False})


class TilesTest(unittest.TestCase):
    START = [['computer', 'activity'], ['sessions'], ['containers']]
    THREE, TWO, ONE = [[0], [1], [2]], [[0, 2], [1]], [[0, 1, 2]]  # which columns share one on screen

    def test_a_saved_arrangement_keeps_each_known_tile_once(self):
        self.assertEqual(config.tiles(None, self.START), self.START)
        self.assertEqual(config.tiles([['sessions', 'gone', 'sessions'], 'nonsense'], self.START),
                         [['sessions', 'computer', 'activity'], [], ['containers']])

    def test_a_dropped_tile_lands_where_it_was_dropped(self):
        tiles = config.move_tile(self.START, self.THREE, 'containers', 0, 'computer')
        self.assertEqual(tiles, [['containers', 'computer', 'activity'], ['sessions'], []])
        tiles = config.move_tile(tiles, self.THREE, 'activity', 2)  # into an empty column
        self.assertEqual(tiles, [['containers', 'computer'], ['sessions'], ['activity']])
        # Two columns on screen: the first and third share one. The moved tile joins its neighbour's.
        tiles = config.move_tile(tiles, self.TWO, 'computer', 1)
        self.assertEqual(tiles, [['containers'], ['sessions', 'computer'], ['activity']])
        tiles = config.move_tile(tiles, self.TWO, 'sessions', 0, 'activity')
        self.assertEqual(tiles, [['containers', 'sessions'], ['computer'], ['activity']])
        tiles = config.move_tile(tiles, self.ONE, 'activity', 0, 'containers')  # to the very top
        self.assertEqual(tiles, [['activity', 'containers', 'sessions'], ['computer'], []])
        self.assertEqual(sorted(sum(tiles, [])), sorted(sum(self.START, [])))  # none lost, none twice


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
        waiting = {'10': {'name': 'x', 'status': 'waiting', 'waiting': 'input needed', 'since': 0}}
        self.assertEqual(claude.state(self.S, waiting), ('waiting', 'Waiting for you: input needed'))

    def test_home_lists_the_ones_that_need_you_first(self):
        sessions = [{'pane_pid': str(pid), 'title': 'bash', 'label': ''} for pid in range(5)]
        info = {'0': {'status': 'idle', 'since': 100}, '1': {'status': 'busy', 'since': 50},
                '2': {'status': 'waiting', 'since': 10}, '3': {'status': 'idle', 'since': 200}}  # 4 is a shell
        self.assertEqual([s['pane_pid'] for s in claude.order(sessions, info)], ['2', '1', '3', '0', '4'])

    def test_ago(self):
        now = 1_000_000
        for seconds, words in ((30, 'just now'), (600, '10 min'), (3 * 3600, '3 h'), (4 * 86400, '4 days')):
            self.assertEqual(claude.ago(now - seconds, now), words)
        self.assertEqual(claude.ago(0, now), '')

    def test_short_numbers(self):
        self.assertEqual([claude.short(n) for n in (0, 950, 12_345, 3_290_000, 2_500_000_000)],
                         ['0', '950', '12.3k', '3.3M', '2.5B'])


class TokensTest(unittest.TestCase):
    def test_todays_tokens_are_counted_once_and_as_they_arrive(self):
        base = tempfile.mkdtemp(prefix='terminate-test-')
        os.makedirs(f'{base}/sessions')
        os.makedirs(f'{base}/projects/-home-me/abc/subagents')
        with open(f'{base}/sessions/1.json', 'w') as f:
            json.dump({'pid': 1, 'sessionId': 'abc'}, f)
        now = datetime.datetime.now(datetime.timezone.utc)

        def reply(name, days_ago, fresh, written, reread):
            stamp = (now - datetime.timedelta(days=days_ago)).strftime('%Y-%m-%dT%H:%M:%S.000Z')
            usage = {'input_tokens': 1, 'cache_creation_input_tokens': fresh - 1, 'output_tokens': written,
                     'cache_read_input_tokens': reread}
            return json.dumps({'type': 'assistant', 'timestamp': stamp, 'message': {'id': name, 'usage': usage}}) + '\n'

        main = f'{base}/projects/-home-me/abc.jsonl'
        with open(main, 'w') as f:
            for n in range(3000):  # days of older work, more than the reader will wade through
                f.write(reply(f'old{n}', 2, 1000, 1000, 1000))
            f.write(json.dumps({'type': 'user', 'message': {'content': 'hello'}}) + '\n')  # undated
            f.write(reply('m1', 0, 100, 20, 5000) * 3)  # one reply, written as three lines
        with open(f'{base}/projects/-home-me/abc/subagents/agent-1.jsonl', 'w') as f:
            f.write(reply('s1', 0, 50, 5, 0))  # a sub-agent counts towards its session

        real, claude.BASE = claude.BASE, base
        try:
            tokens = claude.Tokens()
            tokens.refresh(0)
            used = tokens.of({'id': 'abc'})
            self.assertEqual((used['tokens'], used['text']), (175, '175'))
            self.assertIn('5.0k re-read', used['about'])
            self.assertIn('now 5.1k tokens long', used['about'])
            with open(main, 'a') as f:
                f.write(reply('m2', 0, 1000, 500, 0))
                f.write('{"type":"assistant","mess')  # still being written
            tokens.refresh(0)
            self.assertEqual(tokens.of({'id': 'abc'})['tokens'], 1675)
            self.assertEqual(tokens.of({'id': 'someone-else'}), {'tokens': 0, 'text': '0', 'about': ''})
            self.assertEqual(tokens.of(None)['tokens'], 0)  # a plain shell

            sessions = [{'pane_pid': '10', 'title': 't', 'label': 'Mine', 'color': '2'},
                        {'pane_pid': '11', 'title': 'bash', 'label': '', 'color': ''}]
            rows = tokens.rows(sessions, {'10': {'name': 'x', 'id': 'abc'}})
            self.assertEqual(rows['total'], '1.7k')
            self.assertEqual([(r['name'], r['percent'], r['figure'], r['color']) for r in rows['rows']],
                             [('Mine', 100, '1.7k', '2')])
        finally:
            claude.BASE = real


class HistoryTest(unittest.TestCase):
    def test_only_a_sessions_settings_are_kept_from_its_command_line(self):
        argv = ['claude', '--dangerously-skip-permissions', '--resume', 'abc', '--model', 'opus', 'fix the bug',
                '--add-dir', '../a', '../b', '-p', '--effort=high', '--session-id', 'x', '--remote-control']
        self.assertEqual(claude.kept(argv), ['--dangerously-skip-permissions', '--model', 'opus', '--add-dir', '../a',
                                             '../b', '--effort=high', '--remote-control'])
        self.assertEqual(claude.kept(['claude', '--remote-control', 'My name', '--continue']),
                         ['--remote-control', 'My name'])
        self.assertEqual(claude.kept(['claude']), [])

    def test_a_closed_session_is_reopened_as_it_was(self):
        base = tempfile.mkdtemp(prefix='terminate-test-')
        os.makedirs(f'{base}/sessions')
        # A stand-in for a running session: a process whose command line carries claude's options.
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)', '--dangerously-skip-permissions',
                                  '--resume', 'old-id', '--model', 'opus', 'a prompt; rm -rf x'])
        self.addCleanup(child.kill)
        with open(f'{base}/sessions/{child.pid}.json', 'w') as f:
            json.dump({'pid': child.pid, 'sessionId': 'aaaa-1111', 'kind': 'interactive', 'cwd': base,
                       'name': 'TMUX: cc Test', 'version': '1.0.0', 'bridgeSessionId': 'session_x'}, f)
        with open(f'{base}/sessions/1.json', 'w') as f:  # a background job is no session to reopen
            json.dump({'pid': os.getpid(), 'sessionId': 'bbbb-2222', 'kind': 'background', 'cwd': base}, f)
        real = claude.BASE, claude.HISTORY
        claude.BASE, claude.HISTORY = base, f'{base}/history.json'
        self.addCleanup(lambda: setattr(claude, 'BASE', real[0]) or setattr(claude, 'HISTORY', real[1]))

        history = claude.History()
        self.assertEqual(history.rows()['rows'], [])  # before the first look, nothing counts as closed
        history.record(0)
        self.assertEqual(history.rows()['rows'], [])  # it is running: nothing to reopen
        self.assertIsNone(history.reopen('aaaa-1111'))
        self.assertEqual(stat.S_IMODE(os.stat(claude.HISTORY).st_mode), 0o600)

        child.kill()
        child.wait()
        history.record(0)
        row, = history.rows()['rows']
        command = 'claude --resume aaaa-1111 --dangerously-skip-permissions --model opus --remote-control'
        self.assertEqual((row['name'], row['about'], row['command']),
                         ('cc Test', 'Closed just now · skips permissions · remote control', command))
        self.assertIsNone(history.reopen('bbbb-2222'))
        self.assertIsNone(history.reopen('no such; rm -rf x'))
        self.assertEqual(history.reopen('aaaa-1111'), (command, base))
        self.assertEqual(history.rows()['rows'], [])  # off the list while it starts up again
        self.assertIsNone(history.reopen('aaaa-1111'))  # a second press does not start it twice


if __name__ == '__main__':
    unittest.main()
