(function () {
  'use strict';
  const Q = window.Q;

  async function init() {
    await Q.ready;
    const themeButtons = function () {
      const cur = document.documentElement.getAttribute('data-theme');
      document.querySelectorAll('[data-theme-pick]').forEach(function (b) {
        b.classList.toggle('active', b.dataset.themePick === cur);
        b.classList.toggle('btn-primary', b.dataset.themePick === cur);
      });
    };
    document.querySelectorAll('[data-theme-pick]').forEach(function (b) {
      b.addEventListener('click', function () { Q.applyTheme(b.dataset.themePick); themeButtons(); });
    });
    themeButtons();

    const installBtn = document.getElementById('install-btn');
    const installMsg = document.getElementById('install-msg');
    const standalone = window.matchMedia('(display-mode: standalone)').matches || navigator.standalone;
    if (standalone) {
      installBtn.hidden = true;
      installMsg.textContent = 'Running as an installed app.';
    }
    window.addEventListener('beforeinstallprompt', function (e) {
      e.preventDefault();
      window.__installPrompt = e;
    });
    document.getElementById('open-window').addEventListener('click', function () {
      window.open('/client?app=1', 'queued-client', 'width=1280,height=820');
    });
    installBtn.addEventListener('click', async function () {
      if (window.__installPrompt) {
        window.__installPrompt.prompt();
        try { await window.__installPrompt.userChoice; } catch (_) {}
        window.__installPrompt = null;
      } else {
        installMsg.textContent = 'Use your browser menu and choose "Install app" or "Add to Home Screen".';
      }
    });

    let meter = null;
    const status = document.getElementById('mic-status');
    const level = document.getElementById('mic-level');
    const modeBox = document.getElementById('mic-mode');
    const keyBtn = document.getElementById('ptt-key');
    const paintVoice = function () {
      const mode = Q.micMode();
      modeBox.querySelectorAll('[data-mode]').forEach(function (b) {
        b.classList.toggle('active', b.dataset.mode === mode);
      });
      keyBtn.textContent = Q.keyLabel(Q.pttKey());
      const note = document.getElementById('ptt-note');
      if (note) note.textContent = Q.pttKey().indexOf('Mouse') === 0
        ? 'If your browser uses this button for Back, map it to a keyboard key in your mouse software and set that key here.'
        : '';
    };
    modeBox.querySelectorAll('[data-mode]').forEach(function (b) {
      b.addEventListener('click', function () { Q.setMicMode(b.dataset.mode); paintVoice(); });
    });
    keyBtn.addEventListener('click', function () {
      Q.ptt.capture = true;
      keyBtn.textContent = 'Press a key or mouse button…';
      const done = function (code) {
        Q.setPttKey(code);
        Q.ptt.capture = false;
        keyBtn.textContent = Q.keyLabel(code);
        document.removeEventListener('keydown', onKey, true);
        document.removeEventListener('mousedown', onMouse, true);
        paintVoice();
      };
      const onKey = function (e) { e.preventDefault(); done(e.code); };
      const onMouse = function (e) { e.preventDefault(); e.stopPropagation(); done('Mouse' + (e.button + 1)); };
      document.addEventListener('keydown', onKey, true);
      document.addEventListener('mousedown', onMouse, true);
    });
    paintVoice();
    document.getElementById('mic-enable').addEventListener('click', async function () {
      const ok = await Q.ensureMic();
      if (!ok) { status.textContent = 'Microphone permission was not granted.'; return; }
      status.textContent = 'Microphone connected. Speak to see the level.';
      if (!meter) meter = Q.micLevel(level);
    });
    document.getElementById('mic-stop').addEventListener('click', function () {
      if (meter) { meter.stop(); meter = null; }
      if (Q.micStream) { Q.micStream.getTracks().forEach(function (t) { t.stop(); }); Q.micStream = null; }
      level.style.width = '0%';
      status.textContent = 'Microphone off.';
    });
  }
  init();
})();
