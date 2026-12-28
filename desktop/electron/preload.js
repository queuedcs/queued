const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('queuedClient', {
  browserLogin: () => ipcRenderer.invoke('queued:browser-login'),
});
