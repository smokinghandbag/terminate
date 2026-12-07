"""What Claude Code says about its own sessions, so a tab can carry the session's name and state.
Reads only: Claude Code keeps one file per live process in ~/.claude/sessions. No GTK imports."""
import glob
import json
import os
import time


def sessions():
    """{pid of a tmux pane: {'name', 'status', 'since'}}. A session is a child of the pane's shell, or
    the pane's own process, so it is listed under both pids."""
    found = {}
    for path in glob.glob(os.path.expanduser('~/.claude/sessions/*.json')):
        try:
            with open(path) as f:
                info = json.load(f)
            pid = str(info['pid'])
            with open(f'/proc/{pid}/stat') as f:
                ppid = f.read().rsplit(')', 1)[1].split()[1]
        except (OSError, ValueError, KeyError, IndexError):
            continue  # not running any more, or not a file we understand
        entry = {
            'name': (info.get('name') or '').removeprefix('TMUX: '),
            'status': info.get('status') or '',
            'since': (info.get('statusUpdatedAt') or 0) / 1000,
        }
        found[pid] = found[ppid] = entry
    return found


def describe(s, claude):
    """(what the tab shows, the automatic name underneath) for a tmux session."""
    auto = (claude.get(s['pane_pid']) or {}).get('name') or s['title']
    return s['label'] or auto, auto


def state(s, claude):
    """A session in a few words: ('working' | 'idle' | 'shell', text)."""
    info = claude.get(s['pane_pid'])
    if not info:
        return 'shell', s['title']
    if info['status'] == 'busy':
        return 'working', 'Claude is working'
    age = ago(info['since'])
    return 'idle', f'Claude is idle · {age}' if age else 'Claude is idle'


def ago(then, now=None):
    """'5 min', '3 h', '2 days': how long since a moment, '' when unknown."""
    if not then:
        return ''
    seconds = max(0, (now or time.time()) - then)
    if seconds < 90:
        return 'just now'
    if seconds < 3600 * 1.5:
        return f'{round(seconds / 60)} min'
    if seconds < 86400 * 1.5:
        return f'{round(seconds / 3600)} h'
    return f'{round(seconds / 86400)} days'
