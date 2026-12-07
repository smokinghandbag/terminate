const tabsEl = document.getElementById('tabs');
const panesEl = document.getElementById('panes');
const newEl = document.getElementById('new');

const tabs = []; // { id, term, fit, tabEl, titleEl, paneEl }, in strip order
let active = null;

function select(tab) {
  active = tab;
  for (const t of tabs) {
    t.tabEl.classList.toggle('active', t === tab);
    t.paneEl.classList.toggle('active', t === tab);
  }
  tab.fit.fit();
  tab.term.focus();
}

function setTitle(tab, title) {
  tab.titleEl.textContent = tab.tabEl.title = title;
}

function addTab(id, title = 'New tab') {
  const term = new Terminal({
    fontFamily: 'Menlo, "DejaVu Sans Mono", monospace',
    fontSize: 13,
    scrollback: 0, // tmux keeps the history
    macOptionClickForcesSelection: true,
    theme: { background: '#1b1b1f', foreground: '#d7d7de' },
  });
  const fit = new FitAddon.FitAddon();
  term.loadAddon(fit);
  // tmux hands copied text to the terminal as OSC 52, "<target>;<base64>". Put it on the system clipboard.
  term.parser.registerOscHandler(52, (data) => {
    try {
      const bytes = Uint8Array.fromBase64(data.slice(data.indexOf(';') + 1));
      navigator.clipboard.writeText(new TextDecoder().decode(bytes));
    } catch {} // a clipboard query ("?") or malformed data: nothing to copy
    return true;
  });

  const paneEl = document.createElement('div');
  paneEl.className = 'pane';
  panesEl.append(paneEl);

  const titleEl = document.createElement('span');
  titleEl.className = 'title';
  const closeEl = document.createElement('button');
  closeEl.className = 'close';
  closeEl.textContent = '×';
  closeEl.title = 'Close tab';
  const tabEl = document.createElement('div');
  tabEl.className = 'tab';
  tabEl.append(titleEl, closeEl);
  tabsEl.append(tabEl);

  const tab = { id, term, fit, tabEl, titleEl, paneEl };
  tabs.push(tab);
  setTitle(tab, title);

  // Closing only asks the main process to close the session. The tab goes when its PTY exits (see removeTab).
  tabEl.onclick = () => select(tab);
  tabEl.onauxclick = (event) => { if (event.button === 1) api.close(id); };
  closeEl.onclick = (event) => { event.stopPropagation(); api.close(id); };

  term.open(paneEl);
  term.onData((data) => api.write(id, data));
  term.onResize(({ cols, rows }) => api.resize(id, cols, rows));

  select(tab); // fits, so the size is real before tmux attaches
  api.attach(id, term.cols, term.rows);
}

function removeTab(id) {
  const index = tabs.findIndex((tab) => tab.id === id);
  if (index < 0) return;
  const [tab] = tabs.splice(index, 1);
  tab.term.dispose();
  tab.tabEl.remove();
  tab.paneEl.remove();
  if (!tabs.length) window.close();
  else if (tab === active) select(tabs[Math.min(index, tabs.length - 1)]);
}

const step = (delta) => select(tabs[(tabs.indexOf(active) + delta + tabs.length) % tabs.length]);

const commands = {
  new: async () => addTab(await api.create()),
  close: () => api.close(active.id),
  next: () => step(1),
  prev: () => step(-1),
  goto: (index) => { const tab = tabs.at(index); if (tab) select(tab); },
};

async function start() {
  document.body.classList.add(api.platform);

  const sessions = await api.sessions();
  if (!sessions) {
    const install = api.platform === 'darwin' ? 'brew install tmux' : 'sudo apt install tmux';
    newEl.remove();
    panesEl.innerHTML = `<p class="missing">tmux was not found. Install it, then reopen Terminate.<br><code>${install}</code></p>`;
    return;
  }
  if (!sessions.length) sessions.push({ id: await api.create() });
  for (const { id, title } of sessions) addTab(id, title);

  // Wired up only now, so `active` is always a tab in the handlers below.
  api.onData((id, data) => tabs.find((tab) => tab.id === id)?.term.write(data));
  api.onExit(removeTab);
  api.onTitles((current) => {
    for (const { id, title } of current) {
      const tab = tabs.find((t) => t.id === id);
      if (tab) setTitle(tab, title);
    }
  });
  api.onCommand((name, arg) => commands[name](arg));
  newEl.onclick = commands.new;
  new ResizeObserver(() => active.fit.fit()).observe(panesEl);
  window.addEventListener('focus', () => active.term.focus());
}

start();
