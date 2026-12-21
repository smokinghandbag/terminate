// Terminate in a browser: Home lists the sessions, a pill opens one. The server decides what this
// device may do; while control is off, nothing typed or pressed here changes anything there.

// Keep in step with PALETTE in terminate.py.
const PALETTE = ['#7aa2f7', '#9ece6a', '#e0af68', '#f7768e', '#bb9af7', '#7dcfff', '#ff9e64', '#73daca'];
const KEYS = { esc: '\x1b', tab: '\t', 'ctrl-c': '\x03', up: '\x1b[A', down: '\x1b[B', right: '\x1b[C', left: '\x1b[D', enter: '\r' };
const FONT = '"DejaVu Sans Mono", Menlo, Consolas, "Liberation Mono", monospace';

const $ = (id) => document.getElementById(id);
const el = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  if (tag === 'button') node.type = 'button';
  return node;
};

let state = { host: '', device: '', typing: false, sessions: [] };
let loaded = false;
let current = null;    // id of the session on screen, or null on Home
let term = null;
let fitAddon = null;
let socket = null;
let typing = false;    // what the server granted this connection
let size = null;       // { cols, rows } of the window while watching
let fontChoice = null; // null = fit the window to the screen
let retryTimer = null;
let confirming = null; // id of the session whose "End" is waiting for a yes
let dragging = false;
let drawn = '';        // what render() last drew, so an unchanged state redraws nothing

// This browser's own arrangement: which tabs are closed here, and their order. Sessions are known by
// id and start time, because tmux hands the same ids out again after a restart.
const store = {
  get(name, fallback) {
    try { return JSON.parse(localStorage.getItem(name)) ?? fallback; } catch { return fallback; }
  },
  set(name, value) {
    try { localStorage.setItem(name, JSON.stringify(value)); } catch { /* private window: lasts until reload */ }
  },
};
let order = store.get('terminate.order', []);
let closed = new Set(store.get('terminate.closed', []));
const keyOf = (session) => `${session.id}:${session.created}`;

const colour = (session) => PALETTE[Number(session.color)] || '#8b8b96';
const sessionById = (id) => state.sessions.find((s) => s.id === id);
const isClosed = (session) => closed.has(keyOf(session));
const openTabs = () => state.sessions
  .filter((s) => !isClosed(s))
  .map((s, i) => ({ s, at: order.indexOf(keyOf(s)), i }))
  .sort((a, b) => (a.at < 0 ? 1e6 + a.i : a.at) - (b.at < 0 ? 1e6 + b.i : b.at))
  .map((entry) => entry.s);

function saveArrangement() {
  // Forget sessions that no longer exist.
  const alive = new Set(state.sessions.map(keyOf));
  order = order.filter((k) => alive.has(k));
  closed = new Set([...closed].filter((k) => alive.has(k)));
  store.set('terminate.order', order);
  store.set('terminate.closed', [...closed]);
}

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
  // The readings change every time; they are drawn in place, apart from the rest.
  const { computer, usage, ...rest } = await response.json();
  state = rest;
  loaded = true;
  renderReadings(computer, usage);
  render();
}

async function change(path, body) {
  let response;
  try {
    response = await fetch(path, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}),
    });
  } catch {
    flash('Could not reach the computer.');
    return null;
  }
  if (response.ok) return response.json();
  const { error } = await response.json().catch(() => ({}));
  flash({
    'watch-only': `Control from the browser is off. Switch it on in Terminate on ${state.host}.`,
    'no-server': `Nothing is running on ${state.host} yet. Open Terminate there first.`,
    'no-session': 'That session has already ended.',
  }[error] || 'That did not work.');
  refresh();
  return null;
}

function flash(text) {
  $('flash').textContent = text;
  $('flash').hidden = false;
  clearTimeout(flash.timer);
  flash.timer = setTimeout(() => { $('flash').hidden = true; }, 5000);
}

function render() {
  const { sessions } = state;
  const tabs = openTabs();
  const picture = JSON.stringify([state, current, tabs.map(keyOf), [...closed], confirming]);
  if (picture === drawn) return;
  drawn = picture;

  const shown = current && sessionById(current);
  // Sessions waiting for you: a count in the title and a dot on the tab's icon, to be seen from
  // another tab; a dot on Home, to be seen from inside a session.
  const waiting = sessions.filter((s) => s.kind === 'waiting').length;
  document.title = (waiting ? `(${waiting}) ` : '') + (shown ? `${shown.text} — Terminate` : 'Terminate');
  const icon = waiting ? '/icon-alert.svg' : '/icon.svg';
  if ($('favicon').getAttribute('href') !== icon) $('favicon').href = icon;
  $('home-button').classList.toggle('alert', waiting > 0);
  $('home-button').title = waiting ? `${waiting} session${waiting === 1 ? ' is' : 's are'} waiting for you` : '';
  $('mode').textContent = state.typing ? 'Control on' : 'View only';
  $('mode').classList.toggle('typing', state.typing);
  $('home-button').classList.toggle('active', !current);
  $('new').hidden = !state.typing;
  if (shown) $('about').textContent = shown.about;

  if (!dragging) $('tabs').replaceChildren(...tabs.map(pill));

  const count = (kind) => sessions.filter((s) => s.kind === kind).length;
  const hiddenCount = sessions.filter(isClosed).length;
  $('summary').textContent = `${state.host} · ${sessions.length} session${sessions.length === 1 ? '' : 's'}`
    + (hiddenCount ? ` · ${hiddenCount} closed here` : '');
  $('stats').replaceChildren(...[
    [sessions.length, 'Sessions'], [count('waiting'), 'Waiting'], [count('working'), 'Working'],
    [count('idle'), 'Idle'], [count('shell'), 'Shells'],
  ].map(([n, label]) => {
    const stat = el('div', 'stat' + (label === 'Waiting' && n ? ' alert' : ''));
    stat.append(el('b', '', String(n)), el('span', '', label));
    return stat;
  }));
  // The server ranks them: waiting for you, then at work, then the rest.
  $('sessions').replaceChildren(...(sessions.length ? [...sessions].sort((a, b) => a.rank - b.rank).map(row)
    : [el('div', 'empty', loaded ? 'No sessions are running.' : 'Loading…')]));

  // History: closed Claude sessions. With control on, each can be reopened as it was.
  if (state.history) {
    $('history-note').textContent = state.history.note;
    $('history').replaceChildren(...(state.history.rows.length ? state.history.rows.map((past) => {
      const node = el('div', 'past');
      const words = el('span', 'words');
      words.append(el('span', 'name', past.name), el('span', 'about', past.about));
      node.append(words);
      if (state.typing) {
        const again = el('button', 'quiet', 'Reopen');
        again.title = past.command;
        again.onclick = async () => {
          again.disabled = true; // one press is enough: it takes a moment to show as running
          const made = await change('/api/sessions', { reopen: past.id });
          if (made) {
            await refresh();
            go(made.id);
          }
        };
        node.append(again);
      }
      return node;
    }) : [el('div', 'none', 'None yet. A Claude session is listed here once it has closed.')]));
  }

  // The starter command: shown to all, changed only with control on. Never overwritten mid-typing.
  if (state.starter) {
    if (document.activeElement !== $('starter-command')) $('starter-command').value = state.starter.command;
    $('starter-run').checked = state.starter.run;
    $('starter-command').disabled = $('starter-run').disabled = !state.typing;
    $('plain').hidden = !state.typing;
    $('starter-note').lastElementChild.textContent = state.typing ? '' : 'Switch control on to change this.';
  }

  $('footnote').textContent = state.typing
    ? `This is ${state.device}. Control is on: you can type, open terminals and end sessions from here.`
    : `This is ${state.device}. View only: to do more from here, switch on “Control from the browser” in Terminate on ${state.host}.`;
}

// A list of meters: a name, a bar, a figure and a few words per row, with a small heading before
// some rows. It is updated in place, so the bars glide and nothing else on Home is redrawn for it.
function meterList(box, rows, headings = {}) {
  const names = JSON.stringify([rows.map((m) => m.name), headings]);
  if (box.dataset.names !== names) { // a different set of rows: build them afresh
    box.dataset.names = names;
    box.replaceChildren(...rows.flatMap((m, i) => {
      const node = el('div', 'meter');
      const track = el('span', 'track');
      track.setAttribute('role', 'meter');
      track.setAttribute('aria-label', m.name);
      track.append(el('span', 'fill'));
      node.append(el('span', 'name', m.name), track, el('b', 'figure'), el('span', 'detail'));
      return headings[i] ? [el('div', 'group', headings[i]), node] : [node];
    }));
  }
  box.querySelectorAll('.meter').forEach((node, i) => {
    const m = rows[i];
    const [, track, figure, detail] = node.children;
    node.className = `meter ${m.level}`;
    node.title = m.more;
    if (m.color !== undefined) node.style.setProperty('--level', PALETTE[Number(m.color)] || '#8b8b96');
    track.setAttribute('aria-valuenow', m.percent);
    track.setAttribute('aria-valuetext', `${m.figure} ${m.detail}`);
    track.firstChild.style.width = `${m.percent}%`;
    figure.textContent = m.figure;
    detail.textContent = m.detail;
  });
}

const SPARK = { width: 120, height: 30, points: 60 }; // keep in step with HISTORY in terminate_stats.py

function renderReadings(computer, usage) {
  $('computer-name').textContent = state.host;
  $('computer-read').textContent = computer.summary;
  // The computer's own meters, then one row per virtual machine under a small heading.
  meterList($('meters'), [...computer.meters, ...computer.machines],
    computer.machines.length ? { [computer.meters.length]: 'Virtual machines' } : {});

  // The newest reading sits at the right edge; the scale is always 0 to 100%.
  const { width, height, points } = SPARK;
  const step = (width - 3) / (points - 1);
  const history = computer.history.length ? computer.history : [0];
  const spots = history.map((v, i) => [width - 3 - (history.length - 1 - i) * step, height - 3 - (v / 100) * (height - 6)]);
  const line = spots.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`).join('');
  const [lastX, lastY] = spots.at(-1);
  $('spark-line').setAttribute('d', line);
  $('spark-area').setAttribute('d', `${line}L${lastX.toFixed(1)} ${height}L${spots[0][0].toFixed(1)} ${height}Z`);
  $('spark-dot').setAttribute('cx', lastX);
  $('spark-dot').setAttribute('cy', lastY);
  $('spark').setAttribute('class', computer.meters[0].level);
  $('spark-title').textContent = `CPU over the last 2 minutes: between ${Math.min(...history)}% and ${Math.max(...history)}%`;

  // What the sessions used today, the hungriest first.
  $('tokens-total').textContent = usage.rows.length ? usage.total : '';
  meterList($('tokens'), usage.rows);
  if (!usage.rows.length && !$('tokens').firstChild) $('tokens').append(el('div', 'none', 'None used yet today.'));

  // Containers, where there are any: the ones in trouble by name, then the busiest.
  const { containers } = computer;
  tile('containers').hidden = !containers;
  if (containers) {
    $('containers-read').textContent = containers.summary;
    $('containers-trouble').replaceChildren(...containers.trouble.map((c) => {
      const node = el('div', 'trouble');
      node.append(el('span', 'dot'), el('span', '', c.name), el('span', '', c.status));
      return node;
    }));
    meterList($('containers'), containers.busiest);
  }
}

// Home's tiles sit in up to three columns, and a drag by the header moves one. Each browser keeps
// its own arrangement: a list of tiles per column. With room for fewer columns, some share one.
const TILES = [['computer', 'activity'], ['sessions', 'history'], ['containers', 'starter']]; // where each tile starts
const SHARED = { 3: [[0], [1], [2]], 2: [[0, 2], [1]], 1: [[0, 1, 2]] };
const tile = (id) => document.querySelector(`[data-tile="${id}"]`);
const columnCount = () => (innerWidth >= 1180 ? 3 : innerWidth >= 760 ? 2 : 1);
let tiles = arrangement(store.get('terminate.tiles', TILES));

function arrangement(saved) {
  // Each known tile once; one that is new since the arrangement was saved takes its starting place.
  const seen = new Set();
  const columns = TILES.map((_, c) => (Array.isArray(saved?.[c]) ? saved[c] : [])
    .filter((id) => TILES.flat().includes(id) && !seen.has(id) && seen.add(id)));
  TILES.forEach((ids, c) => columns[c].push(...ids.filter((id) => !seen.has(id))));
  return columns;
}

function placeTiles() {
  const shared = SHARED[columnCount()];
  $('grid').classList.toggle('one', shared.length === 1);
  [...$('grid').children].forEach((column, i) => {
    column.hidden = i >= shared.length;
    if (!column.hidden) column.append(...shared[i].flatMap((c) => tiles[c]).map(tile));
  });
}

function moveTile(event, node) {
  const grid = $('grid');
  drag(event, node, (ev) => {
    grid.classList.add('moving');
    // Into the column under the pointer (or the nearest), above the first tile whose middle is below it.
    const columns = [...grid.children].filter((column) => !column.hidden);
    const away = (column) => {
      const box = column.getBoundingClientRect();
      return Math.max(box.left - ev.clientX, ev.clientX - box.right, 0);
    };
    const column = columns.reduce((best, other) => (away(other) < away(best) ? other : best));
    const below = [...column.children].find((other) => other !== node && !other.hidden
      && ev.clientY < other.getBoundingClientRect().top + other.offsetHeight / 2);
    if (below && below.previousElementSibling !== node) below.before(node);
    else if (!below && column.lastElementChild !== node) column.append(node);
  }, () => {
    grid.classList.remove('moving');
    // Read the new arrangement back. Tiles stay in their own column of the three; the moved one
    // joins the column of the tile above it, or at the top of a column, of the one below.
    const shared = SHARED[columnCount()];
    const home = {};
    tiles.forEach((ids, c) => ids.forEach((id) => { home[id] = c; }));
    const next = TILES.map(() => []);
    [...grid.children].slice(0, shared.length).forEach((column, i) => {
      const ids = [...column.children].map((child) => child.dataset.tile);
      ids.forEach((id, at) => {
        if (id === node.dataset.tile) home[id] = home[ids[at - 1]] ?? home[ids[at + 1]] ?? shared[i][0];
        next[home[id]].push(id);
      });
    });
    tiles = next;
    store.set('terminate.tiles', tiles);
  });
}

// One pill in the strip: click opens, × closes it in this browser, drag moves it.
function pill(session) {
  const node = el('div', 'pill' + (session.id === current ? ' active' : '') + (session.kind === 'waiting' ? ' waiting' : ''));
  node.style.setProperty('--c', colour(session));
  node.dataset.key = keyOf(session);
  node.title = session.about;
  const open = el('button', 'open', session.text);
  const close = el('button', 'close', '×');
  close.title = 'Close this tab here. The session keeps running.';
  close.setAttribute('aria-label', `Close ${session.text}`);
  node.append(open, close);
  node.addEventListener('click', (event) => {
    if (node.dataset.dragged) return; // the click that ends a drag
    if (event.target === close) closeTab(session);
    else go(session.id);
  });
  node.addEventListener('pointerdown', (event) => movePill(event, node));
  return node;
}

function closeTab(session) {
  closed.add(keyOf(session));
  saveArrangement();
  if (current === session.id) go(null);
  render();
}

// One session on Home: open it, or (with control on) end it after a second, explicit press.
function row(session) {
  const node = el('div', `session ${session.kind}`);
  node.style.setProperty('--c', colour(session));
  if (confirming === session.id) {
    const words = el('span', 'words');
    words.append(el('span', 'name', `End “${session.text}”?`),
      el('span', 'about', 'This stops whatever is running in it. It cannot be undone.'));
    const cancel = el('button', 'quiet', 'Cancel');
    cancel.onclick = () => { confirming = null; render(); };
    const end = el('button', 'danger', 'End session');
    end.onclick = async () => {
      confirming = null;
      if (await change('/api/sessions/end', { id: session.id })) {
        if (current === session.id) go(null);
        await refresh();
      }
      render();
    };
    node.append(el('span', 'dot'), words, cancel, end);
    return node;
  }
  const open = el('button', 'open');
  const words = el('span', 'words');
  words.append(el('span', 'name', session.text), el('span', 'about', session.about));
  open.append(el('span', 'dot'), words);
  if (session.kind === 'waiting') open.append(el('span', 'tag alert', 'needs you'));
  if (isClosed(session)) open.append(el('span', 'tag', 'closed here'));
  open.append(el('span', 'chevron', '›'));
  open.onclick = () => go(session.id);
  node.append(open);
  if (state.typing) {
    const end = el('button', 'end', 'End');
    end.title = 'End this session';
    end.onclick = () => { confirming = session.id; render(); };
    node.append(end);
  }
  return node;
}

// Dragging, for pills and tiles alike. A mouse drags at once; a finger holds first, so a swipe still
// scrolls. onMove places the node while it is held, onDrop keeps where it ended up.
function drag(event, node, onMove, onDrop) {
  if (event.button !== 0 || event.target.classList.contains('close')) return;
  const { clientX: startX, clientY: startY } = event;
  const touch = event.pointerType !== 'mouse';
  let active = false;
  let hold = null;

  const begin = () => {
    active = dragging = true;
    node.classList.add('dragging');
    node.dataset.dragged = '1';
    try { node.setPointerCapture(event.pointerId); } catch { /* the pointer is already gone */ }
  };
  const move = (ev) => {
    if (!active) {
      const moved = Math.hypot(ev.clientX - startX, ev.clientY - startY);
      if (!touch && moved > 6) begin();
      else if (touch && moved > 8) clearTimeout(hold); // a swipe, not a hold
      if (!active) return;
    }
    ev.preventDefault();
    onMove(ev);
  };
  const end = () => {
    clearTimeout(hold);
    window.removeEventListener('pointermove', move);
    window.removeEventListener('pointerup', end);
    window.removeEventListener('pointercancel', end);
    node.removeEventListener('touchmove', still);
    if (!active) return;
    node.classList.remove('dragging');
    dragging = false;
    onDrop();
    setTimeout(() => { delete node.dataset.dragged; drawn = ''; render(); }, 0);
  };
  const still = (ev) => { if (active) ev.preventDefault(); }; // keep the page from scrolling under a held node

  if (touch) hold = setTimeout(begin, 350);
  window.addEventListener('pointermove', move, { passive: false });
  window.addEventListener('pointerup', end);
  window.addEventListener('pointercancel', end);
  node.addEventListener('touchmove', still, { passive: false });
}

function movePill(event, node) {
  const strip = $('tabs');
  drag(event, node, (ev) => {
    for (const other of strip.children) {
      if (other === node) continue;
      const box = other.getBoundingClientRect();
      const middle = box.left + box.width / 2;
      const before = node.compareDocumentPosition(other) & Node.DOCUMENT_POSITION_FOLLOWING;
      if (before && ev.clientX > middle) other.after(node);       // moved right past its neighbour
      else if (!before && ev.clientX < middle) other.before(node); // moved left past it
    }
  }, () => {
    const shown = [...strip.children].map((child) => child.dataset.key);
    order = [...shown, ...order.filter((k) => !shown.includes(k))];
    saveArrangement();
  });
}

// Moving between Home and a session. The address carries the session, so Back and reload work.

function go(id) {
  if (id) {
    const session = sessionById(id);
    if (session && isClosed(session)) { // opening it brings its tab back
      closed.delete(keyOf(session));
      saveArrangement();
    }
  }
  location.hash = id ? `#${encodeURIComponent(id)}` : '';
  if ((id || null) === current) render();
}

function route() {
  const id = decodeURIComponent(location.hash.slice(1)) || null;
  if (id === current) return;
  disconnect();
  current = id;
  confirming = null;
  const session = id && sessionById(id);
  if (session && isClosed(session)) { // reached by its address: bring its tab back
    closed.delete(keyOf(session));
    saveArrangement();
  }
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
    scrollback: 0, // tmux keeps the history; with control on, the wheel scrolls it there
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
  const scheme = location.protocol === 'https:' ? 'wss' : 'ws';
  const ws = new WebSocket(`${scheme}://${location.host}/ws?session=${encodeURIComponent(id)}`);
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
      $('keys').hidden = !(typing && matchMedia('(pointer: coarse)').matches); // a keyboard has these keys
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
      setTimeout(() => { if (current === id) go(null); }, 1500);
    }
    // 'again': the rules changed. The server closes the line and we reconnect below.
  };

  ws.onclose = () => {
    if (socket !== ws || ended) return;
    note('Reconnecting…');
    retryTimer = setTimeout(() => { if (current === id) connect(id); }, 1500);
  };
}

// Control on: the terminal fills the screen and tmux follows, like any other client.
// Watching: the terminal is exactly the window's size, drawn at a normal text size and then scaled as
// a whole so the entire window fits the screen. Nothing scrolls, unless A− / A+ picked a text size.
const BASE_FONT = 13;
let scale = 1;

function layout() {
  if (!term || !size) return;
  const screen = $('screen');
  const box = term.element;
  $('fit').classList.toggle('on', fontChoice === null);
  box.style.transform = '';
  scale = 1;
  if (typing) {
    screen.classList.remove('scroll');
    term.options.fontSize = fontChoice || BASE_FONT;
    fitAddon.fit();
    send({ type: 'resize', cols: term.cols, rows: term.rows }); // also when fit() changed nothing
    return;
  }
  term.resize(size.cols, size.rows);
  screen.classList.toggle('scroll', fontChoice !== null);
  term.options.fontSize = fontChoice || BASE_FONT;
  if (fontChoice !== null) return;
  const drawn = box.querySelector('.xterm-screen');
  if (drawn && drawn.offsetWidth && drawn.offsetHeight) {
    scale = Math.min(screen.clientWidth / drawn.offsetWidth, screen.clientHeight / drawn.offsetHeight, 1.3);
    box.style.transformOrigin = '0 0';
    box.style.transform = `scale(${scale})`;
  }
}

function step(delta) {
  // Start from the size the text appears at now, scaled or not.
  const showing = Math.round((term ? term.options.fontSize : BASE_FONT) * scale);
  fontChoice = Math.max(6, Math.min(24, showing + delta));
  layout();
}

$('smaller').onclick = () => step(-1);
$('larger').onclick = () => step(1);
$('fit').onclick = () => { fontChoice = null; layout(); };
$('home-button').onclick = () => go(null);
$('new').onclick = async () => {
  const made = await change('/api/sessions');
  if (made) {
    await refresh();
    go(made.id);
  }
};
const saveStarter = () => change('/api/starter', { command: $('starter-command').value, run: $('starter-run').checked }).then(refresh);
$('starter-command').onchange = saveStarter; // on Enter, or on leaving the field
$('starter-command').onkeydown = (event) => { if (event.key === 'Enter') event.target.blur(); };
$('starter-run').onchange = saveStarter;
$('plain').onclick = async () => {
  const made = await change('/api/sessions', { plain: true });
  if (made) {
    await refresh();
    go(made.id);
  }
};
$('keys').addEventListener('click', (event) => {
  const key = event.target.closest('button');
  if (key) {
    send({ type: 'input', data: KEYS[key.dataset.send] });
    term.focus();
  }
});

for (const grip of document.querySelectorAll('.grip')) {
  grip.addEventListener('pointerdown', (event) => moveTile(event, grip.closest('.tile')));
}
placeTiles();
window.addEventListener('hashchange', route);
window.addEventListener('resize', () => { layout(); if (!dragging) placeTiles(); });
setInterval(refresh, 3000);
refresh().then(route);
