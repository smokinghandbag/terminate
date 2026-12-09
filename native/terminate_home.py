"""The Home screen: how hard the computer is working, what is running, and the app's few switches."""
import socket

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

import terminate_claude as claude  # noqa: E402
import terminate_config as config  # noqa: E402
import terminate_stats as stats  # noqa: E402

SPARK_HEIGHT = 30  # pixels for 100% of the CPU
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


def set_level(widget, level):
    """Colour a meter by how full it is: '' (calm), 'high' or 'full'."""
    for name in ('high', 'full'):
        ctx = widget.get_style_context()
        (ctx.add_class if name == level else ctx.remove_class)(name)


def label(text='', *names, **props):
    props.setdefault('xalign', 0)
    return classes(Gtk.Label(label=text, **props), *names)


def column(spacing=0, **props):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing, **props)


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
        body = column(18, halign=Gtk.Align.CENTER)
        body.set_size_request(700, -1)
        for side in ('top', 'bottom'):
            getattr(body, f'set_margin_{side}')(30)
        for side in ('start', 'end'):
            getattr(body, f'set_margin_{side}')(24)
        tiles = Gtk.Box(spacing=12)
        tiles.pack_start(self.computer(), True, True, 0)
        tiles.pack_start(self.counter(), False, False, 0)
        for part in (self.heading(), tiles, self.overview(), self.options(), self.shortcuts()):
            body.pack_start(part, False, False, 0)
        self.page.add(body)
        self.page.show_all()

    # Parts

    def heading(self):
        box = Gtk.Box(spacing=12)
        words = column(2)
        words.pack_start(label('Terminate', 'home-title'), False, False, 0)
        self.summary = label('', 'about')
        words.pack_start(self.summary, False, False, 0)
        new = classes(Gtk.Button(label='New session'), 'primary')
        new.set_valign(Gtk.Align.CENTER)
        new.connect('clicked', lambda *_: self.app.new_tab())
        box.pack_start(words, True, True, 0)
        box.pack_start(new, False, False, 0)
        return box

    def computer(self):
        """The computer tile: a line of words, the CPU's last two minutes, and one meter per row."""
        card = classes(column(12), 'card', 'tile')
        head = Gtk.Box(spacing=12)
        words = column(2)
        words.pack_start(label(socket.gethostname(), 'option-title'), False, False, 0)
        self.read = label('', 'about')
        words.pack_start(self.read, False, False, 0)
        # The CPU's last two minutes, as one thin column per reading: drawn with plain widgets, so it
        # needs no drawing library and stays sharp at any screen scale.
        self.spark = classes(Gtk.Box(), 'spark')
        self.spark.set_size_request(-1, SPARK_HEIGHT)
        for _ in range(stats.HISTORY):
            self.spark.pack_start(classes(Gtk.Box(valign=Gtk.Align.END), 'spark-bar'), False, False, 0)
        classes(self.spark.get_children()[-1], 'now')
        spark = column(1)
        spark.pack_start(self.spark, False, False, 0)
        spark.pack_start(label('CPU · last 2 min', 'caption', xalign=1), False, False, 0)
        head.pack_start(words, True, True, 0)
        head.pack_start(spark, False, False, 0)
        self.meters = Gtk.Grid(column_spacing=10, row_spacing=7)
        self.meter_rows = {}
        card.pack_start(head, False, False, 0)
        card.pack_start(self.meters, False, False, 0)
        return card

    def measure(self, facts):
        """The computer tile, from terminate_stats. Its rows are rebuilt only when their names change."""
        self.read.set_text(facts['summary'])
        history = facts['history'] or [0]
        bars = self.spark.get_children()
        for bar, busy in zip(bars, [0] * (len(bars) - len(history)) + history):  # the newest on the right
            bar.set_size_request(2, round(busy * SPARK_HEIGHT / 100))
        set_level(bars[-1], facts['meters'][0]['level'])
        self.spark.set_tooltip_text(f'CPU over the last 2 minutes: between {min(history)}% and {max(history)}%')
        # The computer's own meters, then one row per virtual machine under a small heading.
        rows = facts['meters'] + facts['machines']
        if [m['name'] for m in rows] != list(self.meter_rows):
            for child in self.meters.get_children():
                child.destroy()
            self.meter_rows = {}
            for i, m in enumerate(rows):
                bar = classes(Gtk.ProgressBar(hexpand=True, valign=Gtk.Align.CENTER), 'meter')
                row = (label(m['name'], 'figure-name', ellipsize=Pango.EllipsizeMode.END, max_width_chars=16),
                       bar, label('', 'figure', xalign=1, width_chars=4), label('', 'about'))
                at = i + (i >= len(facts['meters']))  # the heading takes a line of its own
                for column_at, widget in enumerate(row):
                    self.meters.attach(widget, column_at, at, 1, 1)
                self.meter_rows[m['name']] = row
            if facts['machines']:
                self.meters.attach(label('Virtual machines', 'group'), 0, len(facts['meters']), 4, 1)
            self.meters.show_all()
        for m in rows:
            row = _name, bar, figure, detail = self.meter_rows[m['name']]
            bar.set_fraction(m['percent'] / 100)
            set_level(bar, m['level'])
            figure.set_text(f"{m['percent']}%")
            detail.set_text(m['detail'])
            for widget in row:
                widget.set_tooltip_text(m['more'])

    def counter(self):
        """The session counter, to the right of the computer."""
        card = classes(column(), 'card', 'tile')
        card.set_size_request(230, -1)
        grid = Gtk.Grid(column_homogeneous=True, row_spacing=14, valign=Gtk.Align.CENTER)
        self.numbers = {}
        for i, name in enumerate(('Sessions', 'Working', 'Idle', 'Shells')):
            stat = column(0)
            self.numbers[name] = label('0', 'stat-number')
            stat.pack_start(self.numbers[name], False, False, 0)
            stat.pack_start(label(name, 'about'), False, False, 0)
            grid.attach(stat, i % 2, i // 2, 1, 1)
        card.pack_start(grid, True, True, 0)
        return card

    def overview(self):
        card = classes(column(), 'card')
        self.rows = column(2)
        self.open_hidden = classes(Gtk.Button(), 'quiet')
        self.open_hidden.set_halign(Gtk.Align.START)
        self.open_hidden.set_margin_start(8)
        self.open_hidden.set_margin_top(6)
        self.open_hidden.set_margin_bottom(6)
        self.open_hidden.set_no_show_all(True)
        self.open_hidden.connect('clicked', lambda *_: self.app.open_all())
        for part in (self.rows, self.open_hidden):
            card.pack_start(part, False, False, 0)
        return card

    def option(self, title, about, control):
        """One row of the options card: words on the left, its control on the right."""
        row = Gtk.Box(spacing=16)
        row.set_border_width(12)
        words = column(2)
        words.pack_start(label(title, 'option-title'), False, False, 0)
        text = label(about, 'about', wrap=True, max_width_chars=58)
        words.pack_start(text, False, False, 0)
        control.set_valign(Gtk.Align.CENTER)
        row.pack_start(words, True, True, 0)
        row.pack_start(control, False, False, 0)
        return row, text, words

    def options(self):
        card = classes(column(), 'card')

        self.remote = Gtk.Switch()
        self.remote.connect('notify::active', self.on_remote)
        row, self.remote_about, words = self.option('Remote view', '', self.remote)
        self.link = Gtk.Box(spacing=8)
        self.link.set_no_show_all(True)
        self.link_text = label('', 'link', selectable=True)
        copy = classes(Gtk.Button(label='Copy link'), 'quiet')
        copy.connect('clicked', lambda *_: Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(
            self.link_text.get_text(), -1))
        self.link.pack_start(self.link_text, False, False, 0)
        self.link.pack_start(copy, False, False, 0)
        self.link_text.show()
        copy.show()
        words.pack_start(self.link, False, False, 4)
        card.pack_start(row, False, False, 0)

        # Which devices: shown while remote view is on.
        self.devices = column(0)
        self.devices.set_margin_start(12)
        self.devices.set_margin_end(12)
        self.devices.set_margin_bottom(8)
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
        card = classes(column(), 'card')
        grid = Gtk.Grid(column_spacing=14, row_spacing=10)
        grid.set_border_width(14)
        for i, (what, keys) in enumerate(SHORTCUTS):
            col = (i % 2) * 2
            grid.attach(label(what, hexpand=True), col, i // 2, 1, 1)
            grid.attach(label(keys, 'about'), col + 1, i // 2, 1, 1)
        heading = label('Shortcuts', 'option-title')
        heading.set_margin_start(14)
        heading.set_margin_top(12)
        card.pack_start(heading, False, False, 0)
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
            self.devices.pack_start(label(note, 'about', wrap=True, max_width_chars=70), False, False, 6)
            for child in self.devices.get_children():
                child.show_all()  # show_all() on the box itself is a no-op: it is marked no-show-all
        self.devices.set_visible(bool(running and net))
        self.loading = False
        self.snapshot = None
        self.update(self.app.tmux.sessions(), claude.sessions())

    def update(self, sessions, info):
        """The computer, then the overview. The overview is rebuilt only when something in it changed."""
        self.measure(self.app.monitor.snapshot())
        shown = {t.sid for t in self.app.tabs}
        facts = [(s['id'], s['name'], s['color'], int(s['clients'] or 0), s['id'] in shown,
                  claude.describe(s, info)[0], *claude.state(s, info)) for s in sessions]
        if facts == self.snapshot:
            return
        self.snapshot = facts
        kinds = [f[6] for f in facts]
        hidden = [s for s in sessions if s['id'] not in shown]
        for name, n in (('Sessions', len(facts)), ('Working', kinds.count('working')),
                        ('Idle', kinds.count('idle')), ('Shells', kinds.count('shell'))):
            self.numbers[name].set_text(str(n))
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
            if not is_open:
                row.pack_start(classes(Gtk.Label(label='hidden', valign=Gtk.Align.CENTER), 'tag'), False, False, 0)
            button = classes(Gtk.Button(relief=Gtk.ReliefStyle.NONE), 'session-row')
            button.add(row)
            button.set_tooltip_text(f"{s['title']} · tmux session {s['name']}")
            button.connect('clicked', lambda _b, s=s: self.app.open(s))
            end = classes(Gtk.Button(label='End', valign=Gtk.Align.CENTER), 'end')
            end.set_tooltip_text('End this session')
            end.connect('clicked', lambda _b, s=s, text=text: self.app.end(s, text))
            line = Gtk.Box(spacing=4)
            line.set_margin_end(6)
            line.pack_start(button, True, True, 0)
            line.pack_start(end, False, False, 0)
            self.rows.pack_start(line, False, False, 0)
        if not facts:
            self.rows.pack_start(label('No sessions are running. Start one with New session.', 'about',
                                       margin=12), False, False, 0)
        self.rows.show_all()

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
