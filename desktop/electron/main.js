const path = require('path');
const { app, BrowserWindow, Menu, ipcMain, net, session, shell } = require('electron');

const APP_URL = 'https://www.queuedcs.com';
app.userAgentFallback = app.userAgentFallback + ' QueuedClient/1.0';
const SITE_ORIGINS = ['https://queuedcs.com', 'https://www.queuedcs.com'];
const NAV_HOSTS = [
  'queuedcs.com', 'steamcommunity.com', 'steampowered.com', 'checkout.stripe.com',
  'buy.stripe.com', 'discord.com', 'discordapp.com', 'accounts.google.com',
  'login.microsoftonline.com', 'login.live.com',
];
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
  app.whenReady().then(async () => {
    Menu.setApplicationMenu(null);
    try { await session.defaultSession.clearCache(); } catch (_) {}
    // The signed q_client marker is issued only by /api/client/token after approval.
    ipcMain.handle('queued:browser-login', async () => {
      const dev = await net.fetch(APP_URL + '/api/client/device', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: '{}',
      });
      if (!dev.ok) throw new Error('Could not start browser sign-in');
      const d = await dev.json();
      await shell.openExternal(d.verifyUrl);
      const deadline = Date.now() + (d.expiresIn || 600) * 1000;
      while (Date.now() < deadline) {
        await new Promise((r) => setTimeout(r, (d.interval || 2) * 1000));
        const r = await net.fetch(APP_URL + '/api/client/token', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ deviceCode: d.deviceCode, clientSecret: d.clientSecret }),
        });
        const t = await r.json();
        if (t.status === 'approved' && t.token) {
          const exp = Math.floor((t.expiresAt || (Math.floor(Date.now() / 1000) + 90 * 86400)));
          await session.defaultSession.cookies.set({
            url: APP_URL,
            name: 'q_session',
            value: t.token,
            path: '/',
            secure: true,
            httpOnly: true,
            sameSite: 'lax',
            expirationDate: exp,
          });
          await session.defaultSession.cookies.set({
            url: APP_URL,
            name: 'q_client',
            value: t.clientMarker,
            path: '/',
            secure: true,
            httpOnly: true,
            sameSite: 'lax',
            expirationDate: exp,
          });
          if (win) win.loadURL(APP_URL);
          return { ok: true };
        }
        if (['expired', 'used', 'invalid'].includes(t.status)) throw new Error(t.status);
      }
      throw new Error('timeout');
    });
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
        preload: path.join(__dirname, 'preload.js'),
      },
    });
    win.loadURL(APP_URL + '?client=1');
    win.webContents.setWindowOpenHandler(({ url }) => {
      if (url.startsWith('https://')) shell.openExternal(url);
      return { action: 'deny' };
    });
    const checkNav = (e, url) => {
      if (url.startsWith('steam://')) {
        e.preventDefault();
        shell.openExternal(url);
        return;
      }
      let host = '';
      try { host = new URL(url).hostname; } catch (_) { e.preventDefault(); return; }
      const allowed = NAV_HOSTS.some(h => host === h || host.endsWith('.' + h));
      if (!allowed) {
        e.preventDefault();
        if (url.startsWith('https://')) shell.openExternal(url);
      }
    };
    win.webContents.on('will-navigate', checkNav);
    win.webContents.on('will-redirect', checkNav);
  });

  // Closing the window quits completely. There is deliberately no tray,
  // no background mode and no launch-at-login setting.
  app.on('window-all-closed', () => app.quit());
}
