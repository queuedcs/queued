const { app, BrowserWindow, Menu, session, shell } = require('electron');

const APP_URL = 'https://www.queuedcs.com';
let win = null;

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (win) {
      if (win.isMinimized()) win.restore();
      win.focus();
    }
  });

  app.whenReady().then(() => {
    Menu.setApplicationMenu(null);
    session.defaultSession.setPermissionRequestHandler((wc, permission, callback) => {
      callback(['media', 'notifications', 'clipboard-read'].includes(permission));
    });
    win = new BrowserWindow({
      width: 1280,
      height: 800,
      minWidth: 900,
      minHeight: 600,
      autoHideMenuBar: true,
      backgroundColor: '#101722',
      webPreferences: {
        contextIsolation: true,
        nodeIntegration: false,
        sandbox: true,
      },
    });
    win.loadURL(APP_URL);
    win.webContents.setWindowOpenHandler(({ url }) => {
      if (url.startsWith('https://')) shell.openExternal(url);
      return { action: 'deny' };
    });
  });

  // Closing the window quits completely. There is deliberately no tray,
  // no background mode and no launch-at-login setting.
  app.on('window-all-closed', () => app.quit());
}
