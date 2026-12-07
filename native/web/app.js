// Terminate in a browser: Home lists the sessions, a pill opens one. The server decides what this
// device may do; when typing is off, nothing typed here is sent.

// Keep in step with PALETTE in terminate.py.
const PALETTE = ['#7aa2f7', '#9ece6a', '#e0af68', '#f7768e', '#bb9af7', '#7dcfff', '#ff9e64', '#73daca'];
const KEYS = { esc: '\x1b', tab: '\t', 'ctrl-c': '\x03', up: '\x1b[A', down: '\x1b[B', right: '\x1b[C', left: '\x1b[D', enter: '\r' };
const FONT = '"DejaVu Sans Mono", Menlo, Consolas, "Liberation Mono", monospace';

const $ = (id) => document.getElementById(id);
const el = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};

let state = { host: '', device: '', typing: false, sessions: [] };
let current = null;    // id of the session on screen, or null on Home
let term = null;
let fitAddon = null;
let socket = null;
let typing = false;    // what the server granted this connection
let size = null;       // { cols, rows } of the window while watching
let fontChoice = null; // null = fit the window to the screen's width
let retryTimer = null;

const colour = (session) => PALETTE[Number(session.color)] || '#8b8b96';
const sessionById = (id) => state.sessions.find((s) => s.id === id);

// State

async function refresh() {
  let response;
  try {
    response = await fetch('/api/state', { cache: 'no-store' });
  } catch {
    return; // the machine is away for a moment; the next tick tries again
  }
  if (response.status === 403) return location.reload(); // switched off: show why
  if (!response.ok) return;
  state = await response.json();
  render();
}

function render() {
  const { sessions } = state;
  document.title = current && sessionById(current) ? `${sessionById(current).text} — Terminate` : 'Terminate';

  $('mode').textContent = state.typing ? 'Typing on' : 'View only';
  $('mode').classList.toggle('typing', state.typing);
  $('home-button').classList.toggle('active', !current);

  $('tabs').replaceChildren(...sessions.map((s) => {
    const pill = el('button', 'pill' + (s.id === current ? ' active' : ''), s.text);
    pill.type = 'button';
    pill.style.setProperty('--c', colour(s));
    pill.title = s.about;
    pill.onclick = () => go(s.id);
    return pill;
  }));

  const count = (kind) => sessions.filter((s) => s.kind === kind).length;
  $('summary').textContent = `${state.host} · ${sessions.length} session${sessions.length === 1 ? '' : 's'}`;
  $('stats').replaceChildren(...[
    [sessions.length, 'Sessions'], [count('working'), 'Working'], [count('idle'), 'Idle'], [count('shell'), 'Shells'],
  ].map(([n, label]) => {
    const stat = el('div', 'stat');
    stat.append(el('b', '', String(n)), el('span', '', label));
    return stat;
  }));

  $('sessions').replaceChildren(...(sessions.length ? sessions.map((s) => {
    const row = el('button', `session ${s.kind}`);
    row.type = 'button';
    row.style.setProperty('--c', colour(s));
    const words = el('span', 'words');
    words.append(el('span', 'name', s.text), el('span', 'about', s.about));
    row.append(el('span', 'dot'), words, el('span', 'chevron', '›'));
    row.onclick = () => go(s.id);
    return row;
  }) : [el('div', 'empty', 'No sessions are running.')]));

  $('footnote').textContent = state.typing
    ? `This is ${state.device}. Typing is on: what you type here goes into the session.`
    : `This is ${state.device}. View only: to type from here, switch on “Typing from the browser” in Terminate on ${state.host}.`;

  const shown = current && sessionById(current);
  if (shown) $('about').textContent = shown.about;
}

// Moving between Home and a session. The address carries the session, so Back and reload work.

function go(id) {
  location.hash = id ? `#${encodeURIComponent(id)}` : '';
}

function route() {
  const id = decodeURIComponent(location.hash.slice(1)) || null;
  if (id === current) return;
  disconnect();
  current = id;
  $('home').hidden = Boolean(id);
  $('terminal').hidden = !id;
  note('');
  render();
  if (id) connect(id);
}

// The terminal

function ensureTerminal() {
  if (term) return;
  term = new Terminal({
    fontFamily: FONT,
    fontSize: 13,
    scrollback: 0, // tmux keeps the history
    cursorBlink: false,
    theme: { background: '#1b1b1f', foreground: '#d7d7de' },
  });
  fitAddon = new FitAddon.FitAddon();
  term.loadAddon(fitAddon);
  term.open($('screen'));
  term.onData((data) => { if (typing) send({ type: 'input', data }); });
  term.onResize(({ cols, rows }) => { if (typing) send({ type: 'resize', cols, rows }); });
}

function send(message) {
  if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(message));
}

function note(text) {
  $('notice').textContent = text;
  $('notice').hidden = !text;
}

function disconnect() {
  clearTimeout(retryTimer);
  if (socket) {
    socket.onclose = null;
    socket.close();
    socket = null;
  }
}

function connect(id) {
  ensureTerminal();
  const ws = new WebSocket(`ws://${location.host}/ws?session=${encodeURIComponent(id)}`);
  ws.binaryType = 'arraybuffer';
  socket = ws;
  let ended = false;

  ws.onmessage = (event) => {
    if (typeof event.data !== 'string') return term.write(new Uint8Array(event.data));
    const message = JSON.parse(event.data);
    if (message.type === 'hello') {
      note('');
      term.reset(); // tmux draws the whole screen for a new client
      typing = message.typing;
      term.options.disableStdin = !typing;
      $('keys').hidden = !typing;
      size = { cols: message.cols, rows: message.rows };
      layout();
      if (typing) term.focus();
    } else if (message.type === 'size') {
      size = { cols: message.cols, rows: message.rows };
      layout();
    } else if (message.type === 'gone') {
      ended = true;
      note('This session has ended.');
      refresh();
    }
    // 'again': the rules changed. The server closes the line and we reconnect below.
  };

  ws.onclose = () => {
    if (socket !== ws || ended) return;
    note('Reconnecting…');
    retryTimer = setTimeout(() => { if (current === id) connect(id); }, 1500);
  };
}

// Watching: the terminal is exactly the window's size, and the text shrinks until it fits the
// screen's width (or A− / A+ picks a size and the screen scrolls).
// Typing: the terminal fills the screen and tmux follows, like any other client.
function layout() {
  if (!term || !size) return;
  const screen = $('screen');
  const fitted = fontChoice === null;
  $('fit').classList.toggle('on', fitted);
  if (typing) {
    term.options.fontSize = fontChoice || 13;
    fitAddon.fit();
    send({ type: 'resize', cols: term.cols, rows: term.rows }); // also when fit() changed nothing
    return;
  }
  term.resize(size.cols, size.rows);
  term.options.fontSize = fitted ? fitSize(screen.clientWidth - 8, size.cols) : fontChoice;
}

function fitSize(width, cols) {
  const canvas = fitSize.canvas || (fitSize.canvas = document.createElement('canvas').getContext('2d'));
  canvas.font = `100px ${FONT}`;
  const perChar = canvas.measureText('M'.repeat(20)).width / 2000; // width of one cell per pixel of font size
  return Math.max(6, Math.min(15, Math.floor(width / (cols * perChar * 1.01))));
}

function step(delta) {
  fontChoice = Math.max(6, Math.min(24, (term ? term.options.fontSize : 13) + delta));
  layout();
}

$('smaller').onclick = () => step(-1);
$('larger').onclick = () => step(1);
$('fit').onclick = () => { fontChoice = null; layout(); };
$('home-button').onclick = () => go(null);
$('keys').addEventListener('click', (event) => {
  const key = event.target.closest('button');
  if (key) {
    send({ type: 'input', data: KEYS[key.dataset.send] });
    term.focus();
  }
});

window.addEventListener('hashchange', route);
window.addEventListener('resize', layout);
setInterval(refresh, 3000);
refresh().then(route);
