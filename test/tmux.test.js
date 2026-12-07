const test = require('node:test');
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');

// Pretend the app was started from inside another tmux session.
process.env.TMUX = '/tmp/elsewhere,1,0';

const socket = `terminate-test-${process.pid}`;
const tmux = require('../src/tmux')(socket);
const raw = (...args) => execFileSync(tmux.bin, ['-u', '-L', socket, ...args], { encoding: 'utf8', env: tmux.env }).trim();
const ids = async () => (await tmux.sessions()).map((session) => session.id);

test.after(() => {
  try {
    const socketFile = raw('display-message', '-p', '#{socket_path}');
    raw('kill-server');
    fs.rmSync(socketFile, { force: true }); // tmux leaves the socket file behind
  } catch {}
});

test('does not pass an outer tmux session on, which would make attach refuse to nest', () => {
  assert.equal(tmux.env.TMUX, undefined);
});

test('finds a tmux binary', () => {
  assert.ok(tmux.bin);
});

test('reports no sessions when no server is running', async () => {
  assert.deepEqual(await tmux.sessions(), []);
});

test('creates sessions and reports them in creation order, past ten', async () => {
  const created = [];
  for (let i = 0; i < 11; i++) created.push(await tmux.create());
  assert.match(created[0], /^\$\d+$/);
  assert.deepEqual(await ids(), created);
});

test('applies the app options to its own sessions, not the whole server', async () => {
  const [id] = await ids();
  assert.equal(raw('show-options', '-t', id, '-v', 'status'), 'off');
  assert.equal(raw('show-options', '-t', id, '-v', 'mouse'), 'on');
  // The server's defaults are untouched, and a session made by another client sets nothing of its own.
  assert.notEqual(raw('show-options', '-gv', 'status'), 'off');
  const other = raw('new-session', '-d', '-P', '-F', '#{session_id}');
  assert.equal(raw('show-options', '-t', other), '');
  raw('kill-session', '-t', other);
});

test('titles a session with what it is running and the folder it is in', async () => {
  const [id] = await ids();
  raw('send-keys', '-t', id, 'cd /tmp', 'Enter');
  let title;
  for (let i = 0; i < 30 && !/^\S+ — tmp$/.test(title); i++) {
    await new Promise((resolve) => setTimeout(resolve, 100));
    title = (await tmux.sessions())[0].title;
  }
  assert.match(title, /^\S+ — tmp$/);
});

test('kills a session', async () => {
  const [first, ...rest] = await ids();
  await tmux.kill(first);
  assert.deepEqual(await ids(), rest);
});

test('attach arguments target the session on the private socket', () => {
  assert.deepEqual(tmux.attachArgs('$3'), ['-u', '-L', socket, 'attach-session', '-t', '$3']);
});
