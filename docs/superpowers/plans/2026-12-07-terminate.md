# Terminate Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A local macOS/Linux desktop app that shows tmux sessions as Chrome-style tabs.

**Architecture:** Electron main process owns one PTY per tab, each running `tmux attach` against a private tmux server (`-L terminate`). The renderer holds one xterm.js terminal per tab and talks to main through a narrow preload bridge. All tmux commands live in one Electron-free module so they can be tested with plain Node.

**Tech Stack:** Electron, node-pty, @xterm/xterm (+ fit addon), electron-builder, Node's built-in test runner.

Spec: `docs/superpowers/specs/2026-12-07-terminate-design.md`

This plan is deliberately short: the app is six small files written in one
session. It fixes the file map, the interfaces between files, the order of
work, and the checks. Status: all tasks done on 2026-12-07; the interfaces
below are as built.

---

## File map

| File | Responsibility |
|---|---|
| `package.json` | Scripts (`start`, `test`, `dist`), dependencies, electron-builder config |
| `src/tmux.js` | `module.exports = (socket) => ({ bin, env, sessions, create, kill, attachArgs })` |
| `src/main.js` | Window, menu, PTY map, IPC handlers, title poll |
| `src/preload.js` | `window.api` bridge |
| `src/index.html`, `src/style.css`, `src/renderer.js` | Tab strip and terminals |
| `test/tmux.test.js` | Tests for `src/tmux.js` |

## Interfaces

`src/tmux.js`, given a socket name:

- `bin`: absolute path to tmux, or `null` when not found.
- `env`: environment for every tmux process (`TERM`, `COLORTERM`, `LANG` filled in, `TMUX` removed).
- `sessions()` → `Promise<{ id, title }[]>`: in creation order; `[]` when no server runs. Ids look like `$0`, `$1`.
- `create()` → `Promise<string>`: new detached session id; also applies the server options.
- `kill(id)` → `Promise<void>`.
- `attachArgs(id)` → `string[]`: arguments for the PTY's `tmux attach`.

IPC channels:

| Channel | Direction | Payload |
|---|---|---|
| `sessions` | renderer → main (invoke) | returns `{ id, title }[]`, or `null` when tmux is missing |
| `create` | renderer → main (invoke) | returns session id |
| `kill` | renderer → main (invoke) | `id` |
| `attach` | renderer → main | `id, cols, rows` |
| `write` | renderer → main | `id, data` |
| `resize` | renderer → main | `id, cols, rows` |
| `data` | main → renderer | `id, data` |
| `exit` | main → renderer | `id` |
| `titles` | main → renderer, once a second | `{ id, title }[]` |
| `command` | main → renderer | `'new' \| 'close' \| 'next' \| 'prev' \| 'goto', index?` |

## Task 1: Scaffold

- [x] `brew install tmux`, confirm with `tmux -V`
- [x] `git init`, `.gitignore` with `node_modules/` and `dist/`
- [x] `package.json` with scripts `start: electron .`, `test: node --test test/*.test.js`, `dist: electron-builder`
- [x] `npm install @xterm/xterm @xterm/addon-fit node-pty` and `npm install -D electron electron-builder`
- [x] Confirm node-pty spawns. It did not: its prebuilt `spawn-helper` ships without the execute bit, fixed by the `postinstall` script.

## Task 2: tmux layer, test first

- [x] Write `test/tmux.test.js` (no outer `TMUX` passed on; binary found; no sessions without a server; creation order past ten; server options; title is command and folder; kill; attach arguments)
- [x] Run `npm test`, see it fail, write `src/tmux.js`, see all eight pass

## Task 3: Main process and bridge

- [x] `src/preload.js` exposing `window.api` for the channels above, plus `platform`
- [x] `src/main.js`: window (`hiddenInset` title bar on macOS, auto-hidden menu bar on Linux), menu with the spec's shortcuts, PTY map, IPC handlers, title poll; on window close, kill the PTYs (detaches, sessions survive) and quit

## Task 4: Renderer

- [x] `src/index.html` loading xterm.js and the fit addon by `<script>` from `node_modules`, with a CSP
- [x] `src/style.css`: tab strip, tabs, panes
- [x] `src/renderer.js`: startup (`sessions`, create one if empty, tmux-missing screen), `addTab`, `select`, `removeTab`, command handling, resize handling, OSC 52 copy

## Task 5: Verify in the running app (macOS)

Driven over the Chrome DevTools Protocol with real key and mouse events, and
menu items triggered from the main process.

- [x] Launches with one tab and a working shell
- [x] New tab, switch by click, close by ×, middle-click, `exit` closes the tab, last tab closes the window
- [x] Titles update to command and folder without input
- [x] Quit with sessions open, relaunch, tabs return with their content
- [x] Sessions are on the private socket only
- [x] Resize and zoom refit; unicode and colour render; wheel scrolls history
- [x] Drag copies to the clipboard; paste; Option-drag selects
- [x] Every menu command. Not done: pressing the physical shortcut keys.

## Task 6: Package

- [x] `npm run dist` on macOS produces a `.dmg` (ad-hoc signed; output must be outside iCloud Drive)
- [x] The packaged app starts and attaches (node-pty unpacked from the asar)
- [x] Linux packaging config accepted in a dry run on the Mac. Not done: a real build and run on Linux.
