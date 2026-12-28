(function () {
  'use strict';
  const Q = window.Q;

  async function init() {
    await Q.ready;
    let storedClient = false;
    try { storedClient = sessionStorage.getItem('q_client') === '1'; } catch (_) {}
    const inClient = storedClient || !!window.queuedClient || /Electron|QueuedClient/i.test(navigator.userAgent) ||
      document.cookie.indexOf('q_client=1') >= 0 || new URLSearchParams(location.search).get('app') === '1';
    if (inClient) {
      document.querySelectorAll('.download-only').forEach(function (el) { el.hidden = true; });
      const st = document.getElementById('client-state');
      if (st) st.textContent = 'You are running the Queued client.';
    } else {
      const dl = document.getElementById('client-download');
      const u = Q.session.user;
      if (dl && !u) {
        dl.outerHTML = '<a class="btn btn-primary" href="/signin?next=%2Fclient">Sign in to download</a>';
      } else if (dl && !u.canMatchmake) {
        dl.outerHTML = '<a class="btn btn-primary" href="/lobby">Enter a referral code to download</a>';
      } else if (dl && !u.clientInviteOk) {
        dl.outerHTML = '<span class="pill pill-muted">Ask a client member for a referral</span>';
      }
    }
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

    if (!inClient) {
      Q.get('/api/client/info').then(function (d) {
        const el = document.getElementById('client-hash');
        if (el) el.textContent = 'SHA-256: ' + d.sha256 + ' · ' + Math.round(d.size / 1048576) + ' MB';
      }).catch(function () {});
    }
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
    const deviceSel = document.getElementById('mic-device');
    const fillDevices = async function () {
      if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) return;
      try {
        const devs = (await navigator.mediaDevices.enumerateDevices()).filter(function (d) { return d.kind === 'audioinput'; });
        const cur = Q.micDevice();
        deviceSel.innerHTML = '<option value="">Default</option>' + devs.map(function (d) {
          return '<option value="' + Q.esc(d.deviceId) + '"' + (d.deviceId === cur ? ' selected' : '') + '>' +
            Q.esc(d.label || 'Microphone') + '</option>';
        }).join('');
      } catch (_) {}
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
  }
  init();
})();
