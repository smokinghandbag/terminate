"""The Home screen: tiles in up to three columns. How hard the computer is working, what the sessions
are doing and used today, the containers, and the app's few switches. A tile is moved by its header."""
import socket

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

import terminate_claude as claude  # noqa: E402
import terminate_config as config  # noqa: E402
import terminate_stats as stats  # noqa: E402

SPARK_HEIGHT = 30  # pixels for 100% of the CPU
# Where each tile starts, a list per column; with room for fewer columns, some share one. The window
# is at least so wide: so many columns. Keep in step with TILES and SHARED in web/app.js.
TILES = [['computer', 'activity'], ['sessions', 'history'], ['containers', 'starter', 'options', 'shortcuts']]
SHARED = {3: [[0], [1], [2]], 2: [[0, 2], [1]], 1: [[0, 1, 2]]}
WIDTHS = ((1180, 3), (760, 2), (0, 1))
MOVE = [Gtk.TargetEntry.new('terminate-tile', Gtk.TargetFlags.SAME_APP, 0)]
SHORTCUTS = [
    ('New tab', 'Ctrl+Shift+T'), ('Close tab', 'Ctrl+Shift+W'),
    ('Rename or recolour a tab', 'Ctrl+Shift+R'), ('All sessions', 'Ctrl+Shift+S'),
    ('Home', 'Ctrl+Shift+H'), ('Go to a tab', 'Ctrl+1 … 9, Ctrl+Tab'),
    ('Copy, paste', 'Ctrl+Shift+C, Ctrl+Shift+V'), ('Text size', 'Ctrl+=, Ctrl+-, Ctrl+0'),
]


def classes(widget, *names):
    ctx = widget.get_style_context()
    for name in names:
        ctx.add_class(name)
    return widget


def paint(bar, level, color=''):
    """Colour a meter: by how full it is ('', 'high' or 'full'), or in a session's own colour."""
    ctx = bar.get_style_context()
    for name in ['high', 'full'] + [f'c{i}' for i in range(8)]:
        (ctx.add_class if name in (level, f'c{color}') else ctx.remove_class)(name)


def label(text='', *names, **props):
    props.setdefault('xalign', 0)
    return classes(Gtk.Label(label=text, **props), *names)


def column(spacing=0, **props):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing, **props)


class Meters(Gtk.Grid):
    """A list of meters: a name, a bar, a figure and a few words per row, with a small heading before
    some rows. Rebuilt only when the rows' names change."""

    def __init__(self):
        super().__init__(column_spacing=10, row_spacing=7)
        self.names, self.rows = None, []

    def fill(self, rows, headings=None):
        headings = headings or {}
        names = ([m['name'] for m in rows], headings)
        if names != self.names:
            self.names, self.rows = names, []
            for child in self.get_children():
                child.destroy()
            for m in rows:
                line = len(self.rows) + sum(1 for at in headings if at <= len(self.rows))
                if len(self.rows) in headings:  # the heading takes the line above
                    self.attach(label(headings[len(self.rows)], 'group'), 0, line - 1, 4, 1)
                row = (label(m['name'], 'figure-name', ellipsize=Pango.EllipsizeMode.END, max_width_chars=24),
                       classes(Gtk.ProgressBar(hexpand=True, valign=Gtk.Align.CENTER), 'meter'),
                       label('', 'figure', xalign=1), label('', 'about'))
                for at, widget in enumerate(row):
                    self.attach(widget, at, line, 1, 1)
                self.rows.append(row)
            self.show_all()
        for m, row in zip(rows, self.rows):
            _name, bar, figure, detail = row
            bar.set_fraction(m['percent'] / 100)
            paint(bar, m['level'], m.get('color', ''))
            figure.set_text(m['figure'])
            detail.set_text(m['detail'])
            for widget in row:
                widget.set_tooltip_text(m['more'])


class Home:
    def __init__(self, app):
        self.app = app
        self.loading = False  # switches are being set from the facts, not by the person
        self.snapshot = None

        home = classes(Gtk.Box(spacing=7), 'pill', 'home')
        home.pack_start(Gtk.Image.new_from_icon_name('go-home-symbolic', Gtk.IconSize.MENU), False, False, 0)
        home.pack_start(Gtk.Label(label='Home'), False, False, 0)
        self.pill = home
        self.handle = Gtk.EventBox(visible_window=False)
        self.handle.add(home)
        self.handle.set_tooltip_text('Home (Ctrl+Shift+H)')
        self.handle.show_all()

        self.page = classes(Gtk.ScrolledWindow(), 'home')
        body = column(14)
        for side, space in (('top', 20), ('bottom', 28), ('start', 20), ('end', 20)):
            getattr(body, f'set_margin_{side}')(space)
        body.pack_start(self.heading(), False, False, 0)

        # Three columns; a tile dropped on one lands there. Fewer are shown in a narrow window.
        grid = Gtk.Box(spacing=12, homogeneous=True)
        self.columns = [column(12) for _ in TILES]
        for box in self.columns:
            box.drag_dest_set(Gtk.DestDefaults.ALL, MOVE, Gdk.DragAction.MOVE)
            box.connect('drag-data-received', self.dropped)
            grid.pack_start(box, True, True, 0)
        body.pack_start(grid, False, False, 0)
        self.tiles = {'computer': self.computer(), 'activity': self.activity(), 'sessions': self.overview(),
                      'history': self.history(), 'containers': self.containers(), 'starter': self.starter(),
                      'options': self.options(), 'shortcuts': self.shortcuts()}
        self.layout = config.tiles(config.load().get('tiles'), TILES)
        self.shown = 0  # columns on screen; set when the window's width is known
        self.page.connect('size-allocate', self.fit)
        self.page.add(body)
        self.page.show_all()

    # The grid

    def tile(self, name, title, note=None, side=None):
        """A card with a header to move it by. Returns the card and the header's second line."""
        card = classes(column(12), 'card', 'tile')
        words = column(2)
        words.pack_start(label(title, 'option-title', ellipsize=Pango.EllipsizeMode.END), False, False, 0)
        about = label(note or '', 'about', ellipsize=Pango.EllipsizeMode.END)
        if note is not None:
            words.pack_start(about, False, False, 0)
        head = Gtk.Box(spacing=12)
        head.pack_start(words, True, True, 0)
        if side:
            head.pack_start(side, False, False, 0)
        grip = classes(Gtk.Image.new_from_icon_name('list-drag-handle-symbolic', Gtk.IconSize.MENU), 'grip')
        grip.set_valign(Gtk.Align.START)
        head.pack_start(grip, False, False, 0)
        handle = Gtk.EventBox(visible_window=False)
        handle.add(head)
        handle.set_tooltip_text('Drag to move this tile')
        handle.drag_source_set(Gdk.ModifierType.BUTTON1_MASK, MOVE, Gdk.DragAction.MOVE)
        handle.connect('drag-data-get', lambda _w, _context, data, _info, _time:
                       data.set(data.get_target(), 8, name.encode()))
        card.pack_start(handle, False, False, 0)
        return card, about

    def fit(self, _page, allocation):
        count = next(n for width, n in WIDTHS if allocation.width >= width)
        if count != self.shown:
            self.shown = count
            GLib.idle_add(self.place)  # not while the window is being laid out

    def place(self):
        """Put every tile in its column, as the arrangement and the number of columns on screen say."""
        shared = SHARED[self.shown]
        for card in self.tiles.values():
            if card.get_parent():
                card.get_parent().remove(card)
        for at, box in enumerate(self.columns):
            box.set_visible(at < len(shared))
            for name in (name for c in shared[at] for name in self.layout[c]) if at < len(shared) else ():
                box.pack_start(self.tiles[name], False, False, 0)
                self.tiles[name].show_all()  # all but what keeps itself hidden
        return False

    def dropped(self, box, _context, _x, y, data, _info, _time):
        """A tile was dropped on a column: it lands above the first tile whose middle is below the pointer."""
        name = (data.get_data() or b'').decode()
        if name not in self.tiles:
            return
        before = None
        for other, card in self.tiles.items():
            if other != name and card.get_parent() is box and card.get_visible():
                top = card.translate_coordinates(box, 0, 0)[1]
                if y < top + card.get_allocated_height() / 2 and (before is None or top < before[0]):
                    before = (top, other)
        self.layout = config.move_tile(self.layout, SHARED[self.shown], name, self.columns.index(box),
                                       before and before[1])
        settings = config.load()
        settings['tiles'] = self.layout
        config.save(settings)
        self.place()

    # Tiles

    def heading(self):
        box = Gtk.Box(spacing=12)
        box.pack_start(label('Terminate', 'home-title'), False, False, 0)
        self.summary = label('', 'about', ellipsize=Pango.EllipsizeMode.END)
        self.summary.set_valign(Gtk.Align.BASELINE)
        new = classes(Gtk.Button(label='New session'), 'primary')
        new.set_valign(Gtk.Align.CENTER)
        new.connect('clicked', lambda *_: self.app.new_tab())
        box.pack_start(self.summary, True, True, 0)
        box.pack_start(new, False, False, 0)
        return box

    def computer(self):
        """A line of words, the CPU's last two minutes, and one meter per row."""
        # The two minutes are one thin column per reading: drawn with plain widgets, so they need no
        # drawing library and stay sharp at any screen scale.
        self.spark = classes(Gtk.Box(), 'spark')
        self.spark.set_size_request(-1, SPARK_HEIGHT)
        for _ in range(stats.HISTORY):
            self.spark.pack_start(classes(Gtk.Box(valign=Gtk.Align.END), 'spark-bar'), False, False, 0)
        classes(self.spark.get_children()[-1], 'now')
        spark = column(1)
        spark.pack_start(self.spark, False, False, 0)
        spark.pack_start(label('CPU · last 2 min', 'caption', xalign=1), False, False, 0)
        card, self.read = self.tile('computer', socket.gethostname(), '', spark)
        self.meters = Meters()
        card.pack_start(self.meters, False, False, 0)
        return card

    def activity(self):
        """The session counter, and what the sessions used today."""
        card, _about = self.tile('activity', 'Activity')
        counter = Gtk.Box(homogeneous=True)
        self.numbers = {}
        for name in ('Sessions', 'Waiting', 'Working', 'Idle', 'Shells'):
            stat = column(0)
            self.numbers[name] = label('0', 'stat-number')
            words = Gtk.Box(spacing=5)
            if name == 'Waiting':  # an amber dot beside the word while a session waits for you
                self.waiting = classes(Gtk.Box(valign=Gtk.Align.CENTER), 'dot', 'alert')
                self.waiting.set_no_show_all(True)
                words.pack_start(self.waiting, False, False, 0)
            words.pack_start(label(name, 'about'), False, False, 0)
            stat.pack_start(self.numbers[name], False, False, 0)
            stat.pack_start(words, False, False, 0)
            counter.pack_start(stat, True, True, 0)
        card.pack_start(counter, False, False, 0)
        used = classes(Gtk.Box(spacing=8), 'group')
        used.pack_start(label('Tokens today', 'about'), False, False, 0)
        self.token_total = label('', 'option-title')
        used.pack_start(self.token_total, False, False, 0)
        card.pack_start(used, False, False, 0)
        self.tokens = Meters()
        card.pack_start(self.tokens, False, False, 0)
        return card

    def overview(self):
        card, _about = self.tile('sessions', 'Sessions', 'The ones waiting for you first, then the ones at work')
        self.rows = column(2)
        self.open_hidden = classes(Gtk.Button(), 'quiet')
        self.open_hidden.set_halign(Gtk.Align.START)
        self.open_hidden.set_no_show_all(True)
        self.open_hidden.connect('clicked', lambda *_: self.app.open_all())
        for part in (self.rows, self.open_hidden):
            card.pack_start(part, False, False, 0)
        return card

    def history(self):
        """Claude sessions that have closed, to reopen as they were."""
        card, _about = self.tile('history', 'History', 'Closed Claude sessions. Reopen one to pick it up where it left off.')
        self.version = label('', 'about', wrap=True, max_width_chars=40)
        self.version.set_no_show_all(True)
        self.closed, self.closed_shown = column(8), None
        for part in (self.version, self.closed):
            card.pack_start(part, False, False, 0)
        return card

    def containers(self):
        """Docker's containers, where there are any: the ones in trouble by name, then the busiest."""
        card, self.containers_read = self.tile('containers', 'Containers', '')
        card.set_no_show_all(True)
        self.trouble = column(4)
        self.busiest = Meters()
        for part in (self.trouble, self.busiest):
            card.pack_start(part, False, False, 0)
        for child in card.get_children():
            child.show_all()
        return card

    def starter(self):
        """What a new session starts with: a command typed at its prompt, and whether it is run."""
        card, _about = self.tile('starter', 'New sessions', 'What a session you open with + starts with')
        card.set_spacing(14)
        field = column(6)
        field.pack_start(label('Starter command', 'option-title'), False, False, 0)
        self.command = classes(Gtk.Entry(placeholder_text='Nothing: a plain shell', max_length=500), 'command')
        self.command.connect('activate', self.on_starter)
        self.command.connect('focus-out-event', self.on_starter)
        field.pack_start(self.command, False, False, 0)
        field.pack_start(label('Typed into every session you open with +, here or in the browser.', 'about',
                               wrap=True, max_width_chars=40), False, False, 0)
        card.pack_start(field, False, False, 0)
        self.run_starter = Gtk.Switch()
        self.run_starter.connect('notify::active', self.on_starter)
        card.pack_start(self.option('Run it straight away', 'Off: it waits at the prompt for you to press Enter.',
                                    self.run_starter)[0], False, False, 0)
        plain = classes(Gtk.Button(label='Open'), 'quiet')
        plain.connect('clicked', lambda *_: self.app.new_tab(plain=True))
        card.pack_start(self.option('A plain shell', 'Open one session without the starter command.', plain)[0],
                        False, False, 0)
        return card

    def option(self, title, about, control):
        """One row of the options card: words on the left, its control on the right."""
        row = Gtk.Box(spacing=16)
        words = column(2)
        words.pack_start(label(title, 'option-title'), False, False, 0)
        text = label(about, 'about', wrap=True, max_width_chars=40)
        words.pack_start(text, False, False, 0)
        control.set_valign(Gtk.Align.CENTER)
        row.pack_start(words, True, True, 0)
        row.pack_start(control, False, False, 0)
        return row, text, words

    def options(self):
        card, _about = self.tile('options', 'Options')
        card.set_spacing(16)

        self.remote = Gtk.Switch()
        self.remote.connect('notify::active', self.on_remote)
        row, self.remote_about, words = self.option('Remote view', '', self.remote)
        self.link = Gtk.Box(spacing=8)
        self.link.set_no_show_all(True)
        self.link_text = label('', 'link', selectable=True, ellipsize=Pango.EllipsizeMode.END)
        copy = classes(Gtk.Button(label='Copy link'), 'quiet')
        copy.connect('clicked', lambda *_: Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(
            self.link_text.get_text(), -1))
        self.link.pack_start(self.link_text, True, True, 0)
        self.link.pack_start(copy, False, False, 0)
        self.link_text.show()
        copy.show()
        words.pack_start(self.link, False, False, 4)
        card.pack_start(row, False, False, 0)

        # Which devices: shown while remote view is on.
        self.devices = column(0)
        self.devices.set_no_show_all(True)
        card.pack_start(self.devices, False, False, 0)

        self.typing = Gtk.Switch()
        self.typing.connect('notify::active', self.on_typing)
        self.typing_row, _text, _words = self.option(
            'Control from the browser',
            'Off: browsers can only watch. On: the devices you allowed can type, open terminals and end sessions.',
            self.typing)
        card.pack_start(self.typing_row, False, False, 0)

        self.autostart = Gtk.Switch()
        self.autostart.connect('notify::active', self.on_autostart)
        card.pack_start(self.option('Open at login', 'Start Terminate when you sign in to this computer.',
                                    self.autostart)[0], False, False, 0)

        sizer = Gtk.Box(spacing=6)
        self.size = label('100%', 'about', xalign=0.5, width_chars=5)
        for text, factor in (('−', 1 / 1.1), (None, None), ('+', 1.1)):
            if text is None:
                sizer.pack_start(self.size, False, False, 0)
                continue
            button = classes(Gtk.Button(label=text), 'quiet', 'round')
            button.connect('clicked', lambda _b, f=factor: self.app.zoom(f))
            sizer.pack_start(button, False, False, 0)
        reset = classes(Gtk.Button(label='Reset'), 'quiet')
        reset.connect('clicked', lambda *_: self.app.zoom(None))
        sizer.pack_start(reset, False, False, 0)
        card.pack_start(self.option('Text size', 'In every tab. Kept for next time.', sizer)[0], False, False, 0)
        return card

    def shortcuts(self):
        card, _about = self.tile('shortcuts', 'Shortcuts')
        grid = Gtk.Grid(column_spacing=14, row_spacing=10)
        for i, (what, keys) in enumerate(SHORTCUTS):
            grid.attach(label(what, 'figure-name', hexpand=True), 0, i, 1, 1)
            grid.attach(label(keys, 'about'), 1, i, 1, 1)
        card.pack_start(grid, False, False, 0)
        return card

    # Facts into widgets

    def show(self):
        """Home came to the front: read the switches' real state."""
        self.loading = True
        settings = config.load()
        net = config.tailnet()
        running = config.remote_running()
        self.remote.set_active(running)
        if not running:
            about = 'Watch these terminals from a browser on your other devices. Only inside your tailnet.'
        elif not net:
            about = 'On, but Tailscale is not running on this computer, so nothing can connect.'
        else:
            about = 'On. Open this on a device you allowed below:'
            # The owner's own name for this machine, when there is one, else Tailscale's. Behind a
            # proxy that vouches for its callers, the name alone is the address.
            remote = settings['remote']
            if remote['names'] and remote['proxy_key']:
                link = f"https://{remote['names'][0]}"
            else:
                link = f"http://{(remote['names'] or [net['name']])[0]}:{remote['port']}"
            self.link_text.set_text(link)
        self.remote_about.set_text(about)
        self.link.set_visible(bool(running and net))
        self.typing.set_active(bool(settings['remote']['typing']))
        self.typing_row.set_sensitive(running)
        (self.typing_row.get_style_context().remove_class if running
         else self.typing_row.get_style_context().add_class)('off')
        self.autostart.set_active(config.autostart_enabled())
        starter = config.starter()
        if not self.command.is_focus():  # not while it is being typed in
            self.command.set_text(starter['command'])
        self.run_starter.set_active(starter['run'])
        self.size.set_text(f'{round(self.app.scale * 100)}%')

        for child in self.devices.get_children():
            child.destroy()
        if running and net:
            allowed = settings['remote']['devices']
            self.devices.pack_start(label('Devices that may connect', 'option-title'), False, False, 6)
            for device in net['devices']:
                row = Gtk.Box(spacing=10)
                row.set_border_width(5)
                dot = classes(Gtk.Box(valign=Gtk.Align.CENTER), 'dot', *(['online'] if device['online'] else []))
                switch = Gtk.Switch(active=device['id'] in allowed, valign=Gtk.Align.CENTER)
                switch.connect('notify::active', self.on_device, device)
                row.pack_start(dot, False, False, 0)
                row.pack_start(label(device['name']), False, False, 0)
                row.pack_start(label(f"{device['os']} · {'online' if device['online'] else 'offline'}", 'about'),
                               True, True, 0)
                row.pack_start(switch, False, False, 0)
                self.devices.pack_start(row, False, False, 0)
            note = (f"Only devices signed in to Tailscale as {net['login']} are listed. "
                    'Servers and other people’s accounts can never connect.')
            if not net['devices']:
                note = f"No other device is signed in to Tailscale as {net['login']}."
            self.devices.pack_start(label(note, 'about', wrap=True, max_width_chars=40), False, False, 6)
            for child in self.devices.get_children():
                child.show_all()  # show_all() on the box itself is a no-op: it is marked no-show-all
        self.devices.set_visible(bool(running and net))
        self.loading = False
        self.snapshot = None
        self.update(self.app.tmux.sessions(), claude.sessions())

    def update(self, sessions, info):
        """Once a second while Home is in front. The readings are set in place; the list of sessions
        is rebuilt only when something in it changed."""
        self.measure(self.app.monitor.snapshot(), self.app.tokens.rows(sessions, info))
        shown = {t.sid for t in self.app.tabs}
        sessions = claude.order(sessions, info)
        facts = [(s['id'], s['name'], s['color'], int(s['clients'] or 0), s['id'] in shown,
                  claude.describe(s, info)[0], *claude.state(s, info)) for s in sessions]
        if facts == self.snapshot:
            return
        self.snapshot = facts
        kinds = [f[6] for f in facts]
        hidden = [s for s in sessions if s['id'] not in shown]
        for name, n in (('Sessions', len(facts)), ('Waiting', kinds.count('waiting')),
                        ('Working', kinds.count('working')), ('Idle', kinds.count('idle')),
                        ('Shells', kinds.count('shell'))):
            self.numbers[name].set_text(str(n))
        self.waiting.set_visible('waiting' in kinds)
        where = 'your tmux server' if self.app.socket == 'default' else f'tmux server “{self.app.socket}”'
        count = f"{len(facts)} session{'' if len(facts) == 1 else 's'}"
        self.summary.set_text(f'{count} on {where}' + (f' · {len(hidden)} not open in a tab' if hidden else ''))
        self.open_hidden.set_label(f'Open the {len(hidden)} hidden' if len(hidden) > 1 else 'Open the hidden one')
        self.open_hidden.set_visible(bool(hidden))

        for child in self.rows.get_children():
            child.destroy()
        for s, (_id, _name, color, clients, is_open, text, kind, about) in zip(sessions, facts):
            row = Gtk.Box(spacing=12)
            dot = classes(Gtk.Box(valign=Gtk.Align.CENTER), 'dot', kind,
                          *([f'c{color}'] if color.isdigit() else []))
            words = column(1)
            words.pack_start(label(text, 'option-title', ellipsize=Pango.EllipsizeMode.END), False, False, 0)
            words.pack_start(label(about, 'about', ellipsize=Pango.EllipsizeMode.END), False, False, 0)
            elsewhere = clients - (1 if is_open else 0)
            side = f"also open in {elsewhere} other window{'' if elsewhere == 1 else 's'}" if elsewhere > 0 else ''
            row.pack_start(dot, False, False, 0)
            row.pack_start(words, True, True, 0)
            row.pack_start(label(side, 'about'), False, False, 0)
            for tag, wanted in (('needs you', kind == 'waiting'), ('hidden', not is_open)):
                if wanted:
                    row.pack_start(classes(Gtk.Label(label=tag, valign=Gtk.Align.CENTER), 'tag',
                                           *(['alert'] if tag == 'needs you' else [])), False, False, 0)
            button = classes(Gtk.Button(relief=Gtk.ReliefStyle.NONE), 'session-row')
            button.add(row)
            button.set_tooltip_text(f"{s['title']} · tmux session {s['name']}")
            button.connect('clicked', lambda _b, s=s: self.app.open(s))
            end = classes(Gtk.Button(label='End', valign=Gtk.Align.CENTER), 'end')
            end.set_tooltip_text('End this session')
            end.connect('clicked', lambda _b, s=s, text=text: self.app.end(s, text))
            line = Gtk.Box(spacing=4)
            line.pack_start(button, True, True, 0)
            line.pack_start(end, False, False, 0)
            self.rows.pack_start(line, False, False, 0)
        if not facts:
            self.rows.pack_start(label('No sessions are running. Start one with New session.', 'about'),
                                 False, False, 0)
        self.rows.show_all()

    def measure(self, facts, usage):
        """The readings: the computer and its virtual machines, today's tokens, the containers."""
        self.read.set_text(facts['summary'])
        history = facts['history'] or [0]
        bars = self.spark.get_children()
        for bar, busy in zip(bars, [0] * (len(bars) - len(history)) + history):  # the newest on the right
            bar.set_size_request(2, round(busy * SPARK_HEIGHT / 100))
        paint(bars[-1], facts['meters'][0]['level'])
        self.spark.set_tooltip_text(f'CPU over the last 2 minutes: between {min(history)}% and {max(history)}%')
        self.meters.fill(facts['meters'] + facts['machines'],
                         {len(facts['meters']): 'Virtual machines'} if facts['machines'] else None)

        self.token_total.set_text(usage['total'] if usage['rows'] else 'none yet')
        self.tokens.fill(usage['rows'])

        past = self.app.history.rows()
        self.version.set_text(past['note'])
        self.version.set_visible(bool(past['note']))
        if past['rows'] != self.closed_shown:
            self.closed_shown = past['rows']
            for child in self.closed.get_children():
                child.destroy()
            for entry in past['rows']:
                words = column(1)
                words.pack_start(label(entry['name'], 'option-title', ellipsize=Pango.EllipsizeMode.END), False, False, 0)
                words.pack_start(label(entry['about'], 'about', ellipsize=Pango.EllipsizeMode.END), False, False, 0)
                again = classes(Gtk.Button(label='Reopen', valign=Gtk.Align.CENTER), 'quiet')
                again.set_tooltip_text(entry['command'])
                again.connect('clicked', lambda _b, sid=entry['id']: self.app.new_tab(reopen=sid))
                row = Gtk.Box(spacing=12)
                row.pack_start(words, True, True, 0)
                row.pack_start(again, False, False, 0)
                self.closed.pack_start(row, False, False, 0)
            if not past['rows']:
                self.closed.pack_start(label('None yet. A Claude session is listed here once it has closed.',
                                             'about', wrap=True, max_width_chars=40), False, False, 0)
            self.closed.show_all()

        found = facts['containers']
        self.tiles['containers'].set_visible(bool(found))
        if found:
            self.containers_read.set_text(found['summary'])
            trouble = [(c['name'], c['status']) for c in found['trouble']]
            if trouble != getattr(self, 'troubled', None):
                self.troubled = trouble
                for child in self.trouble.get_children():
                    child.destroy()
                for name, status in trouble:
                    row = Gtk.Box(spacing=8)
                    row.pack_start(classes(Gtk.Box(valign=Gtk.Align.CENTER), 'dot', 'alert'), False, False, 0)
                    row.pack_start(label(name, 'figure-name'), False, False, 0)
                    row.pack_start(label(status, 'about'), False, False, 0)
                    self.trouble.pack_start(row, False, False, 0)
                self.trouble.show_all()
            self.busiest.fill(found['busiest'])

    # Switches

    def on_remote(self, switch, _param):
        if self.loading:
            return
        error = config.remote_set(switch.get_active(), self.app.socket)

        def settled():  # systemd needs a moment to report the new state
            self.show()
            if error:
                self.remote_about.set_text(f'That did not work: {error}')
            return False

        GLib.timeout_add(400, settled)

    def on_starter(self, *_):
        if not self.loading:
            config.set_starter(self.command.get_text(), self.run_starter.get_active())
        return False  # let the entry lose focus as usual

    def on_typing(self, switch, _param):
        if not self.loading:
            self.save(lambda remote: remote.update(typing=switch.get_active()))

    def on_device(self, switch, _param, device):
        def change(remote):
            if switch.get_active():
                remote['devices'][device['id']] = device['name']
            else:
                remote['devices'].pop(device['id'], None)
        if not self.loading:
            self.save(change)

    def on_autostart(self, switch, _param):
        if not self.loading:
            config.autostart_set(switch.get_active(), self.app.socket)

    def save(self, change):
        settings = config.load()
        change(settings['remote'])
        config.save(settings)
