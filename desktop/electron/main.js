const path = require('path');
const { app, BrowserWindow, Menu, session, shell } = require('electron');

const APP_URL = 'https://www.queuedcs.com';
const SITE_ORIGINS = ['https://queuedcs.com', 'https://www.queuedcs.com'];
const NAV_HOSTS = ['queuedcs.com', 'steamcommunity.com', 'checkout.stripe.com', 'buy.stripe.com', 'discord.com', 'discordapp.com'];
let win = null;

function originOf(wc) {
  try { return new URL(wc.getURL()).origin; } catch (_) { return ''; }
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (win) {
      if (win.isMinimized()) win.restore();
      win.focus();
    }
  });

  app.setAppUserModelId('com.queuedcs.client');
  app.whenReady().then(() => {
    Menu.setApplicationMenu(null);
    session.defaultSession.setPermissionRequestHandler((wc, permission, callback) => {
      const trusted = SITE_ORIGINS.includes(originOf(wc));
      callback(trusted && ['media', 'notifications', 'clipboard-read'].includes(permission));
    });
    win = new BrowserWindow({
      width: 1280,
      height: 800,
      minWidth: 900,
      minHeight: 600,
      autoHideMenuBar: true,
      icon: path.join(__dirname, 'build', 'icon.ico'),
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
    win.webContents.on('will-navigate', (e, url) => {
      let host = '';
      try { host = new URL(url).hostname; } catch (_) { e.preventDefault(); return; }
      const allowed = NAV_HOSTS.some(h => host === h || host.endsWith('.' + h));
      if (!allowed) {
        e.preventDefault();
        if (url.startsWith('https://')) shell.openExternal(url);
      }
    });
  });

  // Closing the window quits completely. There is deliberately no tray,
  // no background mode and no launch-at-login setting.
  app.on('window-all-closed', () => app.quit());
}
