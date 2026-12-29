/* Play gate: connect microphone, choose headset/PTT, run the real browser voice check, then reveal Play. */
(function () {
  'use strict';
  const Q = window.Q;
  if (!Q) return;
  const $ = function (id) { return document.getElementById(id); };

  let initialized = false;
  let micReady = false;
  let outputChosen = false;
  let meterCtx = null;
  let meterRaf = 0;
  let pttCleanup = null;
  let setupResolve = null;
  let setupPromise = null;
  let saveQueue = Promise.resolve();

  function pill(el, text, ready) {
    if (!el) return;
    el.textContent = text;
    el.classList.toggle('pill-muted', !ready);
    el.classList.toggle('ready', !!ready);
  }
  function showError(msg) {
    const el = $('vs-error');
    if (!el) return;
    el.textContent = msg || '';
    el.hidden = !msg;
  }
  function saveStatus(msg) {
    const el = $('vs-save-status');
    if (el) el.textContent = msg || '';
  }
  function outputLabel() {
    const sel = $('vs-output');
    if (!sel) return 'System default';
    const opt = sel.options[sel.selectedIndex];
    return (opt && String(opt.textContent || '').trim()) || 'System default';
  }
  function updateOutputNote() {
    const note = $('vs-output-note');
    if (!note) return;
    if (!Q.supportsAudioOutput()) {
      note.textContent = 'This browser cannot pick a specific headset; audio uses the system default output.';
    } else if (micReady) {
      note.textContent = 'Selected: ' + outputLabel() + '. Use Test headset to hear a short tone on that device.';
    } else {
      note.textContent = 'Select the headset or speakers you use. Test headset plays a short tone through that device.';
    }
  }
  function updateOutputStatus() {
    const label = outputLabel();
    pill($('vs-output-status'), micReady ? label : 'Not selected', micReady && outputChosen);
    const el = $('vs-output-status');
    if (el) el.title = label;
    updateOutputNote();
  }
  function updatePttButton() {
    const btn = $('vs-ptt');
    if (btn && !Q.ptt.capture) btn.textContent = Q.keyLabel(Q.pttKey());
  }
  function updateContinue() {
    const ready = !!(micReady && Q.micStream && outputChosen);
    const btn = $('vs-continue');
    if (btn) btn.disabled = !ready;
    pill($('vs-conn-status'), ready ? 'Voice ready' : (micReady ? 'Choose headset' : 'Setup needed'), ready);
    updateOutputStatus();
  }

  function stopMeter() {
    if (meterRaf) cancelAnimationFrame(meterRaf);
    meterRaf = 0;
    if (meterCtx) { try { meterCtx.close(); } catch (_) {} }
    meterCtx = null;
    const fill = $('vs-meter-fill');
    if (fill) fill.style.width = '0%';
    const m = $('vs-meter');
    if (m) {
      m.setAttribute('aria-valuenow', '0');
      m.setAttribute('aria-valuetext', 'no signal');
    }
    const dbEl = $('vs-meter-db');
    if (dbEl) dbEl.textContent = '— dB';
    const stateEl = $('vs-meter-state');
    if (stateEl) {
      stateEl.textContent = Q.micStream ? 'Speak to test your microphone' : 'Connect your microphone to test';
      stateEl.classList.remove('ok');
    }
    const ptt = $('vs-ptt-state');
    if (ptt) { ptt.textContent = ''; ptt.classList.remove('talking'); }
  }

  function startMeter() {
    stopMeter();
    if (!Q.micStream) return;
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return;
    try {
      meterCtx = new Ctx();
      if (meterCtx.state === 'suspended') meterCtx.resume().catch(function () {});
      const src = meterCtx.createMediaStreamSource(Q.micStream);
      const an = meterCtx.createAnalyser();
      an.fftSize = 1024;
      an.smoothingTimeConstant = 0.2;
      src.connect(an);
      const buf = new Uint8Array(an.fftSize);
      const fbuf = (typeof an.getFloatTimeDomainData === 'function') ? new Float32Array(an.fftSize) : null;
      const fill = $('vs-meter-fill');
      const meter = $('vs-meter');
      const dbEl = $('vs-meter-db');
      const stateEl = $('vs-meter-state');
      const pttState = $('vs-ptt-state');
      let shown = 0;
      const tick = function () {
        const push = Q.micMode() === 'push';
        const live = !push || Q.ptt.active;
        let rms = 0;
        if (live) {
          try {
            if (fbuf) {
              an.getFloatTimeDomainData(fbuf);
              let sum = 0;
              for (let i = 0; i < fbuf.length; i++) { const d = fbuf[i]; sum += d * d; }
              rms = Math.sqrt(sum / fbuf.length);
            } else {
              an.getByteTimeDomainData(buf);
              let sum = 0;
              for (let i = 0; i < buf.length; i++) { const d = (buf[i] - 128) / 128; sum += d * d; }
              rms = Math.sqrt(sum / buf.length);
            }
          } catch (_) { rms = 0; }
        }
        const db = rms > 0.00001 ? 20 * Math.log10(rms) : -90;
        // -60 dBFS maps to 0% and -6 dBFS to 100%; normal speech sits around 55-85%.
        const target = live ? Math.max(0, Math.min(100, Math.round(((db + 60) / 54) * 100))) : 0;
        shown = target >= shown ? target : Math.max(target, shown - 4);
        if (fill) fill.style.width = shown + '%';
        if (meter) {
          meter.setAttribute('aria-valuenow', String(shown));
          meter.setAttribute('aria-valuetext', live && db > -90 ? Math.round(db) + ' decibels' : 'no signal');
        }
        if (dbEl) dbEl.textContent = live && db > -90 ? Math.round(db) + ' dB' : '— dB';
        const hearing = live && db > -45;
        if (stateEl) {
          if (!live) stateEl.textContent = 'Hold ' + Q.keyLabel(Q.pttKey()) + ' and speak to test';
          else if (hearing) stateEl.textContent = 'We hear you — microphone is working';
          else stateEl.textContent = 'Listening — speak or say "test"';
          stateEl.classList.toggle('ok', hearing);
        }
        if (pttState) {
          if (push) {
            pttState.textContent = Q.ptt.active
              ? 'Push to talk: talking (' + Q.keyLabel(Q.pttKey()) + ')'
              : 'Push to talk: hold ' + Q.keyLabel(Q.pttKey());
            pttState.classList.toggle('talking', Q.ptt.active);
          } else {
            pttState.textContent = 'Open mic: microphone is live';
            pttState.classList.remove('talking');
          }
        }
        meterRaf = requestAnimationFrame(tick);
      };
      meterRaf = requestAnimationFrame(tick);
    } catch (_) {
      stopMeter();
    }
  }

  async function loadDevices() {
    if (!Q.refreshAudioDevices) return;
    await Q.refreshAudioDevices();
    const out = $('vs-output');
    if (out) {
      const saved = Q.audioOutput();
      const opts = Array.prototype.slice.call(out.options);
      const found = opts.some(function (o) { return o.value === saved; });
      // Before permission some browsers hide device IDs/labels. Do not erase the
      // saved account choice; only pick/repair the output after the mic is live.
      if (micReady) {
        if (saved && found) {
          out.value = saved;
        } else if (opts.length > 1) {
          out.selectedIndex = 1;
          Q.setAudioOutput(out.value, { persist: false });
        } else {
          out.value = '';
          Q.setAudioOutput('', { persist: false });
        }
        outputChosen = true;
      } else if (saved && found) {
        out.value = saved;
      }
    }
    updateOutputNote();
  }

  function persistSettings() {
    if (!(Q.session && Q.session.user)) {
      saveStatus('Saved in this browser. Sign in to save to your account.');
      return Promise.resolve({ skipped: true });
    }
    saveStatus('Saving voice settings...');
    saveQueue = saveQueue.catch(function () {}).then(function () {
      return Q.saveVoiceSettings();
    });
    return saveQueue.then(function (d) {
      saveStatus('Voice settings saved to your account.');
      return d;
    }).catch(function (e) {
      saveStatus('');
      throw e;
    });
  }
  function persistQuietly() {
    persistSettings().catch(function (e) {
      saveStatus('Could not save settings: ' + ((e && e.message) || 'try again'));
    });
  }

  async function connectMic() {
    showError('');
    const btn = $('vs-connect');
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      micReady = false;
      pill($('vs-mic-status'), 'Unsupported', false);
      showError('This browser does not expose microphone access. Use a modern browser over HTTPS.');
      updateContinue();
      return false;
    }
    if (btn) { btn.disabled = true; btn.textContent = 'Connecting...'; }
    pill($('vs-mic-status'), 'Connecting...', false);
    try {
      let chosen = $('vs-mic') ? $('vs-mic').value : '';
      // Keep a saved account microphone if the pre-permission device list hid it.
      if (!chosen && Q.micDevice()) chosen = Q.micDevice();
      Q.setMicDevice(chosen, { persist: false });
      const ok = await Q.ensureMic();
      if (!ok) {
        micReady = false;
        pill($('vs-mic-status'), 'Permission needed', false);
        const note = $('vs-mic-note');
        if (note) note.textContent = 'Microphone was not connected. Allow microphone access in your browser and try again.';
        showError('Microphone access failed. Allow microphone permission in your browser and make sure a microphone is connected, then try again.');
        updateContinue();
        return false;
      }
      micReady = true;
      pill($('vs-mic-status'), 'Connected', true);
      const note = $('vs-mic-note');
      if (note) note.textContent = 'Microphone connected. Speak to test the level meter; the bar should move.';
      await loadDevices();
      startMeter();
      updatePttButton();
      updateContinue();
      persistQuietly();
      return true;
    } catch (e) {
      micReady = false;
      pill($('vs-mic-status'), 'Error', false);
      showError((e && e.message) || 'Could not connect the microphone.');
      updateContinue();
      return false;
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = micReady ? 'Reconnect microphone' : 'Connect microphone'; }
    }
  }

  async function testOutput() {
    showError('');
    const out = $('vs-output');
    Q.setAudioOutput(out ? out.value : '', { persist: false });
    const ok = await Q.playTestTone();
    updateOutputStatus();
    if (ok) {
      const note = $('vs-output-note');
      if (note) note.textContent = 'Test tone played through ' + outputLabel() + '. If you heard it, your headset is selected.';
    } else {
      showError('Could not play the test tone. Check browser audio permissions and the selected headset.');
    }
  }

  function finishSetup() {
    if (!(micReady && Q.micStream && outputChosen)) return;
    showError('');
    const btn = $('vs-continue');
    if (btn) btn.disabled = true;
    Q.setMicMode($('vs-mode').value, { persist: false });
    Q.setAudioOutput($('vs-output').value, { persist: false });
    persistSettings().then(function () {
      const u = Q.session && Q.session.user;
      if (u) {
        u.micMode = Q.micMode();
        u.pttKey = Q.pttKey();
        u.micDevice = Q.micDevice();
        u.audioOutput = Q.audioOutput();
        u.micVolume = Q.micVolume();
        u.outputVolume = Q.outputVolume();
      }
      stopMeter();
      if (Q.voice) {
        Q.voice.disabled = false;
        Q.voice.readyForAuto = true;
        try { sessionStorage.setItem('q-voice-ready', '1'); } catch (_) {}
      }
      const overlay = $('voice-setup');
      if (overlay) overlay.hidden = true;
      const shell = $('play-shell');
      if (shell) shell.hidden = false;
      document.body.classList.remove('voice-setup-open');
      const resolved = setupResolve;
      setupResolve = null;
      if (resolved) resolved(true);
    }).catch(function (e) {
      if (btn) btn.disabled = false;
      showError('Could not save voice settings: ' + ((e && e.message) || 'try again'));
    });
  }

  function initControls() {
    if (initialized) return;
    initialized = true;
    const connect = $('vs-connect');
    if (connect) connect.addEventListener('click', connectMic);
    const micSel = $('vs-mic');
    if (micSel) micSel.addEventListener('change', function () {
      Q.setMicDevice(this.value, { persist: false });
      if (micReady || Q.micStream) connectMic();
      else persistQuietly();
    });
    const outSel = $('vs-output');
    if (outSel) outSel.addEventListener('change', function () {
      Q.setAudioOutput(this.value, { persist: false });
      if (micReady) { outputChosen = true; updateContinue(); }
      else updateOutputStatus();
      persistQuietly();
    });
    const mode = $('vs-mode');
    if (mode) mode.addEventListener('change', function () {
      Q.setMicMode(this.value, { persist: false });
      updatePttButton();
      if (Q.micStream) startMeter();
      persistQuietly();
    });
    const ptt = $('vs-ptt');
    if (ptt) ptt.addEventListener('click', function () {
      if (Q.ptt.capture) return;
      Q.ptt.capture = true;
      ptt.classList.add('capturing');
      ptt.textContent = 'Press a key...';
      const cleanup = function () {
        Q.ptt.capture = false;
        ptt.classList.remove('capturing');
        document.removeEventListener('keydown', onKey, true);
        document.removeEventListener('mousedown', onMouse, true);
        if (pttCleanup === cleanup) pttCleanup = null;
      };
      const done = function (code) {
        cleanup();
        Q.setPttKey(code, { persist: false });
        updatePttButton();
        persistQuietly();
      };
      const onKey = function (e) {
        e.preventDefault();
        e.stopPropagation();
        if (e.code === 'Escape') { cleanup(); updatePttButton(); return; }
        done(e.code || 'KeyV');
      };
      const onMouse = function (e) {
        e.preventDefault();
        e.stopPropagation();
        done('Mouse' + (e.button + 1));
      };
      pttCleanup = cleanup;
      document.addEventListener('keydown', onKey, true);
      document.addEventListener('mousedown', onMouse, true);
    });
    const test = $('vs-test-output');
    if (test) test.addEventListener('click', testOutput);
    const cont = $('vs-continue');
    if (cont) cont.addEventListener('click', finishSetup);
  }

  Q.openVoiceSetup = function () {
    if (setupPromise) return setupPromise;
    initControls();
    setupPromise = new Promise(function (resolve) {
      setupResolve = resolve;
      const overlay = $('voice-setup');
      if (!overlay) { resolve(true); return; }
      document.body.classList.add('voice-setup-open');
      overlay.hidden = false;
      const mode = $('vs-mode');
      if (mode) mode.value = Q.micMode();
      updatePttButton();
      if (Q.syncVolumeControls) Q.syncVolumeControls();
      const signedIn = !!(Q.session && Q.session.user);
      saveStatus(signedIn ? 'Voice settings will be saved to your account.' : 'Sign in to save these voice settings to your account.');
      pill($('vs-mic-status'), micReady ? 'Connected' : 'Not connected', !!(micReady && Q.micStream));
      pill($('vs-output-status'), micReady ? outputLabel() : 'Not selected', false);
      const note = $('vs-mic-note');
      if (note && !micReady) note.textContent = 'Click Connect microphone and allow browser microphone access.';
      updateContinue();
      loadDevices().then(function () {
        if (micReady && Q.micStream) { outputChosen = true; startMeter(); }
        updatePttButton();
        updateContinue();
      });
    });
    return setupPromise;
  };
})();
