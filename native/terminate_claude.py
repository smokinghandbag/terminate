"""What Claude Code says about its own sessions, so a tab can carry the session's name and state, and
Home can say what each one used today. Reads only: Claude Code keeps one file per live process in
~/.claude/sessions, and each session's transcript under ~/.claude/projects. No GTK imports."""
import datetime
import glob
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time

import terminate_config as config

BASE = os.path.expanduser('~/.claude')
RANK = ('waiting', 'working', 'idle', 'shell')  # the order Home lists sessions in
HISTORY = os.path.join(config.CONFIG_HOME, 'terminate', 'history.json')
REMEMBERED, LISTED = 40, 8  # sessions kept in the history; closed ones shown on Home
# The options that say how a session was set up, given again when it is reopened, and how many
# words follow each: a number, None for "one, if the next word is not an option", '*' for "all up
# to the next option". Anything else on the command line is left behind: above all the prompt, and
# which conversation it resumed.
KEPT = {'--dangerously-skip-permissions': 0, '--allow-dangerously-skip-permissions': 0, '--permission-mode': 1,
        '--remote-control': None, '--remote-control-session-name-prefix': 1, '--model': 1, '--effort': 1,
        '--fallback-model': 1, '--chrome': 0, '--no-chrome': 0, '--ide': 0, '--verbose': 0, '--settings': 1,
        '--agent': 1, '--plugin-dir': 1, '--add-dir': '*', '--mcp-config': '*'}


def process(pid):
    """(parent's pid, when it started, command line) of a running process, or None. Linux says it
    under /proc. A Mac has no /proc, so `ps` is asked; its command line comes back as one line, so a
    word with a space in it arrives as two."""
    try:
        if sys.platform == 'darwin':
            out = subprocess.run(['ps', '-o', 'ppid=,lstart=,args=', '-p', str(int(pid))], capture_output=True,
                                 text=True, timeout=5, env={**os.environ, 'TZ': 'UTC', 'LC_ALL': 'C'}).stdout.split()
            return out[0], ' '.join(out[1:6]), out[6:]
        with open(f'/proc/{pid}/stat') as f:
            fields = f.read().rsplit(')', 1)[1].split()
        with open(f'/proc/{pid}/cmdline') as f:
            return fields[1], fields[19], f.read().split('\0')[:-1]
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None


def sessions():
    """{pid of a tmux pane: {'name', 'status', 'waiting', 'since', 'id'}}. A session is a child of the
    pane's shell, or the pane's own process, so it is listed under both pids."""
    found = {}
    for path in glob.glob(f'{BASE}/sessions/*.json'):
        try:
            with open(path) as f:
                info = json.load(f)
            pid = str(info['pid'])
            ppid = process(pid)[0]
        except (OSError, ValueError, KeyError, TypeError):
            continue  # not running any more, or not a file we understand
        entry = {
            'name': (info.get('name') or '').removeprefix('TMUX: '),
            'status': info.get('status') or '',
            'waiting': info.get('waitingFor') or '',
            'since': (info.get('statusUpdatedAt') or 0) / 1000,
            'id': info.get('sessionId') or '',
        }
        found[pid] = found[ppid] = entry
    return found


def describe(s, claude):
    """(what the tab shows, the automatic name underneath) for a tmux session."""
    auto = (claude.get(s['pane_pid']) or {}).get('name') or s['title']
    return s['label'] or auto, auto


def state(s, claude):
    """A session in a few words: ('waiting' | 'working' | 'idle' | 'shell', text)."""
    info = claude.get(s['pane_pid'])
    if not info:
        return 'shell', s['title']
    if info['status'] == 'busy':
        return 'working', 'Claude is working'
    age = ago(info['since'])
    since = f' · {age}' if age else ''
    if info['status'] == 'waiting':
        return 'waiting', 'Waiting for you' + (f": {info['waiting']}" if info.get('waiting') else '') + since
    return 'idle', 'Claude is idle' + since


def order(sessions, claude):
    """Sessions as Home lists them: the ones waiting for you, then the ones at work, then the idle
    ones and the plain shells. Within each, whichever changed last comes first."""
    return sorted(sessions, key=lambda s: (RANK.index(state(s, claude)[0]),
                                           -(claude.get(s['pane_pid']) or {}).get('since', 0)))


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


def short(n):
    """12345678 as '12.3M'."""
    for size, unit in ((1e9, 'B'), (1e6, 'M'), (1e3, 'k')):
        if n >= size:
            return f'{n / size:.1f}{unit}'
    return str(round(n))


def first_line_since(f, size, since):
    """Where in a transcript the lines stamped at or after a moment begin. Lines are in time order, so
    this halves its way there instead of reading a file that can be hundreds of megabytes."""
    low, high = 0, size
    while high - low > 64 * 1024:
        middle = (low + high) // 2
        f.seek(middle)
        f.readline()  # the rest of a line we landed inside
        stamp = None
        while stamp is None and f.tell() < high:
            try:
                stamp = json.loads(f.readline()).get('timestamp')
            except (ValueError, AttributeError):
                pass  # not every line is dated
        if stamp is None or stamp >= since:
            high = middle
        else:
            low = middle
    return low


class Tokens:
    """What each Claude Code session used today, read from its transcripts as they grow. A session's
    sub-agents write transcripts of their own in a folder beside it; they count towards the session."""
    NOTHING = {'fresh': 0, 'written': 0, 'reread': 0, 'context': 0}

    def __init__(self):
        self.lock = threading.Lock()
        self.day, self.at = None, 0
        self.files = {}    # transcript: how many bytes of it are counted
        self.seen = set()  # replies already counted: Claude Code writes one reply as several lines
        self.used = {}     # session id: fresh input, output, input re-read from cache, context now

    def refresh(self, every=10):
        """Safe to call often: it reads what is new at most once in `every` seconds."""
        now = time.monotonic()
        if now - self.at < every:
            return
        self.at = now
        midnight = datetime.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        since = midnight.astimezone(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')  # as transcripts write it
        if midnight != self.day:
            self.day, self.files, self.seen, self.used = midnight, {}, set(), {}
        used = {sid: dict(counts) for sid, counts in self.used.items()}  # readers keep the old one meanwhile
        for path in glob.glob(f'{BASE}/sessions/*.json'):
            try:
                with open(path) as f:
                    sid = json.load(f)['sessionId']
            except (OSError, ValueError, KeyError, TypeError):
                continue
            for main in glob.glob(f'{BASE}/projects/*/{glob.escape(sid)}.jsonl'):
                beside = [os.path.join(folder, name) for folder, _, names in os.walk(main[:-len('.jsonl')])
                          for name in names if name.endswith('.jsonl')]
                for transcript in [main] + beside:
                    try:
                        if os.path.getmtime(transcript) >= midnight.timestamp():
                            self.read(transcript, since, used.setdefault(sid, dict(self.NOTHING)), transcript == main)
                    except OSError:
                        pass  # gone since we listed it
        with self.lock:
            self.used = used

    def read(self, transcript, since, counts, main):
        with open(transcript, 'rb') as f:
            if transcript not in self.files:
                self.files[transcript] = first_line_since(f, os.path.getsize(transcript), since)
            f.seek(self.files[transcript])
            for line in f:
                if not line.endswith(b'\n'):
                    break  # still being written: next time
                self.files[transcript] += len(line)
                if b'"usage"' not in line or b'"assistant"' not in line:
                    continue  # most lines; saves parsing them
                try:
                    entry = json.loads(line)
                    message = entry['message']
                    usage, reply = message['usage'], message['id']
                except (ValueError, KeyError, TypeError):
                    continue
                if entry.get('type') != 'assistant' or entry.get('timestamp', '') < since or reply in self.seen:
                    continue
                self.seen.add(reply)
                fresh = (usage.get('input_tokens') or 0) + (usage.get('cache_creation_input_tokens') or 0)
                reread = usage.get('cache_read_input_tokens') or 0
                counts['fresh'] += fresh
                counts['written'] += usage.get('output_tokens') or 0
                counts['reread'] += reread
                if main:
                    counts['context'] = fresh + reread  # what the latest reply had in front of it

    def of(self, info):
        """A session's tokens today, as both Home screens show them: what it read for the first time
        plus what it wrote. Re-reading its own cached conversation is left out of the figure, and
        said in the words."""
        with self.lock:
            used = self.used.get((info or {}).get('id')) or self.NOTHING
        tokens = used['fresh'] + used['written']
        about = (f"Today: {short(used['written'])} written by Claude and {short(used['fresh'])} read for the "
                 f"first time, plus {short(used['reread'])} re-read from its cache. "
                 f"Its conversation is now {short(used['context'])} tokens long.")
        return {'tokens': tokens, 'text': short(tokens), 'about': about if tokens else ''}

    def rows(self, sessions, claude):
        """Today's tokens as Home draws them: the total, and a row per session that used any, the
        one that used most first and the others measured against it."""
        found = []
        for s in sessions:
            used = self.of(claude.get(s['pane_pid']))
            if used['tokens']:
                found.append((used['tokens'], describe(s, claude)[0], s['color'], used))
        most = max((f[0] for f in found), default=0)
        return {'total': short(sum(f[0] for f in found)),
                'rows': [{'name': name, 'percent': round(100 * tokens / most), 'figure': used['text'], 'detail': '',
                          'more': used['about'], 'level': '', 'color': color}
                         for tokens, name, color, used in sorted(found, key=lambda f: -f[0])]}


def running(info):
    """Is the process a session file names still that session? Its start time is compared, because
    process ids come round again."""
    found = process(info.get('pid'))
    # Claude Code records the start as the system tells it: a tick count on Linux, a date on a Mac.
    return bool(found) and (not info.get('procStart') or found[1] == ' '.join(str(info['procStart']).split()))


def kept(argv):
    """The words of a claude command line worth giving again when its session is reopened."""
    words, at = [], 1
    while at < len(argv):
        word = argv[at]
        at += 1
        takes = KEPT.get(word.split('=', 1)[0], -1)
        if takes == -1:
            continue
        words.append(word)
        most = 0 if '=' in word else {None: 1, '*': len(argv)}.get(takes, takes)
        while most and at < len(argv) and not argv[at].startswith('-'):
            words.append(argv[at])
            at, most = at + 1, most - 1
    return words


def reopening(entry):
    """The command that picks a closed session up where it left off, set up as it was."""
    words = ['claude', '--resume', entry['id']] + entry['options']
    if entry['remote'] and '--remote-control' not in entry['options']:
        words.append('--remote-control')  # it was switched on inside the session; last, as a name may follow it
    return ' '.join(shlex.quote(word) for word in words)


def installed():
    """The version of Claude Code a new session would run, '' when that cannot be told. Its
    installer keeps each version in a file named after it, and points `claude` at the current one."""
    path = shutil.which('claude') or os.path.expanduser('~/.local/bin/claude')
    for _ in range(8):  # on a Mac the version's file is itself a link, into an app bundle: stop at the name
        if re.fullmatch(r'\d+(\.\d+)+', os.path.basename(path)):
            return os.path.basename(path)
        if not os.path.islink(path):
            break
        path = os.path.join(os.path.dirname(path), os.readlink(path))
    return ''


class History:
    """The Claude Code sessions seen running, so that one that has closed can be reopened as it was:
    in its folder, with its options, and with remote control if it had that on. Kept in a file, as
    the desktop app and the remote view both look after it."""

    def __init__(self):
        self.lock = threading.Lock()
        self.at, self.live = 0, {}  # session id: version, of those running now

    def load(self):
        try:
            with open(HISTORY) as f:
                entries = json.load(f)
        except (OSError, ValueError):
            return {}
        return {sid: e for sid, e in entries.items() if isinstance(e, dict)} if isinstance(entries, dict) else {}

    def save(self, entries):
        os.makedirs(os.path.dirname(HISTORY), exist_ok=True)
        with open(os.open(HISTORY + '.tmp', os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as f:
            json.dump(entries, f, indent=1)
        os.replace(HISTORY + '.tmp', HISTORY)

    def record(self, every=10):
        """Note every session running now. Safe to call often: it looks at most once in `every` seconds."""
        if time.monotonic() - self.at < every:
            return
        self.at = time.monotonic()
        entries, live, now, changed = self.load(), {}, time.time(), False
        for path in glob.glob(f'{BASE}/sessions/*.json'):
            try:
                with open(path) as f:
                    info = json.load(f)
                sid = info['sessionId']
                if info.get('kind') != 'interactive' or not running(info):
                    continue
                argv = process(info['pid'])[2]
            except (OSError, ValueError, KeyError, TypeError):
                continue
            live[sid] = info.get('version') or ''
            entry = {'id': sid, 'name': (info.get('name') or '').removeprefix('TMUX: '),
                     'folder': info.get('cwd') or '', 'options': kept(argv),
                     'remote': bool(info.get('bridgeSessionId')), 'version': live[sid]}
            old = entries.get(sid, {})
            if {key: old.get(key) for key in entry} != entry or now - old.get('seen', 0) > 60:
                entries[sid], changed = {**entry, 'seen': now}, True
        if changed:
            newest = sorted(entries.values(), key=lambda e: -e.get('seen', 0))[:REMEMBERED]
            self.save({e['id']: e for e in newest if e.get('id')})
        with self.lock:
            self.live = live

    def closed(self):
        """(the sessions that are no longer running, the latest first; those that are). Nothing
        counts as closed before the first look at what is running."""
        with self.lock:
            live = dict(self.live)
        if not self.at:
            return [], live
        now = time.time()
        return [e for e in sorted(self.load().values(), key=lambda e: -e.get('seen', 0))
                if e.get('id') and e['id'] not in live and now - e.get('reopened', 0) > 60], live

    def rows(self):
        """What Home's History shows: a line about the installed version, and the closed sessions,
        the latest first."""
        closed, live = self.closed()
        rows = []
        for e in closed[:LISTED]:
            since = ago(e.get('seen'))
            words = ['Closed just now' if since == 'just now' else f'Closed {since} ago']
            options = e.get('options') or []
            if '--dangerously-skip-permissions' in options:
                words.append('skips permissions')
            if e.get('remote') or '--remote-control' in options:
                words.append('remote control')
            rows.append({'id': e['id'], 'name': e.get('name') or 'Claude session', 'about': ' · '.join(words),
                         'command': reopening({'options': options, 'remote': e.get('remote'), 'id': e['id']})})
        current = installed()
        behind = sum(1 for version in live.values() if version and version != current)
        note = f'Claude Code {current} is installed.' if current else ''
        if current and behind:
            note += (f" {behind} open session{' runs' if behind == 1 else 's run'} an older version: "
                     'end one, then reopen it here, to move it to the new one.')
        return {'note': note, 'rows': rows}

    def reopen(self, sid):
        """(command, folder) that pick a closed session up again, or None if it is not one. It then
        leaves the list for a minute, by when it shows as running."""
        entries = self.load()
        entry = next((e for e in self.closed()[0] if e['id'] == sid), None)
        if not entry:
            return None
        entries[sid]['reopened'] = time.time()
        self.save(entries)
        return reopening({'options': entry.get('options') or [], 'remote': entry.get('remote'), 'id': sid}), \
            entry.get('folder') or ''
