const { contextBridge } = require('electron');

// Static renderer marker only. Client sign-in runs through the signed web
// handshake, so no IPC surface is exposed to the page.
contextBridge.exposeInMainWorld('queuedClient', Object.freeze({ isQueuedClient: true }));
