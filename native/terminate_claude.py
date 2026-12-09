"""What Claude Code says about its own sessions, so a tab can carry the session's name and state, and
Home can say what each one used today. Reads only: Claude Code keeps one file per live process in
~/.claude/sessions, and each session's transcript under ~/.claude/projects. No GTK imports."""
import datetime
import glob
import json
import os
import threading
import time

BASE = os.path.expanduser('~/.claude')
RANK = ('waiting', 'working', 'idle', 'shell')  # the order Home lists sessions in


def sessions():
    """{pid of a tmux pane: {'name', 'status', 'waiting', 'since', 'id'}}. A session is a child of the
    pane's shell, or the pane's own process, so it is listed under both pids."""
    found = {}
    for path in glob.glob(f'{BASE}/sessions/*.json'):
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
