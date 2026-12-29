/* Microphone capture, headset/output routing, talk controls, and friend/team voice over WebRTC. */
(function () {
  'use strict';
  const Q = window.Q;
  Q.micStream = null;
  Q.ptt = { active: false, installed: false, capture: false };

  Q.micMode = function () { try { return localStorage.getItem('q-mic-mode') || 'open'; } catch (_) { return 'open'; } };
  Q.pttKey = function () { try { return localStorage.getItem('q-ptt-key') || 'KeyV'; } catch (_) { return 'KeyV'; } };
  Q.micDevice = function () { try { return localStorage.getItem('q-mic-device') || ''; } catch (_) { return ''; } };
  Q.audioOutput = function () { try { return localStorage.getItem('q-audio-output') || ''; } catch (_) { return ''; } };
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
    if (Q.micStream) {
      Q.micStream.getAudioTracks().forEach(function (t) { t.enabled = open || Q.ptt.active; });
    }
    document.querySelectorAll('.ptt-indicator').forEach(function (el) {
      el.textContent = open ? 'Open mic' : (Q.ptt.active ? 'Talking' : 'Push to talk (' + Q.keyLabel(Q.pttKey()) + ')');
      el.classList.toggle('on', open || Q.ptt.active);
    });
  };
  Q.saveVoiceSettings = function () {
    const u = Q.session && Q.session.user;
    if (!u) return;
    Q.post('/api/voice/settings', {
      micMode: Q.micMode(), pttKey: Q.pttKey(), micDevice: Q.micDevice(), audioOutput: Q.audioOutput(),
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
  Q.setAudioOutput = function (id) {
    try { localStorage.setItem('q-audio-output', id || ''); } catch (_) {}
    Q.saveVoiceSettings();
    Q.applyAudioOutput();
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

  Q.ensureMic = async function () {
    if (Q.micStream) return true;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return false;
    const dev = Q.micDevice();
    try {
      Q.micStream = await navigator.mediaDevices.getUserMedia(dev ? { audio: { deviceId: { exact: dev } } } : { audio: true });
      Q.applyMicMode();
      Q.refreshAudioDevices();
      return true;
    } catch (e) {
      if (dev) {
        try {
          localStorage.removeItem('q-mic-device');
          Q.micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
          Q.applyMicMode();
          Q.refreshAudioDevices();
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
        if (typeof u.audioOutput === 'string') localStorage.setItem('q-audio-output', u.audioOutput);
      } catch (_) {}
    }
    Q.applyMicMode();
    Q.applyAudioOutput();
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

  // Voice state supports one friend in a lobby and a mesh of same-team match players.
  Q.voice = { pcs: {}, audios: {}, pending: {}, discTimers: {}, poll: null, since: 0 };
  Q.voiceActive = function () { return Object.keys(Q.voice.pcs).length > 0; };
  function voiceStatus(text) {
    const el = document.getElementById('voice-status');
    if (el) el.textContent = text;
  }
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

  Q.sendVoiceSignal = async function (to, kind, payload) {
    try { await Q.post('/api/voice/signal', { to: to, kind: kind, payload: payload }); } catch (_) {}
  };

  Q.startVoice = async function (peerSids) {
    if (typeof RTCPeerConnection === 'undefined') return false;
    const mySid = Q.session && Q.session.user && Q.session.user.steamid64;
    if (!mySid) return false;
    const raw = Array.isArray(peerSids) ? peerSids : [peerSids];
    const peers = raw.filter(function (x, i) { return x && x !== mySid && raw.indexOf(x) === i; });
    if (!peers.length) return false;
    const ok = await Q.ensureMic();
    if (!ok) return false;
    for (const peerSid of peers) {
      if (Q.voice.pcs[peerSid]) continue;
      const pc = new RTCPeerConnection({ iceServers: [{ urls: 'stun:stun.l.google.com:19302' }] });
      Q.voice.pcs[peerSid] = pc;
      Q.voice.pending[peerSid] = [];
      Q.micStream.getTracks().forEach(function (t) { pc.addTrack(t, Q.micStream); });
      pc.ontrack = function (e) {
        const au = voiceRemoteAudio(peerSid);
        au.srcObject = e.streams[0];
        Q.applyAudioOutput(au);
        au.play().catch(function () {});
      };
      pc.onicecandidate = function (e) {
        if (e.candidate) Q.sendVoiceSignal(peerSid, 'ice', { candidate: e.candidate });
      };
      pc.onconnectionstatechange = function () {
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
      try {
        if (mySid < peerSid) {
          const offer = await pc.createOffer();
          await pc.setLocalDescription(offer);
          Q.sendVoiceSignal(peerSid, 'offer', { sdp: pc.localDescription });
        }
      } catch (_) {
        Q.stopVoice(peerSid);
      }
    }
    if (Q.voiceActive() && !Q.voice.poll) Q.voice.poll = setInterval(Q.pollVoice, 1000);
    return Q.voiceActive();
  };

  Q.pollVoice = async function () {
    if (!Q.voiceActive() || document.visibilityState === 'hidden') return;
    try {
      const d = await Q.get('/api/voice/signals?since=' + Q.voice.since);
      for (const s of (d.signals || [])) {
        Q.voice.since = Math.max(Q.voice.since, s.id);
        await Q.handleVoiceSignal(s);
      }
    } catch (_) {}
  };

  Q.handleVoiceSignal = async function (s) {
    const pc = Q.voice.pcs[s.from];
    if (!pc) return;
    let p;
    try { p = JSON.parse(s.payload); } catch (_) { return; }
    try {
      if (s.kind === 'offer') {
        await pc.setRemoteDescription(p.sdp);
        for (const c of (Q.voice.pending[s.from] || []).splice(0)) { try { await pc.addIceCandidate(c); } catch (_) {} }
        const ans = await pc.createAnswer();
        await pc.setLocalDescription(ans);
        Q.sendVoiceSignal(s.from, 'answer', { sdp: pc.localDescription });
      } else if (s.kind === 'answer') {
        await pc.setRemoteDescription(p.sdp);
        for (const c of (Q.voice.pending[s.from] || []).splice(0)) { try { await pc.addIceCandidate(c); } catch (_) {} }
      } else if (s.kind === 'ice') {
        if (pc.remoteDescription) { try { await pc.addIceCandidate(p.candidate); } catch (_) {} }
        else (Q.voice.pending[s.from] = Q.voice.pending[s.from] || []).push(p.candidate);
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
      Q.voice.pending = {};
      if (Q.micStream) {
        Q.micStream.getTracks().forEach(function (t) { t.stop(); });
        Q.micStream = null;
      }
      Q.applyMicMode();
      voiceStatus('');
      const vb = document.getElementById('voice-btn');
      if (vb) vb.textContent = 'Join voice';
      const tvb = document.getElementById('team-voice-btn');
      if (tvb) tvb.textContent = 'Join team voice';
    }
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
