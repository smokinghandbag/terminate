const { app, BrowserWindow, Menu, ipcMain } = require('electron');
const os = require('node:os');
const path = require('node:path');
const pty = require('node-pty');
// TERMINATE_SOCKET=default shows the sessions of your everyday tmux server as tabs.
// Those sessions are shared, so closing a tab only detaches from them.
const socket = process.env.TERMINATE_SOCKET || 'terminate';
const shared = socket !== 'terminate';
const tmux = require('./tmux')(socket);

const isMac = process.platform === 'darwin';
const ptys = new Map(); // tmux session id -> PTY running `tmux attach`
let win = null;

const send = (...args) => {
  if (win && !win.webContents.isDestroyed()) win.webContents.send(...args);
};

function createWindow() {
  win = new BrowserWindow({
    width: 1000,
    height: 640,
    backgroundColor: '#1b1b1f',
    titleBarStyle: isMac ? 'hiddenInset' : 'default',
    autoHideMenuBar: true,
    webPreferences: { preload: path.join(__dirname, 'preload.js') },
  });
  win.loadFile(path.join(__dirname, 'index.html'));
  win.on('closed', () => {
    win = null;
    // Killing a PTY only detaches its tmux client. The sessions keep running.
    for (const p of ptys.values()) p.kill();
    ptys.clear();
  });
}

function buildMenu() {
  // On Linux plain Ctrl+T, W, C and V belong to the shell, so those shortcuts add Shift.
  const mod = isMac ? 'Cmd' : 'Ctrl+Shift';
  const command = (name, arg) => () => send('command', name, arg);

  Menu.setApplicationMenu(Menu.buildFromTemplate([
    ...(isMac ? [{ role: 'appMenu' }] : []),
    {
      label: 'Shell',
      submenu: [
        { label: 'New Tab', accelerator: `${mod}+T`, click: command('new') },
        { label: 'Close Tab', accelerator: `${mod}+W`, click: command('close') },
        ...(isMac ? [] : [{ type: 'separator' }, { role: 'quit', accelerator: 'Ctrl+Shift+Q' }]),
      ],
    },
    {
      label: 'Edit',
      submenu: [
        { role: 'copy', accelerator: `${mod}+C` },
        { role: 'paste', accelerator: `${mod}+V` },
      ],
    },
    {
      label: 'View',
      submenu: [
        { role: 'zoomIn', accelerator: 'CmdOrCtrl+=' },
        { role: 'zoomOut' },
        { role: 'resetZoom' },
        { type: 'separator' },
        { role: 'togglefullscreen' },
      ],
    },
    {
      label: 'Tabs',
      submenu: [
        { label: 'Next Tab', accelerator: 'Ctrl+Tab', click: command('next') },
        { label: 'Previous Tab', accelerator: 'Ctrl+Shift+Tab', click: command('prev') },
        { type: 'separator' },
        ...Array.from({ length: 8 }, (_, i) => (
          { label: `Tab ${i + 1}`, accelerator: `CmdOrCtrl+${i + 1}`, click: command('goto', i) }
        )),
        { label: 'Last Tab', accelerator: 'CmdOrCtrl+9', click: command('goto', -1) },
      ],
    },
  ]));
}

ipcMain.handle('sessions', () => (tmux.bin ? tmux.sessions() : null));
ipcMain.handle('create', () => tmux.create());
// A session that is already gone has nothing to kill; its tab closes when the PTY exits.
// Closing a tab kills its session on the private server, and on a shared server ends only this app's
// client (killing the PTY detaches). Either way the tab goes when the PTY exits.
ipcMain.handle('close', (_event, id) => (shared ? ptys.get(id)?.kill() : tmux.kill(id).catch(() => {})));

ipcMain.on('attach', (_event, id, cols, rows) => {
  const p = pty.spawn(tmux.bin, tmux.attachArgs(id), {
    name: 'xterm-256color', cols, rows, cwd: os.homedir(), env: tmux.env,
  });
  ptys.set(id, p);
  p.onData((data) => send('data', id, data));
  p.onExit(() => {
    ptys.delete(id);
    send('exit', id);
  });
});
ipcMain.on('write', (_event, id, data) => ptys.get(id)?.write(data));
ipcMain.on('resize', (_event, id, cols, rows) => ptys.get(id)?.resize(cols, rows));

app.whenReady().then(() => {
  buildMenu();
  createWindow();
  // Tab titles: once a second, ask tmux what each session is running and where.
  if (tmux.bin) {
    setInterval(async () => {
      if (win && !win.isMinimized()) send('titles', await tmux.sessions());
    }, 1000);
  }
});
app.on('window-all-closed', () => app.quit());
