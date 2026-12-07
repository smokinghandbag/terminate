const { contextBridge, ipcRenderer } = require('electron');

const on = (channel) => (fn) => ipcRenderer.on(channel, (_event, ...args) => fn(...args));

contextBridge.exposeInMainWorld('api', {
  platform: process.platform,
  sessions: () => ipcRenderer.invoke('sessions'),
  create: () => ipcRenderer.invoke('create'),
  close: (id) => ipcRenderer.invoke('close', id),
  attach: (id, cols, rows) => ipcRenderer.send('attach', id, cols, rows),
  write: (id, data) => ipcRenderer.send('write', id, data),
  resize: (id, cols, rows) => ipcRenderer.send('resize', id, cols, rows),
  onData: on('data'),
  onExit: on('exit'),
  onTitles: on('titles'),
  onCommand: on('command'),
});
