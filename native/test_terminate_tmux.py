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


if __name__ == '__main__':
    unittest.main()
