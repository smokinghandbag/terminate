// Every tmux command the app runs. No Electron imports, so plain Node can test it.
const { execFile } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

// Apps started from Finder or a dock get a minimal PATH and no locale.
const dirs = [...(process.env.PATH || '').split(path.delimiter).filter(Boolean), '/opt/homebrew/bin', '/usr/local/bin', '/usr/bin'];
const bin = dirs.map((dir) => path.join(dir, 'tmux')).find((file) => fs.existsSync(file)) || null;
// TMUX is dropped so that starting the app from inside tmux does not make attach refuse to nest.
const { TMUX, TMUX_PANE, ...inherited } = process.env;
const env = { ...inherited, TERM: 'xterm-256color', COLORTERM: 'truecolor', LANG: inherited.LANG || 'en_US.UTF-8' };

// Set on each session the app creates, never globally, so other tmux clients on a shared server keep
// their status bar. The tab strip replaces it.
const OPTIONS = { status: 'off', mouse: 'on' };

// One line per session: its id, what its active pane is running, and that pane's folder.
const SESSION_FORMAT = '#{session_id}\t#{pane_current_command}\t#{b:pane_current_path}';

module.exports = (socket) => {
  const base = ['-u', '-L', socket];
  const run = (...args) => new Promise((resolve, reject) => {
    execFile(bin, [...base, ...args], { env }, (err, stdout) => (err ? reject(err) : resolve(stdout.trim())));
  });

  return {
    bin,
    env,
    // [{ id, title }] in creation order: ids look like "$7" and count up.
    // tmux cannot always read the folder (e.g. `top` on macOS), so the title may be the command alone.
    sessions: () => run('list-sessions', '-F', SESSION_FORMAT).then(
      (out) => out.split('\n').filter(Boolean)
        .map((line) => line.split('\t'))
        .map(([id, command, folder]) => ({ id, title: folder ? `${command} — ${folder}` : command }))
        .sort((a, b) => a.id.slice(1) - b.id.slice(1)),
      () => [], // no server running yet
    ),
    create: async () => {
      const id = await run('new-session', '-d', '-P', '-F', '#{session_id}', '-c', os.homedir());
      await run(...Object.entries(OPTIONS).flatMap(([name, value]) => ['set', '-t', id, name, value, ';']));
      return id;
    },
    kill: (id) => run('kill-session', '-t', id),
    attachArgs: (id) => [...base, 'attach-session', '-t', id],
  };
};
