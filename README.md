# Terminate

A tabbed terminal for macOS and Linux. Each tab is a tmux session, so everything
keeps running when you quit the app and comes back when you reopen it.

## Requirements

- tmux: `brew install tmux` (macOS) or `sudo apt install tmux` (Debian/Ubuntu)
- Node.js 22.12 or newer, to run from source or to build
- Linux only: a compiler for the terminal module, `sudo apt install build-essential python3`

## Run

```bash
npm install
npm start
```

## Build an installable app

```bash
npm run dist
```

Output goes to `dist/`: a `.dmg` on macOS, an AppImage and a `.deb` on Linux.
Build on the system you are building for.

- **macOS, project inside iCloud Drive** (for example `~/Documents` with Desktop
  & Documents syncing on): the build fails at code signing, because iCloud adds
  Finder metadata to the app. Send the output somewhere outside iCloud:

  ```bash
  npm run dist -- -c.directories.output="$HOME/.cache/terminate-dist"
  ```

- The macOS build is signed ad hoc. It runs on the Mac that built it; another
  Mac will block it until you allow it in System Settings → Privacy & Security.
- `build.linux.maintainer` in `package.json` is a placeholder that the `.deb`
  format requires.

## Shortcuts

| Action | macOS | Linux |
|---|---|---|
| New tab | Cmd+T | Ctrl+Shift+T |
| Close tab | Cmd+W | Ctrl+Shift+W |
| Copy / paste | Cmd+C / Cmd+V | Ctrl+Shift+C / Ctrl+Shift+V |
| Tab 1–8, last tab | Cmd+1–8, Cmd+9 | Ctrl+1–8, Ctrl+9 |
| Next / previous tab | Ctrl+Tab / Ctrl+Shift+Tab | same |
| Zoom in / out / reset | Cmd+= / Cmd+- / Cmd+0 | Ctrl+= / Ctrl+- / Ctrl+0 |

Middle-click a tab to close it. Dragging over text copies it to the clipboard;
hold Option (macOS) or Shift (Linux) while dragging for a plain selection.
The scroll wheel scrolls tmux history.

## How it works

The app keeps its sessions on a private tmux server, separate from any tmux you
use elsewhere. Closing a tab kills its session; quitting the app does not.

```bash
tmux -L terminate ls            # the sessions behind the tabs
tmux -L terminate kill-server   # end them all
```

### Use your everyday tmux server

To see the sessions you already run in tmux as tabs, start the app with
`TERMINATE_SOCKET` set to that server's socket name (`default` unless you use `-L`):

```bash
TERMINATE_SOCKET=default ./Terminate-0.1.0.AppImage
```

Those sessions are shared with your other terminals, so closing a tab only
detaches from its session and leaves it running. The app's own settings apply
only to the sessions it creates.

Your `~/.tmux.conf` still applies. On top of it the app turns the status bar
off and the mouse on for the sessions it creates. A tab's title is what its session is running and the
folder it is in, refreshed once a second.

| File | Job |
|---|---|
| `src/tmux.js` | Every tmux command the app runs |
| `src/main.js` | Window, menu, one PTY per tab |
| `src/preload.js` | Bridge between the two sides |
| `src/renderer.js`, `index.html`, `style.css` | Tab strip and terminals |

## Tests

```bash
npm test
```

Covers `src/tmux.js` against a throwaway tmux server.
