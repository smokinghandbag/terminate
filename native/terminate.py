#!/usr/bin/env python3
"""Terminate, native: a tabbed tmux terminal on GTK 3 and VTE (the widget gnome-terminal uses)."""
import os
import signal
import sys

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
gi.require_version('Vte', '2.91')
from gi.repository import Gdk, GLib, Gtk, Pango, Vte  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from terminate_tmux import Tmux  # noqa: E402

# TERMINATE_SOCKET=default shows the sessions of your everyday tmux server as tabs. Those sessions are
# shared, so closing a tab only detaches from them, and sessions started elsewhere join as new tabs.
SOCKET = os.environ.get('TERMINATE_SOCKET', 'terminate')
SHARED = SOCKET != 'terminate'

BG, FG, STRIP = '#1b1b1f', '#d7d7de', '#0f0f12'
CSS = f"""
notebook header {{ background: {STRIP}; border: none; }}
notebook tab {{ padding: 4px 6px 4px 12px; color: #8b8b96; background: {STRIP}; border: none; }}
notebook tab:checked {{ color: {FG}; background: {BG}; }}
notebook tab button {{ min-width: 16px; min-height: 16px; padding: 0; }}
notebook > stack {{ background: {BG}; }}
"""


def rgba(spec):
    c = Gdk.RGBA()
    c.parse(spec)
    return c


class Tab:
    def __init__(self, app, sid, title):
        self.app, self.sid, self.pid = app, sid, None
        self.term = Vte.Terminal()
        self.term.set_colors(rgba(FG), rgba(BG), None)
        self.term.set_scrollback_lines(0)  # tmux keeps the history
        self.term.set_font(Pango.FontDescription('Monospace 11'))
        self.term.set_font_scale(app.scale)
        self.term.connect('child-exited', lambda *_: app.remove(self))

        self.label = Gtk.Label(label=title, ellipsize=Pango.EllipsizeMode.END, width_chars=18,
                               max_width_chars=28, xalign=0)
        close = Gtk.Button.new_from_icon_name('window-close-symbolic', Gtk.IconSize.MENU)
        close.set_relief(Gtk.ReliefStyle.NONE)
        close.set_tooltip_text('Close tab')
        close.connect('clicked', lambda *_: app.close(self))
        box = Gtk.Box(spacing=6)
        box.pack_start(self.label, True, True, 0)
        box.pack_start(close, False, False, 0)
        # Middle-click closes, as in a browser.
        self.handle = Gtk.EventBox(visible_window=False)
        self.handle.add(box)
        self.handle.connect('button-press-event',
                            lambda _w, e: e.button == 2 and (app.close(self) or True))
        self.handle.show_all()
        self.set_title(title)

        envv = [f'{k}={v}' for k, v in app.tmux.env.items()]
        self.term.spawn_async(Vte.PtyFlags.DEFAULT, os.path.expanduser('~'),
                              app.tmux.attach_argv(sid), envv, GLib.SpawnFlags.DEFAULT,
                              None, None, -1, None, self.spawned)

    def spawned(self, _term, pid, error, *_):
        if error:
            self.app.remove(self)
        else:
            self.pid = pid

    def set_title(self, title):
        self.label.set_text(title)
        self.handle.set_tooltip_text(title)

    def detach(self):
        """End only this app's tmux client. The session keeps running."""
        if self.pid:
            try:
                os.kill(self.pid, signal.SIGHUP)
            except ProcessLookupError:
                pass


class App:
    def __init__(self):
        self.tmux = Tmux(SOCKET)
        self.tabs = []
        self.scale = 1.0
        self.closed = set()  # shared sessions the user closed here; not re-added by the refresh

        style = Gtk.CssProvider()
        style.load_from_data(CSS.encode())
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), style,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        Gtk.Settings.get_default().set_property('gtk-application-prefer-dark-theme', True)

        self.win = Gtk.Window(title='Terminate')
        self.win.set_default_size(1000, 640)
        self.win.set_icon_name('utilities-terminal')
        self.win.connect('delete-event', self.quit)
        self.win.connect('key-press-event', self.key)

        if not self.tmux.bin:
            self.win.add(Gtk.Label(label='tmux was not found. Install it, then reopen Terminate.\n\n'
                                         'sudo apt install tmux', justify=Gtk.Justification.CENTER))
            self.win.show_all()
            return

        self.book = Gtk.Notebook(scrollable=True, show_border=False)
        self.book.connect('switch-page', lambda _b, page, _n: GLib.idle_add(page.grab_focus))
        new = Gtk.Button.new_from_icon_name('list-add-symbolic', Gtk.IconSize.MENU)
        new.set_relief(Gtk.ReliefStyle.NONE)
        new.set_tooltip_text('New tab')
        new.connect('clicked', lambda *_: self.new_tab())
        new.show()
        self.book.set_action_widget(new, Gtk.PackType.END)
        self.win.add(self.book)
        self.win.show_all()

        sessions = self.tmux.sessions() or [(self.tmux.create(), 'New tab')]
        for sid, title in sessions:
            self.add(sid, title)
        self.book.set_current_page(0)
        self.buffer = self.tmux.newest_buffer()
        GLib.timeout_add_seconds(1, self.refresh)

    # Tabs

    def add(self, sid, title='New tab'):
        tab = Tab(self, sid, title)
        self.tabs.append(tab)
        n = self.book.append_page(tab.term, tab.handle)
        self.book.set_tab_reorderable(tab.term, True)
        tab.term.show()
        return n

    def new_tab(self):
        self.book.set_current_page(self.add(self.tmux.create()))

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
        if not self.tabs:
            self.quit()

    def current(self):
        page = self.book.get_nth_page(self.book.get_current_page())
        return next((t for t in self.tabs if t.term is page), None)

    def refresh(self):
        """Once a second: tab titles, sessions started elsewhere, and text copied in tmux."""
        if not self.tabs:
            return False
        sessions = self.tmux.sessions()
        shown = {t.sid: t for t in self.tabs}
        for sid, title in sessions:
            if sid in shown:
                shown[sid].set_title(title)
            elif SHARED and sid not in self.closed:
                self.add(sid, title)
        # tmux copies a mouse drag into a paste buffer; VTE ignores the OSC 52 that would carry it.
        buf = self.tmux.newest_buffer()
        if buf and buf != self.buffer:
            Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(buf[1], -1)
        self.buffer = buf
        return True

    # Keys: Ctrl+Shift for what plain Ctrl means to the shell.

    def key(self, _win, event):
        ctrl = event.state & Gdk.ModifierType.CONTROL_MASK
        shift = event.state & Gdk.ModifierType.SHIFT_MASK
        if not ctrl or not getattr(self, 'book', None):
            return False
        name = (Gdk.keyval_name(Gdk.keyval_to_lower(event.keyval)) or '').lower()
        tab = self.current()
        n = self.book.get_n_pages()
        actions = {}
        if shift:
            actions = {
                't': self.new_tab,
                'w': lambda: tab and self.close(tab),
                'c': lambda: tab and tab.term.copy_clipboard_format(Vte.Format.TEXT),
                'v': lambda: tab and tab.term.paste_clipboard(),
                'q': self.quit,
                'iso_left_tab': lambda: self.book.set_current_page((self.book.get_current_page() - 1) % n),
            }
        else:
            actions = {
                'tab': lambda: self.book.set_current_page((self.book.get_current_page() + 1) % n),
                '9': lambda: self.book.set_current_page(n - 1),
                '0': lambda: self.zoom(None),
            }
            actions.update({str(i): (lambda i=i: self.book.set_current_page(i - 1)) for i in range(1, 9)})
        if name in ('equal', 'plus', 'kp_add'):
            actions[name] = lambda: self.zoom(1.1)
        if name in ('minus', 'kp_subtract') and not shift:
            actions[name] = lambda: self.zoom(1 / 1.1)
        if name in actions:
            actions[name]()
            return True
        return False

    def zoom(self, factor):
        self.scale = 1.0 if factor is None else min(3.0, max(0.5, self.scale * factor))
        for t in self.tabs:
            t.term.set_font_scale(self.scale)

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
