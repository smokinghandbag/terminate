"""Every tmux command the app runs. No GTK imports, so plain Python can test it."""
import os
import shutil
import subprocess
import threading
import time

# Apps started from a launcher can get a minimal PATH.
BIN = shutil.which('tmux') or next(
    (p for p in ('/usr/local/bin/tmux', '/usr/bin/tmux') if os.path.exists(p)), None)

# TMUX is dropped so that starting the app from inside tmux does not make attach refuse to nest.
ENV = {k: v for k, v in os.environ.items() if k not in ('TMUX', 'TMUX_PANE')}
ENV.update(TERM='xterm-256color', COLORTERM='truecolor')
ENV.setdefault('LANG', 'en_US.UTF-8')

# Set on each session the app creates, never globally, so other tmux clients on a shared server keep
# their status bar. The tab strip replaces it.
OPTIONS = {'status': 'off', 'mouse': 'on'}

# A tab's name and colour live on its session as user options: every Terminate window sees them,
# and nothing else in tmux reads them.
NAME, COLOR = '@terminate-name', '@terminate-color'

FIELDS = ('id', 'name', 'command', 'folder', 'pane_pid', 'clients', 'created', 'mouse', 'label', 'color')
SESSION_FORMAT = '\t'.join(f'#{{{f}}}' for f in (
    'session_id', 'session_name', 'pane_current_command', 'b:pane_current_path', 'pane_pid',
    'session_attached', 'session_created', 'mouse', NAME, COLOR))


def literal(text):
    """tmux reads an argument ending in ';' as a command separator unless it is escaped."""
    return text[:-1] + '\\;' if text.endswith(';') else text


class Tmux:
    def __init__(self, socket):
        self.socket = socket
        self.bin = BIN
        self.env = ENV
        self.base = ['-u', '-L', socket]

    def run(self, *args):
        out = subprocess.run([self.bin, *self.base, *args], env=self.env, check=True,
                             capture_output=True, text=True)
        return out.stdout.strip()

    def sessions(self):
        """Every session in creation order, as dicts of FIELDS plus title ("command — folder").
        Ids look like "$7" and count up. [] when no server runs."""
        try:
            out = self.run('list-sessions', '-F', SESSION_FORMAT)
        except subprocess.CalledProcessError:
            return []
        result = []
        for line in filter(None, out.split('\n')):
            s = dict(zip(FIELDS, (line.split('\t') + [''] * len(FIELDS))[:len(FIELDS)]))
            s['title'] = f"{s['command']} — {s['folder']}" if s['folder'] else s['command']
            result.append(s)
        return sorted(result, key=lambda s: int(s['id'][1:]))

    def create(self, command='', run=False, folder=''):
        """A new session, by its id, in a folder (home unless given). A command is typed at its
        prompt, and run if asked."""
        folder = folder if folder and os.path.isdir(folder) else os.path.expanduser('~')
        sid = self.run('new-session', '-d', '-P', '-F', '#{session_id}', '-c', folder)
        args = []
        for name, value in OPTIONS.items():
            args += ['set', '-t', sid, name, value, ';']
        self.run(*args)
        if command:  # in its own time: the shell has yet to start, and the caller should not wait for it
            threading.Thread(target=self.type, args=(sid, command, run), daemon=True).start()
        return sid

    def type(self, sid, text, enter=False, patience=3):
        """Type into a session as if at its keyboard, once its shell has drawn a prompt: typed
        sooner, the text would show twice. With `enter`, press Enter after it."""
        try:
            deadline = time.monotonic() + patience
            while time.monotonic() < deadline and not self.run('capture-pane', '-p', '-t', sid):
                time.sleep(0.1)
            self.run('send-keys', '-t', sid, '-l', '--', literal(text))
            if enter:
                self.run('send-keys', '-t', sid, 'Enter')
        except subprocess.CalledProcessError:
            pass  # the session ended first

    def running(self):
        """Is the tmux server up? Starting it is left to the desktop: a server started from a
        background service dies with that service."""
        try:
            self.run('list-sessions', '-F', '')
            return True
        except subprocess.CalledProcessError:
            return False

    def mouse_on(self, s):
        """Let the wheel scroll a session's history. Without tmux's mouse mode a terminal turns the
        wheel into arrow keys, which only walk through the program's input history."""
        if s['mouse'] != '1':  # tmux reports an on/off option as 1 or 0
            self.run('set', '-t', s['id'], 'mouse', 'on')

    def kill(self, sid):
        try:
            self.run('kill-session', '-t', sid)
        except subprocess.CalledProcessError:
            pass  # already gone; its tab closes when the client exits

    def set_label(self, sid, text):
        """Name a session's tab; an empty text goes back to the automatic name. Tabs and newlines become
        spaces (a tab would split the session's line in sessions())."""
        text = ' '.join(text.split())
        if text:
            self.run('set', '-t', sid, NAME, literal(text))
        else:
            self.run('set', '-u', '-t', sid, NAME)

    def set_color(self, sid, index):
        self.run('set', '-t', sid, COLOR, str(index))

    def newest_buffer(self):
        """(name, text) of the most recent paste buffer, or None."""
        try:
            name = self.run('list-buffers', '-F', '#{buffer_name}').split('\n')[0]
            return (name, self.run('show-buffer', '-b', name)) if name else None
        except subprocess.CalledProcessError:
            return None

    def attach_argv(self, sid, watch=False):
        """The command for one client. A watching client cannot type and leaves the window's size alone."""
        flags = ['-f', 'read-only,ignore-size'] if watch else []
        return [self.bin, *self.base, 'attach-session', '-t', sid, *flags]

    def client_size(self, sid):
        """(columns, rows) a client needs to show the session's window whole: the window plus its
        status lines. None when the session is gone."""
        try:
            width, height, status = self.run(
                'display-message', '-p', '-t', sid, '#{window_width} #{window_height} #{status}').split()
        except (subprocess.CalledProcessError, ValueError):
            return None
        lines = 0 if status == 'off' else int(status) if status.isdigit() else 1
        return int(width), int(height) + lines
