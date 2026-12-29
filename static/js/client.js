(function () {
  'use strict';
  const Q = window.Q;

  function browserKind() {
    const ua = navigator.userAgent || '';
    if (/Edg\//.test(ua)) return 'edge';
    if (/Firefox\//.test(ua)) return 'firefox';
    if (/Chrome\//.test(ua) && !/OPR\//.test(ua)) return 'chrome';
    if (/Safari\//.test(ua)) return 'safari';
    return 'other';
  }

  async function init() {
    await Q.ready;
    const standalone = window.matchMedia('(display-mode: standalone)').matches || navigator.standalone;
    const appWindow = new URLSearchParams(location.search).get('app') === '1' || standalone ||
      document.body.classList.contains('app-window');
    const browser = browserKind();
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
    const clientState = document.getElementById('client-state');
    const browserNote = document.getElementById('browser-note');
    let installPrompt = null;
    const setInstallUi = function () {
      if (appWindow) {
        document.querySelectorAll('.download-only').forEach(function (el) { el.hidden = true; });
        if (clientState) clientState.textContent = standalone ? 'Running as an installed app.' : 'Running in the app window.';
        return;
      }
      if (browserNote) {
        browserNote.textContent = browser === 'firefox'
          ? 'Firefox has no installable web-app prompt — use Open app window or a launcher.'
          : browser === 'safari'
            ? 'Safari: Share → Add to Home Screen installs the app.'
            : browser === 'chrome' || browser === 'edge'
              ? 'Chrome / Edge: install for a taskbar icon, or use Open app window.'
              : 'Open app window works in every modern browser. Install as an app in Chrome or Edge.';
      }
      if (installBtn) {
        installBtn.hidden = browser === 'firefox';
        installBtn.textContent = browser === 'safari' ? 'Add to Home Screen' : 'Install app';
        installBtn.title = browser === 'chrome' || browser === 'edge'
          ? 'Install Queued as a standalone app' : 'Install or add Queued to your home screen';
      }
      if (clientState) clientState.textContent = 'Open app window launches Queued in its own clean window with no tabs. Your session and settings stay signed in.';
    };
    setInstallUi();
    window.addEventListener('beforeinstallprompt', function (e) {
      e.preventDefault();
      installPrompt = e;
      if (installMsg) installMsg.textContent = '';
    });
    window.addEventListener('appinstalled', function () {
      if (installBtn) installBtn.hidden = true;
      if (installMsg) installMsg.textContent = 'Installed. Open Queued from your taskbar, Start menu or home screen.';
      if (clientState) clientState.textContent = 'Running as an installed app.';
    });
    document.getElementById('open-window').addEventListener('click', function () { Q.openAppWindow(); });
    installBtn.addEventListener('click', async function () {
      if (installPrompt) {
        installPrompt.prompt();
        let choice = null;
        try { choice = await installPrompt.userChoice; } catch (_) {}
        installPrompt = null;
        if (installMsg) installMsg.textContent = choice && choice.outcome === 'accepted' ? 'Installed.' : 'Install not accepted.';
        return;
      }
      if (installMsg) {
        installMsg.textContent = browser === 'safari'
          ? 'Tap Share, then Add to Home Screen.'
          : browser === 'chrome' || browser === 'edge'
            ? 'Use the install icon in the address bar, or the browser menu → Install Queued / Apps → Install this site as an app.'
            : 'Use your browser menu → Install app or Add to Home Screen.';
      }
    });

    let meter = null;
    const status = document.getElementById('mic-status');
    const level = document.getElementById('mic-level');
    const deviceSel = document.getElementById('mic-device');
    const outputSel = document.getElementById('audio-output');
    const outputNote = document.getElementById('output-note');
    const fillDevices = async function () {
      await Q.refreshAudioDevices();
      if (outputNote) {
        outputNote.textContent = Q.supportsAudioOutput()
          ? 'Choose where you hear your teammates. Default uses your system audio output.'
          : 'This browser uses the system audio output; headset selection is not supported here.';
      }
    };
    deviceSel.addEventListener('change', async function () {
      Q.setMicDevice(deviceSel.value);
      if (Q.micStream) {
        if (meter) { meter.stop(); meter = null; }
        const ok = await Q.ensureMic();
        if (ok) meter = Q.micLevel(level);
        status.textContent = ok ? 'Microphone switched.' : 'Could not open that microphone.';
        await fillDevices();
      }
    });
    if (outputSel) outputSel.addEventListener('change', function () {
      Q.setAudioOutput(outputSel.value);
      if (outputNote) outputNote.textContent = outputSel.value
        ? 'Headset / speakers selected. Teammates and lobby voice will play there.'
        : 'Using the system default audio output.';
    });
    document.getElementById('mic-record').addEventListener('click', async function () {
      if (!Q.micStream) {
        const ok = await Q.ensureMic();
        if (!ok) { status.textContent = 'Microphone permission was not granted.'; return; }
      }
      if (!window.MediaRecorder) { status.textContent = 'Recording is not supported in this browser.'; return; }
      const chunks = [];
      const rec = new MediaRecorder(Q.micStream);
      rec.ondataavailable = function (e) { if (e.data && e.data.size) chunks.push(e.data); };
      rec.onstop = function () {
        const blob = new Blob(chunks, { type: (chunks[0] && chunks[0].type) || 'audio/webm' });
        const au = document.getElementById('mic-playback');
        au.src = URL.createObjectURL(blob);
        au.style.display = 'block';
        Q.applyAudioOutput(au);
        au.play().catch(function () {});
        status.textContent = 'Recorded. Press play to hear it.';
      };
      rec.start();
      status.textContent = 'Recording 3 seconds…';
      setTimeout(function () { try { rec.stop(); } catch (_) {} }, 3000);
    });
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
      if (meter) { meter.stop(); meter = null; }
      await Q.askMicDevice();
      if (!meter) meter = Q.micLevel(level);
      await fillDevices();
    });
    document.getElementById('mic-stop').addEventListener('click', function () {
      if (meter) { meter.stop(); meter = null; }
      if (Q.micStream) { Q.micStream.getTracks().forEach(function (t) { t.stop(); }); Q.micStream = null; }
      level.style.width = '0%';
      status.textContent = 'Microphone off.';
    });
    await fillDevices();
  }
  init();
})();
