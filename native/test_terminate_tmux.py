"""terminate_tmux against a throwaway tmux server. Run: python3 -m unittest -v (from native/)."""
import os
import subprocess
import time
import unittest

os.environ['TMUX'] = '/tmp/elsewhere,1,0'  # pretend the app was started from inside another tmux
from terminate_tmux import Tmux  # noqa: E402

SOCKET = f'terminate-test-{os.getpid()}'
tmux = Tmux(SOCKET)


def raw(*args):
    return subprocess.run([tmux.bin, '-u', '-L', SOCKET, *args], env=tmux.env, check=True,
                          capture_output=True, text=True).stdout.strip()


def ids():
    return [s['id'] for s in tmux.sessions()]


class TmuxTest(unittest.TestCase):
    # Numbered so they run in order against one server.
    @classmethod
    def tearDownClass(cls):
        try:
            path = raw('display-message', '-p', '#{socket_path}')
            raw('kill-server')
            os.remove(path)
        except Exception:
            pass

    def test_1_drops_outer_tmux(self):
        self.assertNotIn('TMUX', tmux.env)
        self.assertTrue(tmux.bin)

    def test_2_no_server_no_sessions(self):
        self.assertEqual(tmux.sessions(), [])

    def test_3_creates_in_order_past_ten(self):
        created = [tmux.create() for _ in range(11)]
        self.assertRegex(created[0], r'^\$\d+$')
        self.assertEqual(ids(), created)

    def test_4_options_per_session_not_global(self):
        sid = ids()[0]
        self.assertEqual(raw('show-options', '-t', sid, '-v', 'status'), 'off')
        self.assertEqual(raw('show-options', '-t', sid, '-v', 'mouse'), 'on')
        self.assertNotEqual(raw('show-options', '-gv', 'status'), 'off')
        other = raw('new-session', '-d', '-P', '-F', '#{session_id}')
        self.assertEqual(raw('show-options', '-t', other), '')
        raw('kill-session', '-t', other)

    def test_5_titles(self):
        sid = ids()[0]
        raw('send-keys', '-t', sid, 'cd /tmp', 'Enter')
        for _ in range(30):
            title = tmux.sessions()[0]['title']
            if title.endswith(' — tmp'):
                break
            time.sleep(0.1)
        self.assertRegex(title, r'^\S+ — tmp$')

    def test_6_kill(self):
        first, *rest = ids()
        tmux.kill(first)
        tmux.kill(first)  # already gone: no error
        self.assertEqual(ids(), rest)

    def test_6b_labels_and_colours(self):
        sid = ids()[0]
        first = lambda: tmux.sessions()[0]
        self.assertEqual((first()['label'], first()['color']), ('', ''))
        for text in ('Pulse work', '-x', 'ends with;', 'tab\there? no: ünïcode ✓'):
            tmux.set_label(sid, text)
            self.assertEqual(first()['label'], text.replace('\t', ' '))
        tmux.set_label(sid, '')
        self.assertEqual(first()['label'], '')
        tmux.set_color(sid, 3)
        self.assertEqual(first()['color'], '3')
        self.assertTrue(first()['pane_pid'].isdigit())
        self.assertEqual(first()['name'], raw('display-message', '-p', '-t', sid, '#{session_name}'))

    def test_7_newest_buffer(self):
        raw('set-buffer', 'hello')
        self.assertEqual(tmux.newest_buffer()[1], 'hello')

    def test_8_attach_argv(self):
        self.assertEqual(tmux.attach_argv('$3'), [tmux.bin, '-u', '-L', SOCKET, 'attach-session', '-t', '$3'])

    def pane(self, sid, wanted, seconds=5):
        """The session's screen, once it shows what is wanted (or after a few seconds, as it is)."""
        deadline = time.time() + seconds
        while wanted not in raw('capture-pane', '-p', '-t', sid) and time.time() < deadline:
            time.sleep(0.1)
        return raw('capture-pane', '-p', '-t', sid)

    def test_9a_a_starter_command_is_typed_and_waits_for_enter(self):
        sid = tmux.create('echo starter-$((6*7));')  # ends in the character tmux reads as "next command"
        screen = self.pane(sid, 'echo starter-$((6*7));')
        self.assertIn('echo starter-$((6*7));', screen)
        time.sleep(0.5)
        self.assertNotIn('starter-42', raw('capture-pane', '-p', '-t', sid))  # typed, not run
        raw('send-keys', '-t', sid, 'Enter')
        self.assertIn('starter-42', self.pane(sid, 'starter-42'))
        tmux.kill(sid)

    def test_9b_a_starter_command_runs_when_asked(self):
        sid = tmux.create('echo starter-$((6*7))', run=True)
        self.assertIn('starter-42', self.pane(sid, 'starter-42'))
        self.assertEqual(raw('show-options', '-t', sid, '-v', 'mouse'), 'on')  # still set up as any session
        tmux.kill(sid)
        tmux.type(sid, 'echo too late')  # the session is gone: nothing happens, nothing is raised

    def test_9c_a_session_can_start_in_a_folder(self):
        sid = tmux.create(folder='/tmp')
        self.assertEqual(raw('display-message', '-p', '-t', sid, '#{pane_current_path}'), '/tmp')
        tmux.kill(sid)
        sid = tmux.create(folder='/no/such/folder')  # gone since: home instead
        self.assertEqual(raw('display-message', '-p', '-t', sid, '#{pane_current_path}'), os.path.expanduser('~'))
        tmux.kill(sid)


if __name__ == '__main__':
    unittest.main()
