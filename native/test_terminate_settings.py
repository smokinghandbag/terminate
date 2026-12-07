"""Settings and the words on the Home screen. Run: python3 -m unittest -v test_terminate_settings."""
import os
import stat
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
