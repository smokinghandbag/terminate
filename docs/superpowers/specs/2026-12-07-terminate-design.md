# Terminate: tabbed tmux terminal

Approved 2026-12-07.

## Goal

A small local desktop app for macOS and Linux that shows tmux sessions as
Chrome-style tabs. No accounts, no SSH hosts, no sync.

## Behaviour

- One window: tab strip on top, terminal below.
- Each tab is one tmux session on a private server (`tmux -L terminate`), so the
  app's sessions never mix with tmux used elsewhere.
- New tab creates a session and attaches to it.
- Closing a tab kills its session. A session that ends by itself (`exit`) closes
  its tab. Closing the last tab closes the window, and the app quits when the
  window closes.
- Quitting leaves every session running. On launch the app opens one tab per
  existing session, in creation order, or creates one if there are none.
- Tab titles are `<current command> — <current folder>`, or the command alone
  when tmux cannot read the folder. No manual rename.
- The app asks tmux for the titles once a second while the window is not
  minimised. (Changed during the build: the first version let tmux push the
  terminal title, but with the status bar off tmux only sends a new title on
  its next wake-up, so titles sat stale until the next keypress.)
- On the private server: status bar off, mouse on. The user's `~/.tmux.conf`
  still loads; these options are set after it.
- Drag to select copies to the system clipboard (tmux copy mode, sent out as
  OSC 52). The renderer handles OSC 52 itself: tmux sends it with an empty
  target, which xterm's clipboard addon ignores. Option-drag (Mac) or
  Shift-drag (Linux) makes a plain terminal selection instead.

## Shortcuts

| Action | macOS | Linux |
|---|---|---|
| New tab | Cmd+T | Ctrl+Shift+T |
| Close tab | Cmd+W | Ctrl+Shift+W |
| Paste / Copy | Cmd+V / Cmd+C | Ctrl+Shift+V / Ctrl+Shift+C |
| Tab 1–8, last tab | Cmd+1–8, Cmd+9 | Ctrl+1–8, Ctrl+9 |
| Next / previous tab | Ctrl+Tab / Ctrl+Shift+Tab | same |
| Zoom in / out / reset | Cmd+= / Cmd+- / Cmd+0 | Ctrl+= / Ctrl+- / Ctrl+0 |

Linux uses Ctrl+Shift for new, close, copy and paste because plain Ctrl+T,
Ctrl+W, Ctrl+C and Ctrl+V belong to the shell. Shortcuts live in the
application menu, which sends a command to the renderer.

## Structure

Electron, xterm.js and node-pty. No framework, no bundler.

| File | Job |
|---|---|
| `src/tmux.js` | Finds the tmux binary; `sessions` (ids and titles), `create`, `kill` on a named socket; builds the attach command. No Electron imports, so it is testable with plain Node. |
| `src/main.js` | Window, menu, one PTY per tab running `tmux attach`, and the once-a-second title poll. Relays bytes over IPC. |
| `src/preload.js` | Bridge: `sessions`, `create`, `kill`, `attach`, `write`, `resize`, and `data` / `exit` / `titles` / `command` events. |
| `src/index.html`, `src/renderer.js`, `src/style.css` | Tab strip and one xterm.js terminal per tab; only the active one is shown and sized. |

Data flow: keys → xterm.js → IPC → PTY → tmux, and output back the same way.
Resizing the window refits the active terminal, which resizes its PTY.

Closing a tab only asks tmux to kill the session. The tab is removed when the
attached PTY exits, so a clicked close and a typed `exit` take the same path.

## Edge cases

- tmux not found: one screen with the install command for the OS. No fallback.
- Apps started from Finder or a dock have a minimal PATH and no locale, so the
  app also looks for tmux in `/opt/homebrew/bin`, `/usr/local/bin` and
  `/usr/bin`, runs tmux with `-u`, and sets `LANG` when it is missing.

## Packaging

- `npm start` runs the app.
- `npm run dist` builds a `.dmg` on macOS and an AppImage plus `.deb` on Linux.
  The Linux packages must be built on Linux because node-pty is native.
- The macOS build is signed ad hoc (`identity: "-"`), not with a keychain
  certificate, so it is for the machine that built it.
- Signing fails when the output folder is inside iCloud Drive, which stamps
  Finder metadata on the app. The README gives the command to build elsewhere.

## Testing

- `npm test`: Node's built-in runner against `src/tmux.js` on a throwaway
  socket (list with no server, create, order, kill).
- Manual run-through of every behaviour above in the running app on macOS.
  The Linux build is not exercised from the Mac.

## Out of scope

SSH and saved hosts, login and sync, settings screen, themes, split-pane UI
(tmux's own splits still work), tab reordering, tab rename.
