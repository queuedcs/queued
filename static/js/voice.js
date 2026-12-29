/* Microphone capture, headset/output routing, talk controls, and friend/team voice over WebRTC. */
(function () {
  'use strict';
  const Q = window.Q;
  Q.micStream = null;
  Q.ptt = { active: false, installed: false, capture: false };
  Q.mutedPlayers = {};
  let voiceSaveTimer = null;
  let micPending = null;

  function clampVolume(v) {
    const n = Number(v);
    if (!isFinite(n)) return 100;
    return Math.max(0, Math.min(200, Math.round(n)));
  }
  function storedVolume(key) {
    try {
      const raw = localStorage.getItem(key);
      if (raw === null || raw === '') return 100;
      return clampVolume(raw);
    } catch (_) { return 100; }
  }

  Q.micMode = function () { try { return localStorage.getItem('q-mic-mode') || 'open'; } catch (_) { return 'open'; } };
  Q.pttKey = function () { try { return localStorage.getItem('q-ptt-key') || 'KeyV'; } catch (_) { return 'KeyV'; } };
  Q.micDevice = function () { try { return localStorage.getItem('q-mic-device') || ''; } catch (_) { return ''; } };
  Q.audioOutput = function () { try { return localStorage.getItem('q-audio-output') || ''; } catch (_) { return ''; } };
  Q.micVolume = function () { return storedVolume('q-mic-volume'); };
  Q.outputVolume = function () { return storedVolume('q-output-volume'); };
  Q.supportsAudioOutput = function () {
    return !!(window.HTMLMediaElement && window.HTMLMediaElement.prototype && window.HTMLMediaElement.prototype.setSinkId);
  };
  Q.keyLabel = function (code) {
    if (!code) return '';
    if (code.indexOf('Key') === 0) return code.slice(3);
    if (code.indexOf('Digit') === 0) return code.slice(5);
    if (code.indexOf('Mouse') === 0) return 'Mouse ' + code.slice(5);
    return code.replace('Arrow', '') || code;
  };
  Q.applyMicMode = function () {
    const open = Q.micMode() === 'open';
    const on = open || Q.ptt.active;
    if (Q.micStream) {
      Q.micStream.getAudioTracks().forEach(function (t) { t.enabled = on; });
    }
    if (Q.voice && Q.voice.outTrack) {
      try { Q.voice.outTrack.enabled = on; } catch (_) {}
    }
    document.querySelectorAll('.ptt-indicator').forEach(function (el) {
      el.textContent = open ? 'Open mic' : (Q.ptt.active ? 'Talking' : 'Push to talk (' + Q.keyLabel(Q.pttKey()) + ')');
      el.classList.toggle('on', on);
    });
  };
  Q.saveVoiceSettings = function () {
    if (voiceSaveTimer) { clearTimeout(voiceSaveTimer); voiceSaveTimer = null; }
    const u = Q.session && Q.session.user;
    if (!u) return Promise.resolve({ skipped: true });
    const p = Q.post('/api/voice/settings', {
      micMode: Q.micMode(), pttKey: Q.pttKey(), micDevice: Q.micDevice(), audioOutput: Q.audioOutput(),
      micVolume: Q.micVolume(), outputVolume: Q.outputVolume(),
    });
    p.catch(function () {});
    return p;
  };
  function scheduleVoiceSave() {
    if (voiceSaveTimer) clearTimeout(voiceSaveTimer);
    voiceSaveTimer = setTimeout(function () { voiceSaveTimer = null; Q.saveVoiceSettings(); }, 250);
  }
  Q.setMicMode = function (mode, opts) {
    try { localStorage.setItem('q-mic-mode', mode === 'push' ? 'push' : 'open'); } catch (_) {}
    Q.ptt.active = false;
    Q.applyMicMode();
    if (!opts || opts.persist !== false) Q.saveVoiceSettings();
  };
  Q.setPttKey = function (code, opts) {
    try { localStorage.setItem('q-ptt-key', code); } catch (_) {}
    Q.applyMicMode();
    if (!opts || opts.persist !== false) Q.saveVoiceSettings();
  };
  Q.setMicDevice = function (id, opts) {
    try { localStorage.setItem('q-mic-device', id || ''); } catch (_) {}
    if (Q.voiceActive && Q.voiceActive()) Q.stopVoice();
    if (Q.micStream) { Q.micStream.getTracks().forEach(function (t) { t.stop(); }); Q.micStream = null; }
    closeLocalAnalyser();
    if (!opts || opts.persist !== false) Q.saveVoiceSettings();
  };
  Q.setMicVolume = function (value, opts) {
    const v = clampVolume(value);
    try { localStorage.setItem('q-mic-volume', String(v)); } catch (_) {}
    applyOutboundGain();
    Q.syncVolumeControls();
    if (!opts || opts.persist !== false) scheduleVoiceSave();
  };
  Q.setOutputVolume = function (value, opts) {
    const v = clampVolume(value);
    try { localStorage.setItem('q-output-volume', String(v)); } catch (_) {}
    Q.applyOutputVolumes();
    Q.syncVolumeControls();
    if (!opts || opts.persist !== false) scheduleVoiceSave();
  };
  Q.syncVolumeControls = function () {
    const mv = Q.micVolume();
    const ov = Q.outputVolume();
    document.querySelectorAll('[data-mic-volume]').forEach(function (el) {
      if (String(el.value) !== String(mv)) el.value = String(mv);
    });
    document.querySelectorAll('[data-output-volume]').forEach(function (el) {
      if (String(el.value) !== String(ov)) el.value = String(ov);
    });
    document.querySelectorAll('[data-mic-volume-val]').forEach(function (el) { el.textContent = mv + '%'; });
    document.querySelectorAll('[data-output-volume-val]').forEach(function (el) { el.textContent = ov + '%'; });
  };

  // Route all active remote voice audio (and local test playback) to the chosen headset/output.
  Q.applyAudioOutput = function (el) {
    const list = el ? [el] : Array.prototype.slice.call(document.querySelectorAll('audio[data-voice-audio]'));
    if (!el && Q.voice && Q.voice.audios) {
      Object.keys(Q.voice.audios).forEach(function (peer) {
        if (list.indexOf(Q.voice.audios[peer]) < 0) list.push(Q.voice.audios[peer]);
      });
    }
    const id = Q.audioOutput() || '';
    list.forEach(function (a) {
      if (!a || typeof a.setSinkId !== 'function') return;
      try {
        const p = a.setSinkId(id);
        if (p && p.catch) p.catch(function () {});
      } catch (_) {}
    });
  };
  Q.setAudioOutput = function (id, opts) {
    try { localStorage.setItem('q-audio-output', id || ''); } catch (_) {}
    if (!opts || opts.persist !== false) Q.saveVoiceSettings();
    Q.applyAudioOutput();
  };

  // Short two-tone check routed to the chosen headset so players can hear
  // which output device is selected before entering Play.
  Q.playTestTone = function () {
    const outId = Q.audioOutput() || '';
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (Ctx) {
      try {
        const ctx = new Ctx();
        const canRouteCtx = outId && typeof ctx.setSinkId === 'function';
        if (!outId || canRouteCtx) {
          if (canRouteCtx) { try { ctx.setSinkId(outId).catch(function () {}); } catch (_) {} }
          if (ctx.state === 'suspended') ctx.resume().catch(function () {});
          const osc = ctx.createOscillator();
          const gain = ctx.createGain();
          osc.type = 'sine';
          osc.frequency.value = 660;
          gain.gain.value = Math.max(0, Math.min(1, Q.outputVolume() / 100)) * 0.22;
          osc.connect(gain); gain.connect(ctx.destination);
          const now = ctx.currentTime;
          osc.frequency.setValueAtTime(660, now);
          osc.frequency.setValueAtTime(880, now + 0.2);
          osc.start(now);
          osc.stop(now + 0.42);
          setTimeout(function () { try { ctx.close(); } catch (_) {} }, 1000);
          return Promise.resolve(true);
        }
        try { ctx.close(); } catch (_) {}
      } catch (_) {}
    }
    // Fallback for browsers without AudioContext.setSinkId: route an audio
    // element through setSinkId (or system default when setSinkId is absent).
    try {
      const sampleRate = 8000, seconds = 0.42, n = Math.floor(sampleRate * seconds);
      const buf = new ArrayBuffer(44 + n * 2), view = new DataView(buf);
      const writeStr = function (off, s) { for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i)); };
      writeStr(0, 'RIFF'); view.setUint32(4, 36 + n * 2, true); writeStr(8, 'WAVE');
      writeStr(12, 'fmt '); view.setUint32(16, 16, true); view.setUint16(20, 1, true);
      view.setUint16(22, 1, true); view.setUint32(24, sampleRate, true);
      view.setUint32(28, sampleRate * 2, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true);
      writeStr(36, 'data'); view.setUint32(40, n * 2, true);
      for (let i = 0; i < n; i++) {
        const t = i / sampleRate;
        const freq = t < 0.20 ? 660 : 880;
        const fade = Math.min(1, t * 40, (seconds - t) * 25);
        const sample = Math.sin(2 * Math.PI * freq * t) * 0.28 * Math.max(0, fade);
        view.setInt16(44 + i * 2, Math.round(sample * 32767), true);
      }
      const url = URL.createObjectURL(new Blob([buf], { type: 'audio/wav' }));
      const audio = new Audio(url);
      audio.volume = Math.max(0, Math.min(1, Q.outputVolume() / 100));
      Q.applyAudioOutput(audio);
      const done = function () { try { URL.revokeObjectURL(url); } catch (_) {} };
      audio.addEventListener('ended', done, { once: true });
      const p = audio.play();
      if (p && p.then) {
        return Promise.race([
          p.then(function () { return true; }).catch(function () { done(); return false; }),
          new Promise(function (resolve) { setTimeout(function () { resolve(true); }, 700); }),
        ]);
      }
      return Promise.resolve(true);
    } catch (_) { return Promise.resolve(false); }
  };

  function fillAudioSelect(sel, devices, current, fallback) {
    if (!sel) return;
    const opts = ['<option value="">Default</option>'];
    devices.forEach(function (d, i) {
      if (!d.deviceId) return;
      opts.push('<option value="' + Q.esc(d.deviceId) + '">' +
        Q.esc(d.label || (fallback + ' ' + (i + 1))) + '</option>');
    });
    sel.innerHTML = opts.join('');
    const want = current || '';
    let found = false;
    Array.prototype.forEach.call(sel.options, function (o) { if (o.value === want) found = true; });
    sel.value = found ? want : '';
  }

  Q.refreshAudioDevices = async function () {
    let mics = [];
    let outputs = [];
    if (navigator.mediaDevices && navigator.mediaDevices.enumerateDevices) {
      try {
        const devs = await navigator.mediaDevices.enumerateDevices();
        mics = devs.filter(function (d) { return d.kind === 'audioinput' && d.deviceId; });
        outputs = devs.filter(function (d) { return d.kind === 'audiooutput' && d.deviceId; });
      } catch (_) {}
    }
    document.querySelectorAll('[data-mic-select]').forEach(function (sel) {
      fillAudioSelect(sel, mics, Q.micDevice(), 'Microphone');
    });
    document.querySelectorAll('[data-output-select]').forEach(function (sel) {
      fillAudioSelect(sel, outputs, Q.audioOutput(), 'Headset / speakers');
    });
    return { mics: mics, outputs: outputs, outputSupported: Q.supportsAudioOutput() };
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

  Q.ensureMic = function () {
    if (Q.micStream) return Promise.resolve(true);
    if (micPending) return micPending;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return Promise.resolve(false);
    const dev = Q.micDevice();
    micPending = (async function () {
      try {
        Q.micStream = await navigator.mediaDevices.getUserMedia(dev ? { audio: { deviceId: { exact: dev } } } : { audio: true });
        Q.applyMicMode();
        ensureLocalAnalyser();
        Q.refreshAudioDevices();
        return true;
      } catch (e) {
        if (dev) {
          try {
            localStorage.removeItem('q-mic-device');
            Q.micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
            Q.applyMicMode();
            ensureLocalAnalyser();
            Q.refreshAudioDevices();
            return true;
          } catch (_) {}
        }
        return false;
      }
    })().then(function (ok) { micPending = null; return ok; }, function () { micPending = null; return false; });
    return micPending;
  };

  if (Q.ready && Q.ready.then) Q.ready.then(function () {
    const u = Q.session && Q.session.user;
    Q.mutedPlayers = {};
    if (u) {
      try {
        if (u.micMode) localStorage.setItem('q-mic-mode', u.micMode);
        if (u.pttKey) localStorage.setItem('q-ptt-key', u.pttKey);
        if (typeof u.micDevice === 'string' && u.micDevice) localStorage.setItem('q-mic-device', u.micDevice);
        if (typeof u.audioOutput === 'string') localStorage.setItem('q-audio-output', u.audioOutput);
        if (typeof u.micVolume === 'number') localStorage.setItem('q-mic-volume', String(clampVolume(u.micVolume)));
        if (typeof u.outputVolume === 'number') localStorage.setItem('q-output-volume', String(clampVolume(u.outputVolume)));
      } catch (_) {}
      if (Array.isArray(u.voiceMutes)) {
        u.voiceMutes.forEach(function (sid) { if (sid) Q.mutedPlayers[sid] = true; });
      }
    }
    Q.applyMicMode();
    Q.applyAudioOutput();
    Q.applyOutputVolumes();
    Q.syncVolumeControls();
    Q.refreshAudioDevices();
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
    return new Promise(function (resolve) {
      const finish = (function () {
        let settled = false;
        return function (id) {
          if (settled) return;
          settled = true;
          if (done) done(id);
          resolve(id);
        };
      })();
      if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) { finish(null); return; }
      navigator.mediaDevices.enumerateDevices().then(function (devs) {
        const mics = devs.filter(function (d) { return d.kind === 'audioinput' && d.deviceId; });
        const outputs = devs.filter(function (d) { return d.kind === 'audiooutput' && d.deviceId; });
        if (mics.length <= 1 && outputs.length <= 1) { finish(null); return; }
        const modal = Q.openModal('Choose your audio devices',
          '<p class="tiny muted">Pick the microphone Queued should use and where you want to hear your teammates. You can change both later in profile customization.</p>' +
          '<div class="field"><label for="pick-mic">Microphone</label><select id="pick-mic" data-mic-select><option value="">Default</option></select></div>' +
          '<div class="field" style="margin-top:10px"><label for="pick-output">Headset / speakers</label><select id="pick-output" data-output-select><option value="">Default</option></select></div>' +
          '<div style="display:flex;gap:10px;flex-wrap:wrap"><button class="btn btn-primary" id="pick-mic-save">Use these devices</button>' +
          '<button class="btn btn-ghost" id="pick-mic-skip">Skip</button></div>',
          function () { finish(null); });
        fillAudioSelect(modal.el.querySelector('#pick-mic'), mics, Q.micDevice(), 'Microphone');
        fillAudioSelect(modal.el.querySelector('#pick-output'), outputs, Q.audioOutput(), 'Headset / speakers');
        modal.el.querySelector('#pick-mic-skip').addEventListener('click', function () { finish(null); modal.close(); });
        modal.el.querySelector('#pick-mic-save').addEventListener('click', async function () {
          const micId = modal.el.querySelector('#pick-mic').value;
          const outId = modal.el.querySelector('#pick-output').value;
          if (micId !== Q.micDevice()) {
            if (Q.micStream) { Q.micStream.getTracks().forEach(function (t) { t.stop(); }); Q.micStream = null; }
            Q.setMicDevice(micId);
            await Q.ensureMic();
          } else {
            Q.saveVoiceSettings();
          }
          Q.setAudioOutput(outId);
          finish(micId || outId || 'saved');
          modal.close();
        });
      }).catch(function () { finish(null); });
    });
  };

  // Voice state supports Play lobby participants and a mesh of allowed match peers
  // (all match players in the pre-game lobby, teammates only during the game).
  Q.voice = {
    pcs: {}, audios: {}, pending: {}, discTimers: {}, poll: null, since: 0, session: '',
    peerSessions: {}, pendingOffer: {}, sendTrack: null, sendStream: null,
    outCtx: null, outSource: null, outGain: null, outDest: null, outStream: null, outTrack: null,
    localCtx: null, localSource: null, localSink: null, localAnalyser: null, localBuf: null, localFloat: null,
    remoteCtx: null, remoteNodes: {},
    speaking: {}, indicatorRaf: 0, disabled: false, readyForAuto: false, syncing: null, monitor: false,
  };
  try { Q.voice.readyForAuto = sessionStorage.getItem('q-voice-ready') === '1'; } catch (_) {}
  Q.voiceActive = function () { return Object.keys(Q.voice.pcs).length > 0; };
  Q.ensureVoiceSession = async function () {
    if (Q.voice.session) return Q.voice.session;
    try {
      const d = await Q.post('/api/voice/session', {});
      if (d && d.session) Q.voice.session = d.session;
    } catch (_) {}
    return Q.voice.session || '';
  };
  function voiceStatus(text) {
    const el = document.getElementById('voice-status');
    if (el) el.textContent = text;
  }
  function mySid() {
    return (Q.session && Q.session.user && Q.session.user.steamid64) || '';
  }
  Q.isPeerMuted = function (sid) {
    return !!(sid && sid !== mySid() && Q.mutedPlayers && Q.mutedPlayers[sid]);
  };
  Q.isPeerBlocked = function (sid) {
    return !!(sid && sid !== mySid() && Q.blockedPlayers && Q.blockedPlayers[sid]);
  };
  Q.applyOutputVolumes = function () {
    const base = Q.outputVolume() / 100;
    Object.keys(Q.voice.audios || {}).forEach(function (peer) {
      const target = (Q.isPeerMuted(peer) || Q.isPeerBlocked(peer)) ? 0 : base;
      const node = Q.voice.remoteNodes[peer];
      const au = Q.voice.audios[peer];
      if (node && node.gain) {
        try { node.gain.gain.value = target; } catch (_) {}
      } else if (au) {
        try { au.volume = Math.max(0, Math.min(1, target)); } catch (_) {}
      }
    });
  };
  function applyOutboundGain() {
    if (!Q.voice || !Q.voice.outGain) return;
    try { Q.voice.outGain.gain.value = Q.micVolume() / 100; } catch (_) {}
  }
  function clearSpeaking(sid) {
    if (!sid) return;
    if (Q.voice.speaking[sid]) { Q.voice.speaking[sid].on = false; Q.voice.speaking[sid].until = 0; }
    Q.applyVoiceSpeaking();
  }
  Q.applyVoiceSpeaking = function () {
    document.querySelectorAll('[data-voice-sid]').forEach(function (el) {
      const st = Q.voice.speaking[el.getAttribute('data-voice-sid')];
      el.classList.toggle('speaking', !!(st && st.on));
    });
  };
  Q.togglePeerMute = function (sid) {
    const me = mySid();
    if (!sid || sid === me) return false;
    const next = !Q.isPeerMuted(sid);
    if (next) Q.mutedPlayers[sid] = true;
    else delete Q.mutedPlayers[sid];
    Q.applyOutputVolumes();
    if (next) clearSpeaking(sid);
    Q.post('/api/voice/mute', { steamid64: sid, muted: next }).then(function (d) {
      if (d && Array.isArray(d.voiceMutes)) {
        Q.mutedPlayers = {};
        d.voiceMutes.forEach(function (x) { if (x) Q.mutedPlayers[x] = true; });
        if (Q.session && Q.session.user) Q.session.user.voiceMutes = d.voiceMutes.slice();
        Q.applyOutputVolumes();
      }
    }).catch(function () { Q.toast('Could not save mute setting', true); });
    return next;
  };

  function voiceRemoteAudio(peerSid) {
    let au = Q.voice.audios[peerSid];
    if (!au) {
      au = document.createElement('audio');
      au.autoplay = true;
      au.setAttribute('playsinline', '');
      au.dataset.voiceAudio = peerSid;
      au.style.display = 'none';
      document.body.appendChild(au);
      Q.voice.audios[peerSid] = au;
    }
    return au;
  }

  function stopAudioNode(node) {
    if (!node) return;
    ['src', 'gain', 'an', 'sink', 'dest'].forEach(function (k) {
      try { if (node[k] && node[k].disconnect) node[k].disconnect(); } catch (_) {}
    });
    if (node.keep) {
      try { node.keep.pause(); } catch (_) {}
      try { node.keep.srcObject = null; } catch (_) {}
      if (node.keep.parentNode) node.keep.parentNode.removeChild(node.keep);
      node.keep = null;
    }
  }

  function resetOutboundNodes() {
    if (Q.voice.outSource) { try { Q.voice.outSource.disconnect(); } catch (_) {} }
    if (Q.voice.outGain) { try { Q.voice.outGain.disconnect(); } catch (_) {} }
    if (Q.voice.outDest) { try { Q.voice.outDest.disconnect(); } catch (_) {} }
    Q.voice.outSource = Q.voice.outGain = Q.voice.outDest = null;
    Q.voice.outStream = Q.voice.outTrack = null;
  }

  function ensureOutCtx() {
    if (!Q.voice.outCtx) {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return null;
      try { Q.voice.outCtx = new Ctx(); } catch (_) { return null; }
    }
    if (Q.voice.outCtx.state === 'suspended') Q.voice.outCtx.resume().catch(function () {});
    return Q.voice.outCtx;
  }

  function closeOutboundGraph() {
    resetOutboundNodes();
    if (Q.voice.outCtx) { try { Q.voice.outCtx.close(); } catch (_) {} }
    Q.voice.outCtx = null;
  }

  // Local microphone level monitor. Runs on its own AudioContext so the user's
  // own speaking icon works whenever the mic is live (even in a solo lobby with
  // no call peers) and survives outbound graph teardown.
  function ensureLocalAnalyser() {
    if (Q.voice.localAnalyser && Q.voice.localCtx && Q.voice.localCtx.state !== 'closed') {
      if (Q.voice.localCtx.state === 'suspended') Q.voice.localCtx.resume().catch(function () {});
      return true;
    }
    if (!Q.micStream) return false;
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return false;
    try {
      const ctx = new Ctx();
      const src = ctx.createMediaStreamSource(Q.micStream);
      const an = ctx.createAnalyser();
      an.fftSize = 1024;
      an.smoothingTimeConstant = 0.2;
      const sink = ctx.createGain();
      sink.gain.value = 0;
      src.connect(an);
      an.connect(sink);
      sink.connect(ctx.destination);
      if (ctx.state === 'suspended') ctx.resume().catch(function () {});
      Q.voice.localCtx = ctx;
      Q.voice.localSource = src;
      Q.voice.localAnalyser = an;
      Q.voice.localSink = sink;
      Q.voice.localBuf = new Uint8Array(an.fftSize);
      Q.voice.localFloat = (typeof an.getFloatTimeDomainData === 'function') ? new Float32Array(an.fftSize) : null;
      return true;
    } catch (_) {
      return false;
    }
  }

  function closeLocalAnalyser() {
    if (Q.voice.localSource) { try { Q.voice.localSource.disconnect(); } catch (_) {} }
    if (Q.voice.localAnalyser) { try { Q.voice.localAnalyser.disconnect(); } catch (_) {} }
    if (Q.voice.localSink) { try { Q.voice.localSink.disconnect(); } catch (_) {} }
    if (Q.voice.localCtx) { try { Q.voice.localCtx.close(); } catch (_) {} }
    Q.voice.localCtx = Q.voice.localSource = Q.voice.localAnalyser = Q.voice.localSink = null;
    Q.voice.localBuf = Q.voice.localFloat = null;
  }

  function buildOutboundMic() {
    resetOutboundNodes();
    const ctx = ensureOutCtx();
    if (!ctx || !Q.micStream) return null;
    try {
      const src = ctx.createMediaStreamSource(Q.micStream);
      const gain = ctx.createGain();
      gain.gain.value = Q.micVolume() / 100;
      const dest = ctx.createMediaStreamDestination();
      src.connect(gain);
      gain.connect(dest);
      Q.voice.outSource = src;
      Q.voice.outGain = gain;
      Q.voice.outDest = dest;
      Q.voice.outStream = dest.stream;
      Q.voice.outTrack = dest.stream.getAudioTracks()[0] || null;
      if (ctx.state === 'suspended') ctx.resume().catch(function () {});
      Q.applyMicMode();
      ensureLocalAnalyser();
      return Q.voice.outStream;
    } catch (_) {
      closeOutboundGraph();
      return null;
    }
  }

  function ensureRemoteCtx() {
    if (!Q.voice.remoteCtx) {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return null;
      try { Q.voice.remoteCtx = new Ctx(); } catch (_) { return null; }
    }
    if (Q.voice.remoteCtx.state === 'suspended') Q.voice.remoteCtx.resume().catch(function () {});
    return Q.voice.remoteCtx;
  }

  function setupRemoteAudio(peerSid, stream) {
    const au = voiceRemoteAudio(peerSid);
    const old = Q.voice.remoteNodes[peerSid];
    if (old) { stopAudioNode(old); delete Q.voice.remoteNodes[peerSid]; }
    const target = Q.isPeerMuted(peerSid) ? 0 : Q.outputVolume() / 100;
    const ctx = ensureRemoteCtx();
    if (ctx && ctx.createMediaStreamDestination) {
      try {
        const src = ctx.createMediaStreamSource(stream);
        const gain = ctx.createGain();
        gain.gain.value = target;
        const an = ctx.createAnalyser();
        an.fftSize = 512;
        const sink = ctx.createGain();
        sink.gain.value = 0;
        const dest = ctx.createMediaStreamDestination();
        src.connect(gain);
        gain.connect(dest);
        src.connect(an);
        an.connect(sink);
        sink.connect(ctx.destination);
        au.srcObject = dest.stream;
        au.volume = 1;
        Q.applyAudioOutput(au);
        au.play().catch(function () {});
        // Some Chromium builds only start WebRTC receive playout when a media
        // element consumes the raw remote track, so keep a muted element on it;
        // the audible output stays routed through the gain graph above.
        const keep = document.createElement('audio');
        keep.muted = true;
        keep.autoplay = true;
        keep.setAttribute('playsinline', '');
        keep.setAttribute('aria-hidden', 'true');
        keep.dataset.voiceRaw = peerSid;
        keep.style.display = 'none';
        keep.srcObject = stream;
        document.body.appendChild(keep);
        keep.play().catch(function () {});
        Q.voice.remoteNodes[peerSid] = {
          ctx: ctx, src: src, gain: gain, an: an, sink: sink, dest: dest, keep: keep, buf: new Uint8Array(an.fftSize),
          fbuf: (typeof an.getFloatTimeDomainData === 'function') ? new Float32Array(an.fftSize) : null,
        };
        return;
      } catch (_) {
        delete Q.voice.remoteNodes[peerSid];
      }
    }
    // Fallback without WebAudio: play the raw stream; volume is capped at 100%.
    au.srcObject = stream;
    au.volume = Math.max(0, Math.min(1, target));
    Q.applyAudioOutput(au);
    au.play().catch(function () {});
    Q.voice.remoteNodes[peerSid] = { fallback: true };
  }

  function analyserRms(an, buf, fbuf) {
    try {
      if (fbuf && typeof an.getFloatTimeDomainData === 'function') {
        an.getFloatTimeDomainData(fbuf);
        let sum = 0;
        for (let i = 0; i < fbuf.length; i++) { const d = fbuf[i]; sum += d * d; }
        return Math.sqrt(sum / fbuf.length);
      }
      an.getByteTimeDomainData(buf);
      let sum = 0;
      for (let i = 0; i < buf.length; i++) { const d = (buf[i] - 128) / 128; sum += d * d; }
      return Math.sqrt(sum / buf.length);
    } catch (_) { return 0; }
  }

  // Voice-activity thresholds on the processed mic audio. Browser noise suppression
  // keeps the idle floor very low (~0.002-0.005 RMS); normal speech sits well above 0.02.
  const LOCAL_SPEAK_RMS = 0.012;
  const REMOTE_SPEAK_RMS = 0.009;
  const SPEAK_HOLD_MS = 420;

  function updateSpeaking(sid, active) {
    if (!sid) return;
    const nowMs = Date.now();
    const prev = Q.voice.speaking[sid] || { on: false, until: 0 };
    if (active) {
      prev.on = true;
      prev.until = nowMs + SPEAK_HOLD_MS;
    } else if (prev.on && nowMs > prev.until) {
      prev.on = false;
    }
    Q.voice.speaking[sid] = prev;
  }

  function startSpeakingLoop() {
    if (Q.voice.indicatorRaf) return;
    const tick = function () {
      Q.voice.indicatorRaf = 0;
      if (!Q.voiceActive() && !Q.voice.monitor) return;
      const me = mySid();
      if (me) {
        const micOn = Q.micMode() === 'open' || Q.ptt.active;
        const localRms = (micOn && Q.micVolume() > 0 && Q.voice.localAnalyser)
          ? analyserRms(Q.voice.localAnalyser, Q.voice.localBuf, Q.voice.localFloat) : 0;
        updateSpeaking(me, localRms > LOCAL_SPEAK_RMS);
      }
      Object.keys(Q.voice.remoteNodes).forEach(function (peer) {
        const node = Q.voice.remoteNodes[peer];
        const rms = (!Q.isPeerMuted(peer) && node && node.an && node.buf)
          ? analyserRms(node.an, node.buf, node.fbuf || null) : 0;
        updateSpeaking(peer, rms > REMOTE_SPEAK_RMS);
      });
      Q.applyVoiceSpeaking();
      Q.voice.indicatorRaf = requestAnimationFrame(tick);
    };
    Q.voice.indicatorRaf = requestAnimationFrame(tick);
  }

  Q.sendVoiceSignal = async function (to, kind, payload) {
    try { await Q.post('/api/voice/signal', { to: to, kind: kind, payload: payload }); } catch (_) {}
  };

  function makePeerConnection(peerSid) {
    const pc = new RTCPeerConnection({ iceServers: [{ urls: 'stun:stun.l.google.com:19302' }] });
    Q.voice.pcs[peerSid] = pc;
    Q.voice.pending[peerSid] = [];
    const sendTrack = Q.voice.sendTrack || Q.voice.outTrack || (Q.micStream && Q.micStream.getAudioTracks()[0]);
    const sendStream = Q.voice.sendStream || Q.voice.outStream || Q.micStream;
    if (sendTrack) { try { pc.addTrack(sendTrack, sendStream); } catch (_) {} }
    pc.ontrack = function (e) {
      const stream = (e.streams && e.streams[0]) || new MediaStream([e.track]);
      setupRemoteAudio(peerSid, stream);
    };
    pc.onicecandidate = function (e) {
      if (e.candidate) Q.sendVoiceSignal(peerSid, 'ice', { candidate: e.candidate });
    };
    pc.onconnectionstatechange = function () {
      if (Q.voice.pcs[peerSid] !== pc) return;
      const states = Object.keys(Q.voice.pcs).map(function (k) { return Q.voice.pcs[k].connectionState; });
      if (states.length) voiceStatus('Voice: ' + (states.indexOf('connected') >= 0 ? 'connected' : pc.connectionState));
      if (pc.connectionState === 'failed' || pc.connectionState === 'closed') {
        Q.stopVoice(peerSid);
      } else if (pc.connectionState === 'disconnected') {
        if (Q.voice.discTimers[peerSid]) clearTimeout(Q.voice.discTimers[peerSid]);
        Q.voice.discTimers[peerSid] = setTimeout(function () {
          if (Q.voice.pcs[peerSid] === pc && pc.connectionState === 'disconnected') Q.stopVoice(peerSid);
        }, 8000);
      } else if (Q.voice.discTimers[peerSid]) {
        clearTimeout(Q.voice.discTimers[peerSid]);
        delete Q.voice.discTimers[peerSid];
      }
    };
    return pc;
  }

  function resetPeer(peerSid, clearOffer) {
    const old = Q.voice.pcs[peerSid];
    if (old) { try { old.close(); } catch (_) {} }
    delete Q.voice.pcs[peerSid];
    if (Q.voice.discTimers[peerSid]) { clearTimeout(Q.voice.discTimers[peerSid]); delete Q.voice.discTimers[peerSid]; }
    const node = Q.voice.remoteNodes[peerSid];
    if (node) stopAudioNode(node);
    delete Q.voice.remoteNodes[peerSid];
    if (clearOffer !== false) delete Q.voice.pendingOffer[peerSid];
    return makePeerConnection(peerSid);
  }

  async function sendOffer(peerSid, forceReset) {
    const sid = mySid();
    if (!sid || !Q.voiceActive()) return;
    let pc = Q.voice.pcs[peerSid];
    if (!pc || forceReset) pc = resetPeer(peerSid);
    const offerId = sid + ':' + Date.now() + ':' + Math.random().toString(36).slice(2, 8);
    Q.voice.pendingOffer[peerSid] = offerId;
    try {
      const offer = await pc.createOffer();
      await pc.setLocalDescription(offer);
      if (Q.voice.pcs[peerSid] !== pc) return;
      Q.sendVoiceSignal(peerSid, 'offer', { sdp: pc.localDescription, offerId: offerId });
    } catch (_) {
      if (Q.voice.pcs[peerSid] === pc) Q.stopVoice(peerSid);
    }
  }

  Q.startVoice = async function (peerSids, opts) {
    if (typeof RTCPeerConnection === 'undefined') return false;
    const mySid = Q.session && Q.session.user && Q.session.user.steamid64;
    if (!mySid) return false;
    const explicit = !opts || !opts.auto;
    if (explicit) Q.voice.disabled = false;
    const raw = Array.isArray(peerSids) ? peerSids : [peerSids];
    const peers = raw.filter(function (x, i) {
      return x && x !== mySid && raw.indexOf(x) === i && !Q.isPeerBlocked(x);
    });
    if (!peers.length) return false;
    const added = peers.filter(function (p) { return !Q.voice.pcs[p]; });
    if (!added.length && Q.voiceActive()) return true;
    // Create/resume audio contexts inside the click before awaiting getUserMedia.
    ensureOutCtx();
    ensureRemoteCtx();
    const ok = await Q.ensureMic();
    if (!ok) return false;
    if (explicit) {
      // Explicit Join succeeded: allow auto-maintenance for this tab/session and
      // keep the local mic monitor (own speaking icon) on until Leave voice.
      Q.voice.monitor = true;
      Q.voice.readyForAuto = true;
      try { sessionStorage.setItem('q-voice-ready', '1'); } catch (_) {}
    }
    if (!Q.voice.outStream) buildOutboundMic();
    Q.voice.sendTrack = Q.voice.outTrack || (Q.micStream && Q.micStream.getAudioTracks()[0]);
    Q.voice.sendStream = Q.voice.outStream || Q.micStream;
    // Register this voice session so signals from a previous join/reload are not replayed.
    await Q.ensureVoiceSession();
    for (const peerSid of added) makePeerConnection(peerSid);
    // Tell newly added peers we joined. Existing peer connections stay untouched.
    for (const peerSid of added) {
      await Q.sendVoiceSignal(peerSid, 'hello', { at: Date.now() });
    }
    for (const peerSid of added) {
      if (mySid < peerSid) await sendOffer(peerSid, true);
    }
    if (Q.voiceActive() && !Q.voice.poll) Q.voice.poll = setInterval(Q.pollVoice, 1000);
    if (Q.voiceActive()) startSpeakingLoop();
    return Q.voiceActive();
  };

  // Keep WebRTC connections aligned with the backend's allowed peer set:
  // add new allowed peers and drop anyone who is no longer allowed.
  Q.syncVoicePeers = function (peerSids) {
    if (Q.voice.syncing) return Q.voice.syncing;
    const work = (async function () {
      if (Q.voice.disabled) return false;
      const sid = mySid();
      if (!sid) return false;
      const raw = Array.isArray(peerSids) ? peerSids : [peerSids];
      const desired = raw.filter(function (x, i) {
        return x && x !== sid && raw.indexOf(x) === i && !Q.isPeerBlocked(x);
      });
      Object.keys(Q.voice.pcs).forEach(function (peerSid) {
        if (desired.indexOf(peerSid) < 0) Q.stopVoice(peerSid);
      });
      if (!desired.length) return false;
      if (!Q.micStream && !Q.voice.readyForAuto) return false;
      return Q.startVoice(desired, { auto: true });
    })().catch(function () { return false; }).then(function (result) {
      if (!result && !Q.micStream) {
        // Do not keep prompting for mic access on every poll; wait for a manual Join.
        Q.voice.readyForAuto = false;
        try { sessionStorage.removeItem('q-voice-ready'); } catch (_) {}
      }
      Q.voice.syncing = null;
      return result;
    });
    Q.voice.syncing = work;
    return work;
  };

  // Keep the local microphone monitor alive so the player's own speaking icon
  // works whenever the mic is live — including a solo Play lobby with no peers.
  Q.startLocalMonitor = async function () {
    if (Q.voice.disabled) return false;
    if (!Q.micStream) {
      if (!Q.voice.readyForAuto) return false;
      const ok = await Q.ensureMic();
      if (!ok) return false;
    }
    Q.voice.monitor = true;
    ensureLocalAnalyser();
    startSpeakingLoop();
    if (Q.applyVoiceSpeaking) Q.applyVoiceSpeaking();
    return true;
  };

  Q.stopLocalMonitor = function () {
    Q.voice.monitor = false;
    const me = mySid();
    if (me) delete Q.voice.speaking[me];
    if (!Q.voiceActive()) {
      if (Q.voice.indicatorRaf) { cancelAnimationFrame(Q.voice.indicatorRaf); Q.voice.indicatorRaf = 0; }
      if (Q.micStream) {
        Q.micStream.getTracks().forEach(function (t) { t.stop(); });
        Q.micStream = null;
      }
      closeLocalAnalyser();
      Q.voice.speaking = {};
    }
    if (Q.applyVoiceSpeaking) Q.applyVoiceSpeaking();
  };

  Q.leaveVoice = function () {
    Q.voice.disabled = true;
    Q.voice.monitor = false;
    Q.stopVoice();
  };

  Q.pollVoice = async function () {
    // Keep signaling alive in background tabs too (players often have CS2 focused).
    if (!Q.voiceActive()) return;
    try {
      const d = await Q.get('/api/voice/signals?since=' + Q.voice.since);
      if (d && typeof d.latest === 'number' && d.latest > Q.voice.since) Q.voice.since = d.latest;
      for (const s of (d.signals || [])) {
        Q.voice.since = Math.max(Q.voice.since, s.id);
        await Q.handleVoiceSignal(s);
      }
    } catch (_) {}
  };

  Q.handleVoiceSignal = async function (s) {
    const from = s.from;
    const sid = mySid();
    if (!from || !sid || from === sid) return;
    if (Q.isPeerBlocked(from)) return;
    let p;
    try { p = JSON.parse(s.payload); } catch (_) { return; }
    const session = s.fromSession || '';
    const prevSession = Q.voice.peerSessions[from] || '';
    const changed = !!(session && prevSession && prevSession !== session);
    try {
      if (s.kind === 'hello') {
        if (!Q.voiceActive()) return;
        if (session) Q.voice.peerSessions[from] = session;
        if (sid < from) {
          // We are the offerer: always answer a (re)join with a brand-new offer.
          await sendOffer(from, true);
        } else if (!Q.voice.pcs[from] || changed) {
          resetPeer(from, false);
        }
        return;
      }
      if (s.kind === 'offer') {
        let pc = Q.voice.pcs[from];
        if (!pc || changed || pc.remoteDescription || pc.signalingState !== 'stable') {
          pc = resetPeer(from, false);
        }
        if (session) Q.voice.peerSessions[from] = session;
        await pc.setRemoteDescription(p.sdp);
        for (const c of (Q.voice.pending[from] || []).splice(0)) { try { await pc.addIceCandidate(c); } catch (_) {} }
        const ans = await pc.createAnswer();
        await pc.setLocalDescription(ans);
        if (Q.voice.pcs[from] === pc) {
          Q.sendVoiceSignal(from, 'answer', { sdp: pc.localDescription, offerId: p.offerId || '' });
        }
        return;
      }
      const pc = Q.voice.pcs[from];
      if (!pc) return;
      if (s.kind === 'answer') {
        if (p.offerId && Q.voice.pendingOffer[from] !== p.offerId) return;
        await pc.setRemoteDescription(p.sdp);
        for (const c of (Q.voice.pending[from] || []).splice(0)) { try { await pc.addIceCandidate(c); } catch (_) {} }
      } else if (s.kind === 'ice') {
        if (pc.remoteDescription) { try { await pc.addIceCandidate(p.candidate); } catch (_) {} }
        else (Q.voice.pending[from] = Q.voice.pending[from] || []).push(p.candidate);
      }
    } catch (_) {}
  };

  Q.stopVoice = function (onlyPeer) {
    const peers = onlyPeer ? [onlyPeer] : Object.keys(Q.voice.pcs);
    peers.forEach(function (peerSid) {
      const pc = Q.voice.pcs[peerSid];
      if (pc) { try { pc.close(); } catch (_) {} delete Q.voice.pcs[peerSid]; }
      if (Q.voice.discTimers[peerSid]) { clearTimeout(Q.voice.discTimers[peerSid]); delete Q.voice.discTimers[peerSid]; }
      delete Q.voice.pending[peerSid];
      const node = Q.voice.remoteNodes[peerSid];
      if (node) stopAudioNode(node);
      delete Q.voice.remoteNodes[peerSid];
      delete Q.voice.speaking[peerSid];
      delete Q.voice.pendingOffer[peerSid];
      delete Q.voice.peerSessions[peerSid];
      const au = Q.voice.audios[peerSid];
      if (au) {
        au.srcObject = null;
        if (au.parentNode) au.parentNode.removeChild(au);
        delete Q.voice.audios[peerSid];
      }
    });
    if (!Q.voiceActive()) {
      if (Q.voice.poll) clearInterval(Q.voice.poll);
      Q.voice.poll = null;
      Q.voice.since = 0;
      Q.voice.session = '';
      Q.voice.pending = {};
      Q.voice.peerSessions = {};
      Q.voice.pendingOffer = {};
      Q.voice.sendTrack = null;
      Q.voice.sendStream = null;
      closeOutboundGraph();
      if (Q.voice.remoteCtx) {
        try { Q.voice.remoteCtx.close(); } catch (_) {}
        Q.voice.remoteCtx = null;
      }
      Q.voice.remoteNodes = {};
      const me = mySid();
      Object.keys(Q.voice.speaking).forEach(function (sid) {
        if (!(Q.voice.monitor && sid === me)) delete Q.voice.speaking[sid];
      });
      if (!Q.voice.monitor) {
        if (Q.voice.indicatorRaf) {
          cancelAnimationFrame(Q.voice.indicatorRaf);
          Q.voice.indicatorRaf = 0;
        }
        if (Q.micStream) {
          Q.micStream.getTracks().forEach(function (t) { t.stop(); });
          Q.micStream = null;
        }
        closeLocalAnalyser();
        Q.voice.speaking = {};
      } else {
        // Stay listening for the player's own voice (solo queue / waiting lobby).
        ensureLocalAnalyser();
        startSpeakingLoop();
      }
      Q.applyVoiceSpeaking();
      Q.applyMicMode();
      voiceStatus('');
      const vb = document.getElementById('voice-btn');
      if (vb) vb.textContent = 'Join voice';
      const tvb = document.getElementById('team-voice-btn');
      if (tvb) tvb.textContent = 'Join team voice';
    } else {
      Q.applyVoiceSpeaking();
    }
  };

  document.addEventListener('input', function (e) {
    const t = e.target;
    if (!t || !t.matches) return;
    if (t.matches('[data-mic-volume]')) Q.setMicVolume(t.value, { persist: false });
    else if (t.matches('[data-output-volume]')) Q.setOutputVolume(t.value, { persist: false });
  });
  document.addEventListener('change', function (e) {
    const t = e.target;
    if (!t || !t.matches) return;
    if (t.matches('[data-mic-volume]')) Q.setMicVolume(t.value);
    else if (t.matches('[data-output-volume]')) Q.setOutputVolume(t.value);
  });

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
