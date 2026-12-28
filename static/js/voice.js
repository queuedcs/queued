/* Microphone capture, talk controls, and 1:1 lobby voice over WebRTC. */
(function () {
  'use strict';
  const Q = window.Q;
  Q.micStream = null;
  Q.ptt = { active: false, installed: false, capture: false };

  Q.micMode = function () { try { return localStorage.getItem('q-mic-mode') || 'open'; } catch (_) { return 'open'; } };
  Q.pttKey = function () { try { return localStorage.getItem('q-ptt-key') || 'KeyV'; } catch (_) { return 'KeyV'; } };
  Q.keyLabel = function (code) {
    if (!code) return '';
    if (code.indexOf('Key') === 0) return code.slice(3);
    if (code.indexOf('Digit') === 0) return code.slice(5);
    if (code.indexOf('Mouse') === 0) return 'Mouse ' + code.slice(5);
    return code.replace('Arrow', '') || code;
  };
  Q.applyMicMode = function () {
    const open = Q.micMode() === 'open';
    if (Q.micStream) {
      Q.micStream.getAudioTracks().forEach(function (t) { t.enabled = open || Q.ptt.active; });
    }
    document.querySelectorAll('.ptt-indicator').forEach(function (el) {
      el.textContent = open ? 'Open mic' : (Q.ptt.active ? 'Talking' : 'Push to talk (' + Q.keyLabel(Q.pttKey()) + ')');
      el.classList.toggle('on', open || Q.ptt.active);
    });
  };
  Q.micDevice = function () { try { return localStorage.getItem('q-mic-device') || ''; } catch (_) { return ''; } };
  Q.saveVoiceSettings = function () {
    const u = Q.session && Q.session.user;
    if (!u) return;
    Q.post('/api/voice/settings', {
      micMode: Q.micMode(), pttKey: Q.pttKey(), micDevice: Q.micDevice(),
    }).catch(function () {});
  };
  Q.setMicMode = function (mode) {
    try { localStorage.setItem('q-mic-mode', mode === 'push' ? 'push' : 'open'); } catch (_) {}
    Q.ptt.active = false;
    Q.applyMicMode();
    Q.saveVoiceSettings();
  };
  Q.setPttKey = function (code) {
    try { localStorage.setItem('q-ptt-key', code); } catch (_) {}
    Q.applyMicMode();
    Q.saveVoiceSettings();
  };
  Q.setMicDevice = function (id) {
    try { localStorage.setItem('q-mic-device', id || ''); } catch (_) {}
    if (Q.micStream) { Q.micStream.getTracks().forEach(function (t) { t.stop(); }); Q.micStream = null; }
    Q.saveVoiceSettings();
  };
  Q.installPTT = function () {
    if (Q.ptt.installed) return;
    Q.ptt.installed = true;
    const typing = function (e) {
      return e.target && (['INPUT', 'TEXTAREA', 'SELECT'].indexOf(e.target.tagName) >= 0 || e.target.isContentEditable);
    };
    document.addEventListener('keydown', function (e) {
      if (Q.ptt.capture || typing(e) || Q.micMode() !== 'push' || e.code !== Q.pttKey()) return;
      if (!Q.ptt.active) { Q.ptt.active = true; Q.applyMicMode(); }
    });
    document.addEventListener('keyup', function (e) {
      if (Q.micMode() !== 'push' || e.code !== Q.pttKey()) return;
      Q.ptt.active = false;
      Q.applyMicMode();
    });
    // Mouse side buttons (Mouse4/Mouse5). Some browsers still use these for
    // Back/Forward, so the UI warns and recommends mapping them to a key.
    document.addEventListener('mousedown', function (e) {
      if (Q.ptt.capture || Q.micMode() !== 'push' || e.button < 3) return;
      if (typing(e) || 'Mouse' + (e.button + 1) !== Q.pttKey()) return;
      e.preventDefault();
      Q.ptt.active = true;
      Q.applyMicMode();
    }, true);
    document.addEventListener('mouseup', function (e) {
      if (Q.micMode() !== 'push' || e.button < 3) return;
      if ('Mouse' + (e.button + 1) !== Q.pttKey()) return;
      e.preventDefault();
      Q.ptt.active = false;
      Q.applyMicMode();
    }, true);
    document.addEventListener('auxclick', function (e) {
      if (e.button >= 3 && 'Mouse' + (e.button + 1) === Q.pttKey()) e.preventDefault();
    }, true);
    window.addEventListener('blur', function () { Q.ptt.active = false; Q.applyMicMode(); });
    Q.applyMicMode();
  };
  Q.installPTT();

  Q.ensureMic = async function () {
    if (Q.micStream) return true;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return false;
    const dev = Q.micDevice();
    try {
      Q.micStream = await navigator.mediaDevices.getUserMedia(dev ? { audio: { deviceId: { exact: dev } } } : { audio: true });
      Q.applyMicMode();
      return true;
    } catch (e) {
      if (dev) {
        try {
          localStorage.removeItem('q-mic-device');
          Q.micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
          Q.applyMicMode();
          return true;
        } catch (_) {}
      }
      return false;
    }
  };

  if (Q.ready && Q.ready.then) Q.ready.then(function () {
    const u = Q.session && Q.session.user;
    if (u) {
      try {
        if (u.micMode) localStorage.setItem('q-mic-mode', u.micMode);
        if (u.pttKey) localStorage.setItem('q-ptt-key', u.pttKey);
        if (typeof u.micDevice === 'string' && u.micDevice) localStorage.setItem('q-mic-device', u.micDevice);
      } catch (_) {}
    }
    Q.applyMicMode();
  });

  Q.micPrompt = function (done) {
    if (Q.micStream) { done(true); return; }
    const m = Q.openModal('Lobby voice',
      '<p>Allow your microphone so you can talk with your friend in the lobby.</p>' +
      '<p class="tiny muted">You can still queue without it.</p>' +
      '<div style="display:flex;gap:10px;flex-wrap:wrap">' +
      '<button class="btn btn-primary" id="mic-yes">Allow microphone</button>' +
      '<button class="btn btn-ghost" id="mic-no">Not now</button></div>');
    m.el.querySelector('#mic-yes').addEventListener('click', async function () {
      const ok = await Q.ensureMic();
      m.close();
      if (!ok) { Q.toast('Microphone permission was not granted', true); done(false); return; }
      Q.toast('Microphone connected');
      Q.askMicDevice(function () { done(true); });
    });
    m.el.querySelector('#mic-no').addEventListener('click', function () { m.close(); done(false); });
  };

  Q.askMicDevice = function (done) {
    const finish = (function () {
      let settled = false;
      return function (id) { if (settled) return; settled = true; if (done) done(id); };
    })();
    if (Q.micDevice() || !navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) { finish(null); return; }
    navigator.mediaDevices.enumerateDevices().then(function (devs) {
      const mics = devs.filter(function (d) { return d.kind === 'audioinput'; });
      if (mics.length <= 1) { finish(null); return; }
      const modal = Q.openModal('Choose your microphone',
        '<p class="tiny muted">Pick the mic Queued should use. You can change it later in profile customization.</p>' +
        '<div class="field"><label for="pick-mic">Microphone</label><select id="pick-mic">' +
        mics.map(function (d, i) {
          return '<option value="' + Q.esc(d.deviceId) + '">' + Q.esc(d.label || ('Microphone ' + (i + 1))) + '</option>';
        }).join('') + '</select></div>' +
        '<div style="display:flex;gap:10px;flex-wrap:wrap"><button class="btn btn-primary" id="pick-mic-save">Use this microphone</button>' +
        '<button class="btn btn-ghost" id="pick-mic-skip">Skip</button></div>',
        function () { finish(null); });
      modal.el.querySelector('#pick-mic-skip').addEventListener('click', function () { finish(null); modal.close(); });
      modal.el.querySelector('#pick-mic-save').addEventListener('click', async function () {
        const id = modal.el.querySelector('#pick-mic').value;
        Q.setMicDevice(id);
        if (Q.micStream) { Q.micStream.getTracks().forEach(function (t) { t.stop(); }); Q.micStream = null; }
        await Q.ensureMic();
        finish(id);
        modal.close();
      });
    }).catch(function () { finish(null); });
  };

  Q.voice = { pc: null, peer: null, since: 0, poll: null, pending: [] };

  Q.sendVoiceSignal = async function (to, kind, payload) {
    try { await Q.post('/api/voice/signal', { to: to, kind: kind, payload: payload }); } catch (_) {}
  };

  Q.startVoice = async function (peerSid) {
    if (Q.voice.pc) return true;
    if (typeof RTCPeerConnection === 'undefined') return false;
    const ok = await Q.ensureMic();
    if (!ok) return false;
    const pc = new RTCPeerConnection({ iceServers: [{ urls: 'stun:stun.l.google.com:19302' }] });
    Q.micStream.getTracks().forEach(function (t) { pc.addTrack(t, Q.micStream); });
    pc.ontrack = function (e) {
      const au = document.getElementById('remote-audio');
      if (au) { au.srcObject = e.streams[0]; au.play().catch(function () {}); }
    };
    pc.onicecandidate = function (e) {
      if (e.candidate) Q.sendVoiceSignal(peerSid, 'ice', { candidate: e.candidate });
    };
    pc.onconnectionstatechange = function () {
      const el = document.getElementById('voice-status');
      if (el) el.textContent = 'Voice: ' + pc.connectionState;
      if (pc.connectionState === 'failed' || pc.connectionState === 'closed') {
        Q.stopVoice();
      } else if (pc.connectionState === 'disconnected') {
        if (Q.voice.discTimer) clearTimeout(Q.voice.discTimer);
        Q.voice.discTimer = setTimeout(function () {
          if (Q.voice.pc === pc && pc.connectionState === 'disconnected') Q.stopVoice();
        }, 8000);
      } else if (Q.voice.discTimer) {
        clearTimeout(Q.voice.discTimer);
        Q.voice.discTimer = null;
      }
    };
    Q.voice.pc = pc;
    Q.voice.peer = peerSid;
    Q.voice.since = 0;
    Q.voice.pending = [];
    try {
      if (Q.session.user.steamid64 < peerSid) {
        const offer = await pc.createOffer();
        await pc.setLocalDescription(offer);
        Q.sendVoiceSignal(peerSid, 'offer', { sdp: pc.localDescription });
      }
    } catch (_) {
      Q.stopVoice();
      return false;
    }
    Q.voice.poll = setInterval(Q.pollVoice, 1000);
    return true;
  };

  Q.pollVoice = async function () {
    if (!Q.voice.pc || document.visibilityState === 'hidden') return;
    try {
      const d = await Q.get('/api/voice/signals?since=' + Q.voice.since);
      for (const s of (d.signals || [])) {
        Q.voice.since = Math.max(Q.voice.since, s.id);
        await Q.handleVoiceSignal(s);
      }
    } catch (_) {}
  };

  Q.handleVoiceSignal = async function (s) {
    const pc = Q.voice.pc;
    if (!pc) return;
    let p;
    try { p = JSON.parse(s.payload); } catch (_) { return; }
    try {
      if (s.kind === 'offer') {
        await pc.setRemoteDescription(p.sdp);
        for (const c of Q.voice.pending.splice(0)) { try { await pc.addIceCandidate(c); } catch (_) {} }
        const ans = await pc.createAnswer();
        await pc.setLocalDescription(ans);
        Q.sendVoiceSignal(s.from, 'answer', { sdp: pc.localDescription });
      } else if (s.kind === 'answer') {
        await pc.setRemoteDescription(p.sdp);
        for (const c of Q.voice.pending.splice(0)) { try { await pc.addIceCandidate(c); } catch (_) {} }
      } else if (s.kind === 'ice') {
        if (pc.remoteDescription) { try { await pc.addIceCandidate(p.candidate); } catch (_) {} }
        else Q.voice.pending.push(p.candidate);
      }
    } catch (_) {}
  };

  Q.stopVoice = function () {
    if (Q.voice.poll) clearInterval(Q.voice.poll);
    Q.voice.poll = null;
    if (Q.voice.discTimer) clearTimeout(Q.voice.discTimer);
    Q.voice.discTimer = null;
    if (Q.voice.pc) { try { Q.voice.pc.close(); } catch (_) {} }
    Q.voice.pc = null;
    Q.voice.peer = null;
    Q.voice.since = 0;
    Q.voice.pending = [];
    if (Q.micStream) {
      Q.micStream.getTracks().forEach(function (t) { t.stop(); });
      Q.micStream = null;
    }
    Q.applyMicMode();
    const au = document.getElementById('remote-audio');
    if (au) au.srcObject = null;
    const st = document.getElementById('voice-status');
    if (st) st.textContent = '';
  };

  Q.micLevel = function (el) {
    if (!Q.micStream || !el) return null;
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      const ctx = new Ctx();
      const src = ctx.createMediaStreamSource(Q.micStream);
      const an = ctx.createAnalyser();
      an.fftSize = 512;
      src.connect(an);
      const buf = new Uint8Array(an.frequencyBinCount);
      let raf = 0;
      const loop = function () {
        an.getByteTimeDomainData(buf);
        let sum = 0;
        for (let i = 0; i < buf.length; i++) { const d = (buf[i] - 128) / 128; sum += d * d; }
        const rms = Math.sqrt(sum / buf.length);
        el.style.width = Math.min(100, Math.round(rms * 320)) + '%';
        raf = requestAnimationFrame(loop);
      };
      loop();
      return { stop: function () { cancelAnimationFrame(raf); try { ctx.close(); } catch (_) {} } };
    } catch (_) { return null; }
  };
})();
