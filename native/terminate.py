#!/usr/bin/env python3
"""Terminate, native: a tabbed tmux terminal on GTK 3 and VTE (the widget gnome-terminal uses)."""
import os
import signal
import sys
import threading

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
gi.require_version('Vte', '2.91')
from gi.repository import Gdk, GLib, Gtk, Pango, Vte  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import terminate_claude as claude  # noqa: E402
import terminate_config as config  # noqa: E402
from terminate_home import Home, classes  # noqa: E402
from terminate_stats import Monitor  # noqa: E402
from terminate_tmux import Tmux  # noqa: E402

# TERMINATE_SOCKET=default shows the sessions of your everyday tmux server as tabs. Those sessions are
# shared, so closing a tab only detaches from them, and sessions started elsewhere join as new tabs.
SOCKET = os.environ.get('TERMINATE_SOCKET', 'terminate')
SHARED = SOCKET != 'terminate'

BG, FG, STRIP, MUTED, HOVER, INK, CARD = '#1b1b1f', '#d7d7de', '#0f0f12', '#8b8b96', '#26262c', '#121216', '#232329'
# One colour per tab, kept on its session. A new tab takes the colour fewest open tabs use.
# Keep in step with PALETTE in web/app.js.
PALETTE = [('Blue', '#7aa2f7'), ('Green', '#9ece6a'), ('Amber', '#e0af68'), ('Rose', '#f7768e'),
           ('Violet', '#bb9af7'), ('Sky', '#7dcfff'), ('Orange', '#ff9e64'), ('Teal', '#73daca')]
# A meter on Home is blue until it runs high, then nearly full. Keep in step with web/style.css.
LEVELS = {'': '#7aa2f7', 'high': '#e0af68', 'full': '#f7768e'}

CSS = f"""
notebook header, notebook header.top {{
  background: {STRIP}; border: none; box-shadow: none; padding: 6px 6px; }}
notebook tabs {{ margin: 0; }}
notebook tab, notebook tab:checked, notebook tab:hover {{
  background: none; border: none; box-shadow: none; outline-width: 0; padding: 0 3px; min-height: 0; }}
notebook > stack {{ background: {BG}; }}

.pill {{ border-radius: 999px; padding: 4px 4px 4px 13px; font-weight: 500; }}
.pill button {{
  color: inherit; background: none; border: none; box-shadow: none; -gtk-icon-shadow: none;
  min-width: 18px; min-height: 18px; padding: 0; border-radius: 999px; opacity: 0.75; }}
.pill button:hover {{ background-color: alpha(currentColor, 0.2); opacity: 1; }}
.pill.home {{ padding: 5px 14px 5px 11px; background-color: alpha({FG}, 0.08); color: {MUTED}; }}
.pill.home.hover {{ background-color: alpha({FG}, 0.16); color: {FG}; }}
.pill.home.active {{ background-color: {FG}; color: {INK}; }}

.strip-button {{
  color: {MUTED}; background: none; border: none; box-shadow: none; -gtk-icon-shadow: none;
  border-radius: 999px; padding: 4px 9px; min-height: 0; }}
.strip-button:hover, .strip-button:checked {{ color: {FG}; background-color: {HOVER}; }}

.swatch {{
  min-width: 22px; min-height: 22px; padding: 0; border-radius: 999px; box-shadow: none;
  background-image: none; border: 2px solid transparent; }}
.swatch.chosen {{ border-color: {FG}; }}
.dot {{ min-width: 10px; min-height: 10px; border-radius: 999px; background-color: {MUTED}; }}
.dot.online {{ background-color: #9ece6a; }}
.session-row {{ border-radius: 10px; padding: 8px 10px; }}
.hint {{ font-size: smaller; }}

.home, .home viewport {{ background: {BG}; }}
.home-title {{ font-size: 24px; font-weight: 700; color: {FG}; }}
.grip {{ color: {MUTED}; opacity: 0.6; }}
.command {{
  font-family: monospace; color: {FG}; caret-color: {FG}; background: {BG}; background-image: none;
  border: 1px solid alpha({FG}, 0.14); border-radius: 10px; box-shadow: none; padding: 6px 10px; }}
.command:focus {{ border-color: {LEVELS['']}; }}
.about {{ color: {MUTED}; font-size: 13px; }}
.card {{ background: {CARD}; border-radius: 16px; padding: 6px; }}
.tile {{ padding: 14px 16px; }}
.stat-number {{ font-size: 26px; font-weight: 700; color: {FG}; }}
.caption {{ color: {MUTED}; font-size: 11px; }}
.figure {{ font-weight: 600; color: {FG}; font-size: 13px; }}
.figure-name {{ color: {FG}; font-size: 13px; }}
.group {{ color: {MUTED}; font-size: 12px; border-top: 1px solid alpha({FG}, 0.1); padding-top: 9px; margin-top: 4px; }}
.meter trough, .meter progress {{
  min-height: 6px; border: none; border-radius: 999px; box-shadow: none; background-image: none; }}
.spark {{ border-bottom: 1px solid alpha({MUTED}, 0.25); }}
.spark-bar {{ background-color: alpha({MUTED}, 0.5); }}
.option-title {{ font-weight: 600; color: {FG}; }}
.link {{ color: #7aa2f7; }}
.off {{ opacity: 0.45; }}
.tag {{ border-radius: 999px; padding: 1px 9px; font-size: 12px; background-color: alpha({FG}, 0.09); color: {MUTED}; }}
.tag.alert {{ background-color: transparent; border: 1px solid {LEVELS['high']}; color: {LEVELS['high']}; }}
.primary, .quiet {{
  border: none; box-shadow: none; background-image: none; -gtk-icon-shadow: none; text-shadow: none;
  border-radius: 999px; padding: 6px 16px; min-height: 0; }}
.primary {{ background-color: {FG}; color: {INK}; font-weight: 600; }}
.primary:hover {{ background-color: #ffffff; }}
.quiet {{ background-color: alpha({FG}, 0.08); color: {FG}; padding: 4px 13px; }}
.quiet:hover {{ background-color: alpha({FG}, 0.16); }}
.quiet.round {{ padding: 4px 11px; }}
.end {{
  border: none; box-shadow: none; background: none; background-image: none; text-shadow: none;
  border-radius: 999px; padding: 4px 12px; min-height: 0; color: {MUTED}; font-size: 13px; }}
.end:hover {{ background-color: alpha(#f7768e, 0.18); color: #f7768e; }}
""" + ''.join(
    f""".meter{'.' + name if name else ''} trough {{ background-color: alpha({c}, 0.18); }}
.meter{'.' + name if name else ''} progress, .spark-bar.now{'.' + name if name else ''} {{ background-color: {c}; }}
""" for name, c in LEVELS.items()) + ''.join(
    f""".pill.c{i} {{ background-color: alpha({c}, 0.16); color: {c}; }}
.pill.c{i}.hover {{ background-color: alpha({c}, 0.3); }}
.pill.c{i}.active {{ background-color: {c}; color: {INK}; }}
.swatch.c{i}, .swatch.c{i}:hover, .dot.c{i} {{ background-color: {c}; }}
.dot.c{i}.working {{ box-shadow: 0 0 0 4px alpha({c}, 0.28); }}
.meter.c{i} trough {{ background-color: alpha({c}, 0.18); }}
.meter.c{i} progress {{ background-color: {c}; }}
""" for i, (_name, c) in enumerate(PALETTE)) + f"""
.dot.alert {{ background-color: {LEVELS['high']}; }}
.dot.waiting {{ box-shadow: 0 0 0 2px {CARD}, 0 0 0 4px {LEVELS['high']}; }}
"""


def rgba(spec):
    c = Gdk.RGBA()
    c.parse(spec)
    return c


def toggle(widget, name, on):
    ctx = widget.get_style_context()
    (ctx.add_class if on else ctx.remove_class)(name)


def hoverable(handle, pill):
    """A pill lights up under the pointer."""
    handle.add_events(Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
    handle.connect('enter-notify-event', lambda *_: toggle(pill, 'hover', True))
    handle.connect('leave-notify-event',
                   lambda _w, e: e.detail != Gdk.NotifyType.INFERIOR and toggle(pill, 'hover', False))


class Tab:
    def __init__(self, app, s, info):
        self.app, self.sid, self.pid = app, s['id'], None
        self.color = None
        self.term = Vte.Terminal()
        self.term.set_colors(rgba(FG), rgba(BG), None)
        self.term.set_scrollback_lines(0)  # tmux keeps the history
        self.term.set_font(Pango.FontDescription('Monospace 11'))
        self.term.set_font_scale(app.scale)
        self.term.connect('child-exited', lambda *_: app.remove(self))

        self.label = Gtk.Label(xalign=0)
        close = Gtk.Button.new_from_icon_name('window-close-symbolic', Gtk.IconSize.MENU)
        close.set_relief(Gtk.ReliefStyle.NONE)
        close.set_tooltip_text('Close tab (the session keeps running)' if SHARED else 'Close tab')
        close.connect('clicked', lambda *_: app.close(self))
        self.pill = classes(Gtk.Box(spacing=4), 'pill')
        self.pill.pack_start(self.label, True, True, 0)
        self.pill.pack_start(close, False, False, 0)
        self.handle = Gtk.EventBox(visible_window=False)
        self.handle.add(self.pill)
        self.handle.connect('button-press-event', self.press)
        hoverable(self.handle, self.pill)
        self.handle.show_all()
        self.update(s, info)
        app.tmux.mouse_on(s)  # the wheel scrolls the session's history

        envv = [f'{k}={v}' for k, v in app.tmux.env.items()]
        self.term.spawn_async(Vte.PtyFlags.DEFAULT, os.path.expanduser('~'),
                              app.tmux.attach_argv(self.sid), envv, GLib.SpawnFlags.DEFAULT,
                              None, None, -1, None, self.spawned)

    def spawned(self, _term, pid, error, *_):
        if error:
            self.app.remove(self)
        else:
            self.pid = pid

    def press(self, _widget, event):
        double = event.type == getattr(Gdk.EventType, 'DOUBLE_BUTTON_PRESS', Gdk.EventType._2BUTTON_PRESS)
        if event.button == 2 and event.type == Gdk.EventType.BUTTON_PRESS:
            self.app.close(self)  # middle-click, as in a browser
            return True
        if event.button == 3 or (event.button == 1 and double):
            self.app.edit(self)
            return True
        return False  # a single click selects the tab, as usual

    def update(self, s, info):
        """Name, colour and tooltip from the session's current state."""
        self.text, self.auto = claude.describe(s, info)
        self.custom = s['label']
        self.label.set_text(self.text if len(self.text) <= 28 else self.text[:27].rstrip() + '…')
        under = f'{self.auto}\n' if self.custom else ''
        self.handle.set_tooltip_text(f'{under}tmux session {s["name"]} · double-click to rename')
        color = s['color']
        if not (color.isdigit() and int(color) < len(PALETTE)):
            color = str(self.app.free_color(self))
            self.app.tmux.set_color(self.sid, color)
        self.set_color(int(color))

    def set_color(self, index):
        if index == self.color:
            return
        if self.color is not None:
            toggle(self.pill, f'c{self.color}', False)
        toggle(self.pill, f'c{index}', True)
        self.color = index

    def detach(self):
        """End only this app's tmux client. The session keeps running."""
        if self.pid:
            try:
                os.kill(self.pid, signal.SIGHUP)
            except ProcessLookupError:
                pass


class App:
    def __init__(self):
        self.socket = SOCKET
        self.tmux = Tmux(SOCKET)
        self.tabs = []
        self.scale = float(config.load().get('scale') or 1.0)
        self.closed = set()  # shared sessions closed here; listed under Sessions, not re-added by refresh

        style = Gtk.CssProvider()
        style.load_from_data(CSS.encode())
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), style,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        Gtk.Settings.get_default().set_property('gtk-application-prefer-dark-theme', True)

        self.win = Gtk.Window(title='Terminate')
        self.win.set_default_size(1000, 640)
        try:
            self.win.set_icon_from_file(os.path.join(os.path.dirname(os.path.realpath(__file__)), 'web', 'icon.png'))
        except GLib.Error:
            self.win.set_icon_name('utilities-terminal')
        self.win.connect('delete-event', self.quit)
        self.win.connect('key-press-event', self.key)

        if not self.tmux.bin:
            self.book = None
            self.win.add(Gtk.Label(label='tmux was not found. Install it, then reopen Terminate.\n\n'
                                         'sudo apt install tmux', justify=Gtk.Justification.CENTER))
            self.win.show_all()
            return

        self.book = Gtk.Notebook(scrollable=True, show_border=False)
        self.book.set_action_widget(self.strip_buttons(), Gtk.PackType.END)
        self.win.add(self.book)

        # Home is always the first page. Session tabs follow it.
        # The readings keep themselves fresh on a thread of their own, also while Home is out of sight.
        self.monitor, self.tokens, self.history = Monitor(), claude.Tokens(), claude.History()
        threading.Thread(target=self.monitor.watch, args=(self.tokens.refresh, self.history.record),
                         daemon=True).start()
        self.home = Home(self)
        hoverable(self.home.handle, self.home.pill)
        self.book.append_page(self.home.page, self.home.handle)
        self.book.connect('switch-page', lambda _b, page, _n: self.activate(page))
        self.book.connect('page-reordered', lambda *_: self.book.reorder_child(self.home.page, 0))
        self.win.show_all()

        if not SHARED and not self.tmux.sessions():
            self.tmux.create()  # the private server starts with one session, ready to type in
        info = claude.sessions()
        for s in self.tmux.sessions():
            self.add(s, info)
        self.buffer = self.tmux.newest_buffer()
        self.book.set_current_page(0)
        self.activate(self.home.page)
        GLib.timeout_add_seconds(1, self.refresh)

    def strip_buttons(self):
        box = Gtk.Box(spacing=2)
        # Sessions: every session on the server, open in a tab or not.
        self.list_button = classes(Gtk.MenuButton(), 'strip-button')
        self.list_button.set_tooltip_text('All tmux sessions (Ctrl+Shift+S)')
        inner = Gtk.Box(spacing=6)
        inner.pack_start(Gtk.Image.new_from_icon_name('view-list-symbolic', Gtk.IconSize.MENU), False, False, 0)
        self.hidden_label = Gtk.Label()
        self.hidden_label.set_no_show_all(True)
        inner.pack_start(self.hidden_label, False, False, 0)
        self.list_button.add(inner)
        self.list_pop = Gtk.Popover()
        self.list_button.set_popover(self.list_pop)
        self.list_button.connect('toggled', lambda b: b.get_active() and self.fill_sessions())
        new = classes(Gtk.Button.new_from_icon_name('list-add-symbolic', Gtk.IconSize.MENU), 'strip-button')
        new.set_tooltip_text('New tab (Ctrl+Shift+T)')
        new.connect('clicked', lambda *_: self.new_tab())
        box.pack_start(self.list_button, False, False, 0)
        box.pack_start(new, False, False, 0)
        box.show_all()
        return box

    # Tabs

    def add(self, s, info=None):
        tab = Tab(self, s, info if info is not None else claude.sessions())
        self.tabs.append(tab)
        n = self.book.append_page(tab.term, tab.handle)
        self.book.set_tab_reorderable(tab.term, True)
        tab.term.show()
        return n

    def new_tab(self, plain=False, reopen=None):
        """A new session in a new tab: started with the starter command, or as a plain shell, or
        picking a closed Claude session from the history up again."""
        if reopen:
            found = self.history.reopen(reopen)
            if not found:
                return
            sid = self.tmux.create(found[0], True, found[1])
        else:
            starter = {} if plain else config.starter()
            sid = self.tmux.create(starter.get('command', ''), starter.get('run', False))
        s = next(s for s in self.tmux.sessions() if s['id'] == sid)
        self.book.set_current_page(self.add(s))

    def open(self, s):
        """Bring a session up: its tab if it has one, else a new tab for it."""
        self.closed.discard(s['id'])
        tab = next((t for t in self.tabs if t.sid == s['id']), None)
        self.book.set_current_page(self.book.page_num(tab.term) if tab else self.add(s))

    def open_all(self):
        """A tab for every session that has none. Home stays in front."""
        shown = {t.sid for t in self.tabs}
        info = claude.sessions()
        for s in self.tmux.sessions():
            if s['id'] not in shown:
                self.closed.discard(s['id'])
                self.add(s, info)
        self.refresh()

    def end(self, s, text):
        """End a session for good, after asking. Its tab, here and anywhere else, goes with it."""
        dialog = Gtk.MessageDialog(transient_for=self.win, modal=True, message_type=Gtk.MessageType.WARNING,
                                   text=f'End “{text}”?')
        dialog.format_secondary_text('This closes the tmux session and stops whatever is running in it. '
                                     'It cannot be undone.')
        dialog.add_button('Cancel', Gtk.ResponseType.CANCEL)
        classes(dialog.add_button('End session', Gtk.ResponseType.OK), 'destructive-action')
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        answer = dialog.run()
        dialog.destroy()
        if answer == Gtk.ResponseType.OK:
            self.tmux.kill(s['id'])
            self.closed.discard(s['id'])
            GLib.timeout_add(300, lambda: self.refresh() and False)

    def close(self, tab):
        """Kill the session on the private server; on a shared one only detach. The tab goes when the
        client exits."""
        if SHARED:
            self.closed.add(tab.sid)
            tab.detach()
        else:
            self.tmux.kill(tab.sid)

    def remove(self, tab):
        if tab not in self.tabs:
            return
        self.tabs.remove(tab)
        self.book.remove_page(self.book.page_num(tab.term))
        self.refresh()  # the last tab closing leaves Home, which shows what is still running

    def tab_for(self, page):
        return next((t for t in self.tabs if t.term is page), None)

    def current(self):
        return self.tab_for(self.book.get_nth_page(self.book.get_current_page()))

    def activate(self, page):
        toggle(self.home.pill, 'active', page is self.home.page)
        for t in self.tabs:
            toggle(t.pill, 'active', t.term is page)
        tab = self.tab_for(page)
        if tab:
            self.win.set_title(f'{tab.text} — Terminate')
            GLib.idle_add(tab.term.grab_focus)
        else:
            self.win.set_title('Terminate')
            GLib.idle_add(self.home.show)

    def free_color(self, tab):
        used = [t.color for t in self.tabs if t is not tab and t.color is not None]
        return min(range(len(PALETTE)), key=lambda i: (used.count(i), i))

    def refresh(self):
        """Once a second: names, sessions started elsewhere, the overview, and text copied in tmux."""
        info = claude.sessions()
        sessions = self.tmux.sessions()
        shown = {t.sid: t for t in self.tabs}
        for s in sessions:
            if s['id'] in shown:
                shown[s['id']].update(s, info)
            elif SHARED and s['id'] not in self.closed:
                self.add(s, info)
        shown = {t.sid for t in self.tabs}
        hidden = sum(1 for s in sessions if s['id'] not in shown)
        self.hidden_label.set_text(f'{hidden} hidden' if hidden else '')
        self.hidden_label.set_visible(bool(hidden))
        tab = self.current()
        if tab:
            self.win.set_title(f'{tab.text} — Terminate')
        else:
            self.home.update(sessions, info)
        # tmux copies a mouse drag into a paste buffer; VTE ignores the OSC 52 that would carry it.
        buf = self.tmux.newest_buffer()
        if buf and buf != self.buffer:
            Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(buf[1], -1)
        self.buffer = buf
        return True

    # Popovers

    def edit(self, tab):
        """Rename a tab and pick its colour. Enter or clicking away saves, Escape cancels."""
        pop = Gtk.Popover.new(tab.pill)
        pop.set_position(Gtk.PositionType.BOTTOM)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_border_width(12)
        entry = Gtk.Entry(width_chars=30)
        entry.set_text(tab.custom)
        entry.set_placeholder_text(tab.auto)
        hint = classes(Gtk.Label(label=f'Empty: “{tab.auto}”', xalign=0, ellipsize=Pango.EllipsizeMode.END,
                                 max_width_chars=36), 'dim-label', 'hint')
        swatches = Gtk.Box(spacing=6)
        buttons = []

        def pick(index):
            tab.set_color(index)
            self.tmux.set_color(tab.sid, index)
            for i, b in enumerate(buttons):
                toggle(b, 'chosen', i == index)

        for i, (name, _c) in enumerate(PALETTE):
            b = classes(Gtk.Button(), 'swatch', f'c{i}', *(['chosen'] if i == tab.color else []))
            b.set_tooltip_text(name)
            b.connect('clicked', lambda _b, i=i: pick(i))
            buttons.append(b)
            swatches.pack_start(b, False, False, 0)

        cancelled = []
        entry.connect('activate', lambda *_: pop.popdown())

        def escape(_widget, event):
            if event.keyval == Gdk.KEY_Escape:
                cancelled.append(1)
            return False  # the popover still closes as usual

        pop.connect('key-press-event', escape)

        def closed(*_):
            name = ' '.join(entry.get_text().split())
            if not cancelled and name != tab.custom:
                self.tmux.set_label(tab.sid, name)
                self.refresh()
            tab.term.grab_focus()
            GLib.idle_add(pop.destroy)

        pop.connect('closed', closed)
        for w in (classes(Gtk.Label(label='Tab name', xalign=0), 'dim-label'), entry, hint, swatches):
            box.pack_start(w, False, False, 0)
        pop.add(box)
        box.show_all()
        pop.popup()
        entry.grab_focus()

    def fill_sessions(self):
        """The Sessions list: everything running on this tmux server, with open tabs marked."""
        old = self.list_pop.get_child()
        if old:
            old.destroy()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_border_width(6)
        title = 'your tmux server' if SOCKET == 'default' else f'tmux server “{SOCKET}”'
        head = classes(Gtk.Label(label=f'Running on {title}', xalign=0), 'dim-label', 'hint')
        head.set_margin_start(8)
        head.set_margin_bottom(4)
        box.pack_start(head, False, False, 0)
        info = claude.sessions()
        shown = {t.sid for t in self.tabs}
        for s in self.tmux.sessions():
            text, auto = claude.describe(s, info)
            row = Gtk.Box(spacing=10)
            dot = classes(Gtk.Box(valign=Gtk.Align.CENTER), 'dot',
                          *([f'c{s["color"]}'] if s['color'].isdigit() else []))
            name = Gtk.Label(label=text, xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=34)
            state = classes(Gtk.Label(label='open' if s['id'] in shown else 'hidden'), 'dim-label', 'hint')
            num = classes(Gtk.Label(label=s['name']), 'dim-label', 'hint')
            row.pack_start(dot, False, False, 0)
            row.pack_start(name, True, True, 0)
            row.pack_start(state, False, False, 0)
            row.pack_start(num, False, False, 0)
            button = classes(Gtk.Button(relief=Gtk.ReliefStyle.NONE), 'session-row')
            button.add(row)
            button.set_tooltip_text(f'{auto}\n{s["title"]} · tmux session {s["name"]}')
            button.connect('clicked', lambda _b, s=s: (self.list_pop.popdown(), self.open(s)))
            box.pack_start(button, False, False, 0)
        self.list_pop.add(box)
        box.show_all()

    # Keys: Ctrl+Shift for what plain Ctrl means to the shell.

    def key(self, _win, event):
        if isinstance(self.win.get_focus(), Gtk.Entry):
            return False  # typing in a popover
        ctrl = event.state & Gdk.ModifierType.CONTROL_MASK
        shift = event.state & Gdk.ModifierType.SHIFT_MASK
        if not ctrl or not self.book:
            return False
        name = (Gdk.keyval_name(Gdk.keyval_to_lower(event.keyval)) or '').lower()
        tab = self.current()
        n = self.book.get_n_pages()  # Home is page 0, so tab 1 is page 1
        go = self.book.set_current_page
        if shift:
            actions = {
                't': self.new_tab,
                'w': lambda: tab and self.close(tab),
                'r': lambda: tab and self.edit(tab),
                's': lambda: self.list_button.set_active(True),
                'h': lambda: go(0),
                'c': lambda: tab and tab.term.copy_clipboard_format(Vte.Format.TEXT),
                'v': lambda: tab and tab.term.paste_clipboard(),
                'q': self.quit,
                'iso_left_tab': lambda: go((self.book.get_current_page() - 1) % n),
            }
        else:
            actions = {
                'tab': lambda: go((self.book.get_current_page() + 1) % n),
                '9': lambda: go(n - 1),
                '0': lambda: self.zoom(None),
            }
            actions.update({str(i): (lambda i=i: i < n and go(i)) for i in range(1, 9)})
        if name in ('equal', 'plus', 'kp_add'):
            actions[name] = lambda: self.zoom(1.1)
        if name in ('minus', 'kp_subtract') and not shift:
            actions[name] = lambda: self.zoom(1 / 1.1)
        if name in actions:
            actions[name]()
            return True
        return False

    def zoom(self, factor):
        """Text size in every tab, kept for next time."""
        self.scale = 1.0 if factor is None else min(3.0, max(0.5, self.scale * factor))
        for t in self.tabs:
            t.term.set_font_scale(self.scale)
        settings = config.load()
        settings['scale'] = round(self.scale, 3)
        config.save(settings)
        self.home.size.set_text(f'{round(self.scale * 100)}%')

    def quit(self, *_):
        # Ending our clients only detaches. The sessions keep running.
        for t in list(self.tabs):
            t.detach()
        Gtk.main_quit()
        return False


if __name__ == '__main__':
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    App()
    Gtk.main()
