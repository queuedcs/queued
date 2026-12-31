/* Queued play: one queue screen, NA/EU/Asia, one friend slot (lobby voice), friends around, server state. */
(function () {
  'use strict';
  const Q = window.Q;

  function agentSvg(variant) {
    return '<svg class="agent-figure" viewBox="0 0 140 175" fill="none" aria-hidden="true">' +
      '<defs><linearGradient id="ag' + variant + '" x1="0" y1="0" x2="1" y2="1">' +
      '<stop stop-color="#7fb6f0"/><stop offset="1" stop-color="#2d547e"/></linearGradient></defs>' +
      '<ellipse cx="70" cy="166" rx="42" ry="7" fill="#7fb6f0" opacity=".14"/>' +
      '<path d="M50 38 L70 20 L90 38 L95 62 L84 76 L56 76 L45 62 Z" fill="url(#ag' + variant + ')" stroke="#a9ceee" stroke-width="1.5"/>' +
      '<path d="M55 46 L70 58 L85 46" stroke="#101722" stroke-width="4" stroke-linecap="round"/>' +
      '<path d="M56 78 L84 78 L96 120 L88 124 L82 104 L80 158 L60 158 L58 104 L52 124 L44 120 Z" fill="url(#ag' + variant + ')" stroke="#a9ceee" stroke-width="1.5"/>' +
      '<path d="M56 82 L36 96 L30 132 L42 134 L48 108 L55 100" fill="#3f6b9d" stroke="#a9ceee" stroke-width="1.5"/>' +
      '<path d="M84 82 L104 96 L110 132 L98 134 L92 108 L85 100" fill="#3f6b9d" stroke="#a9ceee" stroke-width="1.5"/>' +
      '<path d="M60 158 L58 170 L68 170 L70 158 M80 158 L82 170 L72 170 L70 158" fill="#2c4b6d" stroke="#a9ceee" stroke-width="1.2"/>' +
      '<path d="M70 88 L70 100 M64 94 L76 94" stroke="#d3e5f6" stroke-width="2"/>' +
      '</svg>';
  }

  const QUEUE_REGIONS = ['NA', 'EU', 'ASIA'];
  const REGION_LOCK_KEY = 'q-region-lock';
  const REGION_LOCK_TTL_MS = 12 * 3600 * 1000;

  const state = {
    user: null, config: {}, lobby: null, invites: [], friends: [], region: 'NA',
    allowedRegion: null, bestCity: '', bestPingMs: 0, denyTimer: null,
    locations: null, pinging: false,
    audioCtx: null, alertTimer: null, alertStopTimer: null, alertAudio: null, acceptFor: null, acceptTimer: null,
  };
  let ensuringLobby = null;

  const DEFAULT_ALERT_SRC = '/assets/audio/match-alert.mp3';
  const ALERT_DURATION_MS = 30000;
  const DEFAULT_ALERT_VOLUME = 100;

  function clampAlertVolume(value) {
    const n = Number(value);
    if (!isFinite(n)) return DEFAULT_ALERT_VOLUME;
    return Math.max(0, Math.min(100, Math.round(n)));
  }

  function alertVolume() {
    try {
      const raw = localStorage.getItem('q-alert-volume');
      return raw == null || raw === '' ? DEFAULT_ALERT_VOLUME : clampAlertVolume(raw);
    } catch (_) {
      return DEFAULT_ALERT_VOLUME;
    }
  }

  function saveAlertVolume(value) {
    const vol = clampAlertVolume(value);
    try { localStorage.setItem('q-alert-volume', String(vol)); } catch (_) {}
    return vol;
  }

  function applyAlertVolume(au) {
    const vol = alertVolume() / 100;
    if (au) { try { au.volume = vol; } catch (_) {} }
    return vol;
  }

  function initAudio() {
    try {
      if (!state.audioCtx) state.audioCtx = new (window.AudioContext || window.webkitAudioContext)();
      if (state.audioCtx.state === 'suspended') state.audioCtx.resume();
    } catch (_) {}
  }

  function beep(level) {
    const ctx = state.audioCtx;
    if (!ctx) return;
    const vol = level == null ? alertVolume() : clampAlertVolume(level);
    if (vol <= 0) return;
    const peak = Math.max(0.0001, 0.22 * vol / 100);
    [0, 0.22].forEach(function (offset, i) {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'triangle';
      osc.frequency.value = i ? 1180 : 880;
      gain.gain.setValueAtTime(0.0001, ctx.currentTime + offset);
      gain.gain.exponentialRampToValueAtTime(peak, ctx.currentTime + offset + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + offset + 0.18);
      osc.connect(gain); gain.connect(ctx.destination);
      osc.start(ctx.currentTime + offset); osc.stop(ctx.currentTime + offset + 0.2);
    });
  }

  function customAlertSrc() {
    try { return localStorage.getItem('q-alert-sound') || ''; } catch (_) { return ''; }
  }

  function ensureAlertAudio(src) {
    if (!state.alertAudio) {
      state.alertAudio = new Audio();
      state.alertAudio.preload = 'auto';
    }
    if (src && state.alertAudio.getAttribute('src') !== src) state.alertAudio.src = src;
    applyAlertVolume(state.alertAudio);
    return state.alertAudio;
  }

  function playAlert() {
    try { if (localStorage.getItem('q-alert-muted') === '1') return; } catch (_) {}
    const custom = customAlertSrc();
    const src = custom || DEFAULT_ALERT_SRC;
    try {
      const au = ensureAlertAudio(src);
      applyAlertVolume(au);
      try { au.currentTime = 0; } catch (_) {}
      const p = au.play();
      if (p && p.catch) p.catch(function () { if (!custom) beep(); });
      return;
    } catch (_) {}
    if (!custom) beep();
  }

  function startAlert() {
    stopAlert();
    playAlert();
    // Default alert is a 30s track (8s alert / 2s gap, three pulses); custom clips still repeat every 2.5s.
    if (customAlertSrc()) state.alertTimer = setInterval(playAlert, 2500);
    state.alertStopTimer = setTimeout(stopAlert, ALERT_DURATION_MS);
  }

  function stopAlert() {
    if (state.alertTimer) clearInterval(state.alertTimer);
    state.alertTimer = null;
    if (state.alertStopTimer) clearTimeout(state.alertStopTimer);
    state.alertStopTimer = null;
    if (state.alertAudio) {
      try { state.alertAudio.pause(); } catch (_) {}
      try { state.alertAudio.currentTime = 0; } catch (_) {}
    }
  }

  function regionLabel(code) {
    const names = (state.config && state.config.regionNames) || {};
    return names[code] || code || 'NA';
  }

  function showAccept(l) {
    if (state.acceptFor === l.match_id) return;
    state.acceptFor = l.match_id;
    const old = document.getElementById('accept-overlay');
    if (old) old.remove();
    const box = document.createElement('div');
    box.className = 'accept-overlay';
    box.id = 'accept-overlay';
    box.innerHTML = '<div class="accept-panel">' +
      '<div class="eyebrow">Match found</div><h2>Accept match</h2>' +
      '<p class="tiny muted"><strong>' + Q.esc(l.region) + ' · ' + Q.esc(regionLabel(l.region)) + '</strong> · ' +
        Q.esc(String(l.mode || '').toUpperCase()) + '</p>' +
      '<p class="tiny muted">Make sure your queue region is set to ' + Q.esc(l.region) + ' before you connect.</p>' +
      '<div class="accept-clock" id="accept-clock">30</div>' +
      '<div style="display:flex;gap:10px;justify-content:center;flex-wrap:wrap">' +
        '<button class="btn btn-primary accept-btn" id="accept-btn">Accept match</button>' +
        '<button class="btn btn-ghost" id="decline-btn">Decline</button></div></div>';
    document.body.appendChild(box);
    document.getElementById('accept-btn').addEventListener('click', async function () {
      stopAlert();
      const btn = this;
      if (btn) btn.disabled = true;
      try {
        await Q.post('/api/matches/' + encodeURIComponent(l.match_id) + '/accept', {});
        location.href = '/match/' + encodeURIComponent(l.match_id);
      } catch (e) {
        Q.toast(e.message || 'Could not accept the match', true);
        if (state.acceptTimer) { clearInterval(state.acceptTimer); state.acceptTimer = null; }
        box.remove();
        state.acceptFor = null;
        await loadLobby(true);
      }
    });
    document.getElementById('decline-btn').addEventListener('click', async function () {
      stopAlert();
      const btn = this;
      if (btn) btn.disabled = true;
      if (state.acceptTimer) { clearInterval(state.acceptTimer); state.acceptTimer = null; }
      try {
        await Q.post('/api/matches/' + encodeURIComponent(l.match_id) + '/decline', {});
      } catch (e) {
        Q.toast(e.message || 'Could not decline the match', true);
      }
      box.remove();
      state.acceptFor = null;
      await loadLobby(true);
    });
    initAudio();
    startAlert();
    let left = 30;
    state.acceptTimer = setInterval(function () {
      left -= 1;
      const c = document.getElementById('accept-clock');
      if (c) c.textContent = left > 0 ? String(left) : 'Expired';
      if (left <= 0) {
        clearInterval(state.acceptTimer);
        state.acceptTimer = null;
        const acc = document.getElementById('accept-btn');
        if (acc) acc.disabled = true;
        stopAlert();
      }
    }, 1000);
  }

  function $(id) { return document.getElementById(id); }

  let scene = (function () { try { return localStorage.getItem('q-play-scene') || 'tactical'; } catch (_) { return 'tactical'; } })();

  function scenePresets() {
    // Every backdrop (including Cache) can be used as the queue screen background.
    const shots = (state.config.backdrops || []).filter(function (b) {
      return !!b.image;
    });
    return [{ id: 'tactical', label: 'No scene' }].concat(shots.map(function (b) {
      return { id: b.image, label: b.city + (b.site ? ' · ' + b.site : ''), image: b.image };
    }));
  }

  function applyScene() {
    const stage = $('stage');
    if (!stage) return;
    if (!scenePresets().some(function (p) { return p.id === scene; })) scene = 'tactical';
    const isCache = scene !== 'tactical' && String(scene).indexOf('cache-b') >= 0;
    if (scene === 'tactical') {
      stage.classList.remove('has-scene');
      stage.classList.remove('scene-cache');
      stage.style.removeProperty('--scene-img');
    } else {
      stage.classList.add('has-scene');
      stage.classList.toggle('scene-cache', isCache);
      stage.style.setProperty('--scene-img', 'url(' + scene + ')');
    }
    document.querySelectorAll('#scene-picks [data-scene]').forEach(function (b) {
      b.classList.toggle('active', b.dataset.scene === scene);
    });
  }

  function renderScenes() {
    const box = $('scene-picks');
    if (!box) return;
    box.innerHTML = scenePresets().map(function (p) {
      return '<button type="button" class="scene-dot' + (p.image ? '' : ' tactical') + '" data-scene="' + Q.esc(p.id) + '" title="' + Q.esc(p.label) + '" aria-label="' + Q.esc(p.label) + '"' +
        (p.image ? ' style="background-image:url(' + Q.esc(p.image) + ')"' : '') + '></button>';
    }).join('');
    box.querySelectorAll('[data-scene]').forEach(function (b) {
      b.addEventListener('click', function () {
        scene = b.dataset.scene;
        try { localStorage.setItem('q-play-scene', scene); } catch (_) {}
        applyScene();
      });
    });
    applyScene();
  }

  function notice(msg, warn) {
    $('notice').innerHTML = msg ? '<div class="notice' + (warn ? ' warn' : '') + '">' + Q.esc(msg) + '</div>' : '';
  }

  function hostId() { return state.user && state.user.steamid64; }

  function renderAgent(slotId, figId, nameId, statusId, agent, ready) {
    const slot = $(slotId);
    if (agent) {
      slot.className = 'agent-slot filled';
      slot.setAttribute('data-player-id', agent.steamid64 || '');
      slot.setAttribute('data-player-name', agent.display_name || '');
      const av = agent.avatar
        ? '<span class="avatar-box queue-pfp ' + Q.esc(agent.frame || 'frame-none') + '"><img src="' + Q.esc(agent.avatar) + '" alt=""></span>'
        : agentSvg(slotId === 'slot-host' ? 'h' : 'g');
      $(figId).innerHTML = '<span class="figure-with-level">' +
        Q.voiceAvatar(av, agent.steamid64, agent.avatar ? '' : 'figure') +
        Q.rankLevel(agent, 'rank-level-md') + '</span>';
      $(nameId).textContent = agent.display_name;
      $(statusId).innerHTML = '<span class="ready-dot' + (ready ? ' on' : '') + '"></span>' +
        (ready ? 'QUEUED · ' : 'Waiting · ') + Q.esc(agent.rank || 'Unranked');
    }
  }

  function renderGuestEmpty() {
    const can = !!(state.user && state.user.hasPlus);
    $('slot-guest').className = 'agent-slot empty waiting clickable';
    $('slot-guest').removeAttribute('data-player-id');
    $('slot-guest').removeAttribute('data-player-name');
    $('figure-guest').innerHTML = '<span class="queue-avatar queue-avatar-empty" aria-hidden="true">+</span>';
    $('name-guest').textContent = can ? 'Invite friend' : 'Open slot';
    $('status-guest').textContent = can ? 'Click to pick an online friend' : 'Plus unlocks the friend slot';
  }

  function renderPlayFriends() {
    const box = $('play-friends');
    if (!box) return;
    if (!state.friends.length) {
      box.innerHTML = '<div class="empty"><strong>No friends yet</strong>Add players by vanity URL, QID or SteamID64 on the Friends page.</div>';
      return;
    }
    box.innerHTML = state.friends.map(function (f) {
      const online = !!f.online;
      const label = online ? 'Online' : 'Offline';
      return '<div class="friend-row" data-player-id="' + Q.esc(f.steamid64 || '') + '" data-player-name="' + Q.esc(Q.nameOf(f)) + '">' + Q.voiceAvatar(Q.avatarOf(f, 32), f.steamid64, 'sm') +
        '<div class="friend-main"><strong class="friend-name-line">' + Q.esc(Q.nameOf(f)) + Q.rankLevel(f, 'rank-level-xs') + '</strong>' +
        '<span class="tiny muted"><span class="friend-state ' + (online ? 'online' : 'offline') + '">' + Q.esc(f.state || label) + '</span></span></div>' +
        '<span class="friend-presence-dot ' + (online ? 'online' : 'offline') + '" title="' + label + '" aria-label="' + label + '"></span></div>';
    }).join('');
  }

  function renderInviteList() {
    const card = $('invites-card');
    const box = $('lobby-invite-list');
    if (!card || !box) return;
    card.hidden = !state.invites.length;
    if (!state.invites.length) { box.innerHTML = ''; return; }
    box.innerHTML = state.invites.map(function (v) {
      return '<div class="friend-row" data-player-id="' + Q.esc((v.host && v.host.steamid64) || '') + '" data-player-name="' + Q.esc(Q.nameOf(v.host)) + '">' + Q.avatarOf(v.host, 36) +
        '<div class="friend-main"><strong>' + Q.esc(Q.nameOf(v.host)) + '</strong>' +
        '<span class="tiny muted">' + Q.esc(v.region) + ' · ' + Q.esc(v.mode.toUpperCase()) + ' · ' + Q.timeAgo(v.createdAt) + '</span></div>' +
        '<div class="friend-actions">' +
          '<button class="btn btn-sm btn-primary" data-accept="' + Q.esc(v.id) + '" data-lobby="' + Q.esc(v.lobbyId) + '">Join</button>' +
          '<button class="btn btn-sm btn-ghost" data-decline="' + Q.esc(v.id) + '" data-lobby="' + Q.esc(v.lobbyId) + '">Decline</button>' +
        '</div></div>';
    }).join('');
    box.querySelectorAll('[data-accept]').forEach(function (b) {
      b.addEventListener('click', function () { act('accept-invite', { inviteId: b.dataset.accept }, b.dataset.lobby); });
    });
    box.querySelectorAll('[data-decline]').forEach(function (b) {
      b.addEventListener('click', function () { act('decline-invite', { inviteId: b.dataset.decline }, b.dataset.lobby); });
    });
  }

  function openFriendPicker() {
    if (!state.lobby || state.lobby.host !== hostId()) return;
    if (['waiting', 'ready'].indexOf(state.lobby.state) < 0) { Q.toast('Your lobby is already in a match', true); return; }
    if (state.lobby.guest) { Q.toast('Your friend slot is filled'); return; }
    if (state.lobby.pendingInvite) { Q.toast('An invite is already pending'); return; }
    if (!state.user.hasPlus) {
      Q.openModal('Invite a friend', '<p>Inviting a friend needs Queued Plus.</p><a class="btn btn-primary" href="/upgrade">See Plus</a>');
      return;
    }
    const list = state.friends.filter(function (f) { return f.online; });
    const html = list.length
      ? list.map(function (f) {
          return '<div class="friend-row" data-player-id="' + Q.esc(f.steamid64 || '') + '" data-player-name="' + Q.esc(Q.nameOf(f)) + '">' + Q.avatarOf(f, 36) +
            '<div class="friend-main"><strong>' + Q.esc(Q.nameOf(f)) + '</strong>' +
            '<span class="tiny muted">' + Q.esc(f.state || 'Online') + '</span></div>' +
            '<button class="btn btn-sm btn-primary" data-pick="' + Q.esc(f.steamid64) + '">Invite</button></div>';
        }).join('')
      : '<div class="empty"><strong>No friends online right now</strong>Only online accepted friends can be invited. Add or find friends on the Friends page.<div style="margin-top:12px"><a class="btn btn-sm" href="/friends">Open friends</a></div></div>';
    const modal = Q.openModal('Invite a friend', html);
    modal.el.querySelectorAll('[data-pick]').forEach(function (b) {
      b.addEventListener('click', async function () {
        try {
          await Q.post('/api/lobby/' + encodeURIComponent(state.lobby.id), { action: 'invite', to: b.dataset.pick });
          modal.close();
          Q.toast('Invite sent');
          await loadLobby(true);
        } catch (e) { Q.toast(e.message, true); }
      });
    });
  }

  function ensureLobby() {
    if (state.lobby) return Promise.resolve(true);
    if (ensuringLobby) return ensuringLobby;
    ensuringLobby = (async function () {
      try {
        await Q.post('/api/lobby', { region: state.region, mode: 'solo', mapPrefs: [] });
        await loadLobby(true);
        return !!state.lobby;
      } catch (e) {
        showAccessBoxIfNeeded(e);
        notice(e.message, true);
        return false;
      } finally {
        ensuringLobby = null;
      }
    })();
    return ensuringLobby;
  }

  function showAccessBoxIfNeeded(e) {
    if (!e || !e.data || !e.data.accessRequired) return;
    state.locked = true;
    const rb = $('referral-box');
    if (rb) rb.hidden = false;
    renderQueueButton(state.lobby);
  }

  function lobbyVoicePeer(l) {
    if (!l || !l.guest) return null;
    if (l.host === hostId()) return l.guestAgent || null;
    if (l.guest === hostId()) return l.hostAgent || null;
    return null;
  }

  function updateLobbyVoiceButton() {
    const b = $('voice-btn');
    if (!b) return;
    const active = !!(Q.voiceActive && Q.voiceActive());
    const connecting = !!(Q.voice && !Q.voice.disabled && !active);
    b.textContent = active ? 'Leave voice' : (connecting ? 'Connecting voice...' : 'Join voice');
  }

  function renderVoice(l) {
    const b = $('voice-btn');
    const mb = $('lobby-mute-btn');
    const target = lobbyVoicePeer(l);
    // Once a match is found the Play page shows the accept overlay; pre-game
    // all-player lobby voice takes over in the match room.
    if (!l || !l.guest || !target || l.state === 'found') {
      if (b) b.hidden = true;
      if (mb) mb.hidden = true;
      if (Q.voiceActive && Q.voiceActive()) Q.stopVoice();
      return;
    }
    if (b) {
      b.hidden = false;
      updateLobbyVoiceButton();
    }
    // Mute the other person in the lobby: host -> guest, guest -> host.
    if (mb) {
      mb.hidden = false;
      mb.dataset.sid = target.steamid64;
      mb.dataset.name = target.display_name || 'Player';
      const muted = Q.isPeerMuted && Q.isPeerMuted(target.steamid64);
      mb.textContent = (muted ? 'Unmute ' : 'Mute ') + (target.display_name || 'Player');
      mb.classList.toggle('btn-primary', muted);
    }
    // Lobby voice is automatic after the Play voice check: every player in the
    // lobby is connected and can talk. Leave voice / Join voice remains available.
    if (Q.syncVoicePeers && Q.voice && Q.voice.readyForAuto && !Q.voice.disabled) {
      Q.syncVoicePeers([target.steamid64]).then(function () {
        updateLobbyVoiceButton();
      }).catch(function () {});
    }
  }

  function queueOpen(code) {
    const cfg = state.config || {};
    if (Array.isArray(cfg.openRegions)) return cfg.openRegions.indexOf(code) >= 0;
    return !!cfg.matchmakingOpen;
  }

  function renderMatchStatus() {
    const text = $('server-status-text');
    const card = $('server-status-card');
    const cfg = state.config || {};
    const openRegions = Array.isArray(cfg.openRegions) ? cfg.openRegions : [];
    const live = !!cfg.matchmakingOpen;
    if (card) {
      card.classList.toggle('on', live);
      card.classList.toggle('off', !live);
      card.setAttribute('aria-label', 'Server status: ' + (live ? 'live, queueing open' : 'offline, queueing closed'));
    }
    if (text) text.textContent = live ? 'Queueing is open.' : 'Queueing is closed.';
    const mm = $('mm-open');
    if (mm) {
      mm.textContent = live
        ? ('Open' + (openRegions.length ? ' · ' + openRegions.join(', ') : ''))
        : (cfg.serverAddr || cfg.serverMode === 'dathost' || cfg.serverMode === 'mixed' ? 'Closed by host' : 'Closed. Waiting for a live server');
    }
  }

  async function loadLocations() {
    if (state.locations) return state.locations;
    try {
      state.locations = await Q.get('/api/locations');
    } catch (_) {
      state.locations = null;
    }
    return state.locations;
  }

  function setPingStatus(text, title) {
    const el = $('ping-status');
    if (!el) return;
    el.textContent = text;
    el.title = title || '';
  }

  async function runPingTest(manual) {
    if (!state.user || state.pinging) return;
    if (!Q.pingDathostLocations) { setPingStatus('Unavailable'); return; }
    const data = await loadLocations();
    const groups = (data && data.regions) || {};
    const locs = [];
    QUEUE_REGIONS.forEach(function (rg) {
      (Array.isArray(groups[rg]) ? groups[rg] : []).forEach(function (loc) {
        locs.push(Object.assign({}, loc, { region: loc.region || rg }));
      });
    });
    if (!locs.length) {
      setPingStatus('No locations available');
      return;
    }
    state.pinging = true;
    const btn = $('ping-test');
    if (btn) btn.disabled = true;
    setPingStatus('Testing ' + locs.length + ' locations…');
    try {
      const results = await Q.pingDathostLocations(locs, { samples: 5, timeoutMs: 6000 });
      if (!results.length) {
        setPingStatus('Ping test failed');
        if (manual) Q.toast('Ping test failed — WebSocket access to DatHost locations was blocked', true);
        return;
      }
      const locRegion = {};
      locs.forEach(function (l) { locRegion[l.id] = l.region; });
      const byRegion = {};
      results.forEach(function (r) {
        const rg = r.region || locRegion[r.location] || '';
        if (QUEUE_REGIONS.indexOf(rg) < 0) return;
        r.region = rg;
        (byRegion[rg] = byRegion[rg] || []).push({ location: r.location, pingMs: r.pingMs });
      });
      for (const rg of Object.keys(byRegion)) {
        try {
          await Q.post('/api/pings', { region: rg, pings: byRegion[rg] });
        } catch (e) {
          if (manual) Q.toast(e.message, true);
        }
      }
      const best = results[0];
      const allowed = best.region || locRegion[best.location] || state.region;
      state.allowedRegion = allowed;
      state.bestCity = best.city;
      state.bestPingMs = best.pingMs;
      saveStoredRegionLock(allowed, best.city, best.pingMs);
      setPingStatus(
        'Best: ' + best.city + ' · ' + best.pingMs + ' ms',
        results.slice(0, 15).map(function (r) { return r.city + ' ' + r.pingMs + ' ms'; }).join(' · ')
      );
      const locEl = $('match-location');
      if (locEl) locEl.textContent = 'Auto · ' + best.city + ' best for you';
      // The fastest location decides the only allowed queue region.
      renderRegion();
      const inFinding = !!(state.lobby && state.lobby.state === 'finding');
      let moved = false;
      if (state.region !== allowed && !inFinding) {
        await changeRegionTo(allowed);
        moved = true;
      }
      if (manual || moved) {
        Q.toast('Queue region locked to ' + allowed + ' — best ping: ' + best.city + ' · ' + best.pingMs + ' ms');
      }
    } catch (_) {
      setPingStatus('Ping test failed');
    } finally {
      state.pinging = false;
      if (btn) btn.disabled = false;
    }
  }

  function renderWebAppCard() {
    const note = $('webapp-note');
    const btn = $('open-webapp-btn');
    const status = $('webapp-status');
    if (Q.isWebAppWindow && Q.isWebAppWindow()) {
      if (note) note.textContent = 'You are in the Queued web app window.';
      if (btn) btn.hidden = true;
      if (status) status.textContent = 'Web app window active';
      return;
    }
    if (note) note.textContent = 'No download, no install, no EXE. Opens in its own window in any browser.';
    if (status) status.textContent = '';
  }

  function renderPlayElo() {
    const card = $('play-elo-card');
    const val = $('play-elo-value');
    const meta = $('play-elo-meta');
    if (!card || !val) return;
    const u = state.user || {};
    const elo = Number(u.elo);
    if (!u.steamid64 || u.elo == null || !isFinite(elo)) {
      val.textContent = '—';
      if (meta) meta.textContent = 'Sign in to view ELO';
      card.style.removeProperty('--elo-color');
      return;
    }
    const color = /^#[0-9a-fA-F]{6}$/.test(u.rankColor || '') ? u.rankColor : '#7fb6f0';
    card.style.setProperty('--elo-color', color);
    val.textContent = Q.fmt(elo);
    const peak = Number(u.peak_elo);
    if (meta) meta.textContent = isFinite(peak) && peak > 0 && u.peak_elo != null ? 'Peak ' + Q.fmt(peak) + ' ELO' : 'Your exact ladder ELO';
  }

  function loadStoredRegionLock() {
    try {
      const raw = JSON.parse(localStorage.getItem(REGION_LOCK_KEY) || 'null');
      if (raw && QUEUE_REGIONS.indexOf(raw.region) >= 0 && raw.at && Date.now() - raw.at < REGION_LOCK_TTL_MS) {
        state.allowedRegion = raw.region;
        state.bestCity = raw.city || '';
        state.bestPingMs = raw.pingMs || 0;
        return;
      }
    } catch (_) {}
    state.allowedRegion = null;
    state.bestCity = '';
    state.bestPingMs = 0;
  }

  function saveStoredRegionLock(region, city, pingMs) {
    try {
      localStorage.setItem(REGION_LOCK_KEY, JSON.stringify({ region: region, city: city, pingMs: pingMs, at: Date.now() }));
    } catch (_) {}
  }

  function renderRegion() {
    const el = $('my-region');
    const lockedRegion = state.allowedRegion;
    const lockTip = lockedRegion
      ? 'Locked to ' + lockedRegion + (state.bestCity ? ' — best ping: ' + state.bestCity + ' · ' + state.bestPingMs + ' ms' : '')
      : '';
    if (el) {
      const code = (state.lobby && state.lobby.region) || state.region || 'NA';
      el.textContent = code + ' · ' + regionLabel(code);
    }
    document.querySelectorAll('#region-seg button').forEach(function (x) {
      x.classList.toggle('active', x.dataset.v === state.region);
      const locked = !!(lockedRegion && x.dataset.v !== lockedRegion);
      x.classList.toggle('region-locked', locked);
      x.setAttribute('aria-disabled', locked ? 'true' : 'false');
      if (locked) {
        x.title = lockTip;
      } else {
        x.removeAttribute('title');
      }
    });
  }

  function denyRegionSwitch(btn) {
    const seg = $('region-seg');
    if (seg) {
      seg.classList.remove('region-deny');
      if (btn) btn.classList.remove('region-deny-btn');
      void seg.offsetWidth;
      seg.classList.add('region-deny');
      if (btn) btn.classList.add('region-deny-btn');
      if (state.denyTimer) clearTimeout(state.denyTimer);
      state.denyTimer = setTimeout(function () {
        seg.classList.remove('region-deny');
        if (btn) btn.classList.remove('region-deny-btn');
        state.denyTimer = null;
      }, 650);
    }
    const where = state.allowedRegion || state.region;
    const best = state.bestCity ? ' — best ping: ' + state.bestCity + ' · ' + state.bestPingMs + ' ms' : '';
    Q.toast('Queue region locked to ' + where + best + '. High ping hurts your team.', true);
  }

  async function changeRegionTo(v) {
    if (QUEUE_REGIONS.indexOf(v) < 0) return false;
    state.region = v;
    renderRegion();
    if (state.user) {
      try {
        await Q.post('/api/profile', { region: v });
        state.user.region = v;
        if (Q.session.user) Q.session.user.region = v;
      } catch (e) { notice(e.message, true); return false; }
    }
    if (state.lobby) await loadLobby(true);
    renderRegion();
    return true;
  }

  function renderQueueButton(l) {
    const qbtn = $('ready-btn');
    if (!qbtn) return;
    const isHost = l && l.host === hostId();
    const ready = l ? (isHost ? l.host_ready : l.guest_ready) : false;
    const guestInLobby = !!(l && l.guest);
    const inMatch = !!(l && l.state === 'found' && l.match_id);
    const region = (l && l.region) || state.region || 'NA';
    const openForRegion = queueOpen(region);
    const searching = !!l && l.state === 'finding';
    // Solo: the host's Queue up starts the search. Duo: both the host and the invited
    // friend must ready up; the pair is then matched together and stays on one team.
    const queued = guestInLobby ? searching : (searching || (!!ready && openForRegion));
    const waitingForFriend = guestInLobby && !!ready && !searching;
    const branded = queued && !inMatch;
    qbtn.hidden = !state.user;
    let qlabel, qdisabled;
    if (state.locked && !l) { qlabel = 'Queue up'; qdisabled = true; }
    else if (inMatch) { qlabel = 'In match'; qdisabled = true; }
    else if (queued) { qlabel = 'QUEUED'; qdisabled = true; }
    else if (waitingForFriend) { qlabel = 'Waiting for friend'; qdisabled = true; }
    else {
      qlabel = 'Queue up';
      const member = !l || isHost || !!l.guest;
      qdisabled = !member || !openForRegion;
    }
    if (branded) {
      qbtn.innerHTML = '<span class="q-brand-mark" aria-hidden="true">Q</span><span class="q-brand-word">UEUED</span>';
      qbtn.setAttribute('aria-label', 'Queued');
    } else {
      qbtn.textContent = qlabel;
      qbtn.removeAttribute('aria-label');
    }
    qbtn.classList.toggle('queue-brand', branded);
    qbtn.disabled = qdisabled;
    qbtn.title = (state.locked && !l)
      ? 'Enter an access code to unlock queueing.'
      : ((!queued && !inMatch && !openForRegion) ? 'Queueing is closed until the owner opens servers.' : '');
    return { inQueue: queued, inMatch: inMatch, guestInLobby: guestInLobby };
  }

  function renderLobby() {
    const l = state.lobby;
    const isHost = l && l.host === hostId();
    renderRegion();
    renderMatchStatus();
    const qs = renderQueueButton(l);
    // Leave queue is only actionable while actually queued (or to exit a duo lobby).
    const leaveBtn = $('leave-btn');
    const canLeave = !!l && !qs.inMatch && (qs.inQueue || qs.guestInLobby);
    leaveBtn.hidden = !canLeave;
    leaveBtn.disabled = !canLeave;
    leaveBtn.textContent = qs.guestInLobby ? 'Leave lobby' : 'Leave queue';
    $('invite-btn').hidden = !state.user;

    if (!l) {
      $('invite-btn').disabled = true;
      renderAgent('slot-host', 'figure-host', 'name-host', 'status-host', state.user, false);
      renderGuestEmpty();
      $('search-timer').textContent = 'Not searching';
      renderPlayFriends();
      renderInviteList();
      renderVoice(null);
      return;
    }

    renderAgent('slot-host', 'figure-host', 'name-host', 'status-host', l.hostAgent, !!l.host_ready);
    if (l.guestAgent) {
      renderAgent('slot-guest', 'figure-guest', 'name-guest', 'status-guest', l.guestAgent, !!l.guest_ready);
    } else if (l.pendingInvite) {
      $('slot-guest').className = 'agent-slot filled waiting clickable';
      $('slot-guest').setAttribute('data-player-id', l.pendingInvite.steamid64 || '');
      $('slot-guest').setAttribute('data-player-name', Q.nameOf(l.pendingInvite));
      $('figure-guest').innerHTML = '<span class="figure-with-level">' + (l.pendingInvite.avatar
        ? '<span class="avatar-box queue-pfp ' + Q.esc(l.pendingInvite.frame || 'frame-none') + '" data-player-id="' + Q.esc(l.pendingInvite.steamid64 || '') + '" data-player-name="' + Q.esc(Q.nameOf(l.pendingInvite)) + '"><img src="' + Q.esc(l.pendingInvite.avatar) + '" alt=""></span>'
        : agentSvg('x')) + Q.rankLevel(l.pendingInvite, 'rank-level-md') + '</span>';
      $('name-guest').textContent = l.pendingInvite.display_name;
      $('status-guest').textContent = 'Invite sent · waiting for accept';
    } else {
      renderGuestEmpty();
    }

    const inMatch = l.state === 'found' && !!l.match_id;
    $('invite-btn').disabled = inMatch || !isHost || !!l.guest || !!l.pendingInvite || ['waiting', 'ready'].indexOf(l.state) < 0;
    if (l.state === 'finding' && l.search_started_at) {
      $('search-timer').textContent = Math.max(0, Math.floor(Date.now() / 1000) - l.search_started_at) + 's searching';
    } else {
      $('search-timer').textContent = 'Not searching';
    }
    const overlay = document.getElementById('accept-overlay');
    if (inMatch && l.matchState === 'accepting') {
      notice('Match found. Accept within 30 seconds.');
      showAccept(l);
    } else if (inMatch) {
      // Already formed and past the accept step: never show a stale Accept overlay.
      $('notice').innerHTML = '<div class="notice">Your match is in progress. <a href="/match/' +
        encodeURIComponent(l.match_id) + '">Open match room</a></div>';
      if (overlay) overlay.remove();
      state.acceptFor = null;
      if (state.acceptTimer) { clearInterval(state.acceptTimer); state.acceptTimer = null; }
      stopAlert();
    } else {
      notice('');
      if (overlay) overlay.remove();
      state.acceptFor = null;
      if (state.acceptTimer) { clearInterval(state.acceptTimer); state.acceptTimer = null; }
      stopAlert();
    }
    renderPlayFriends();
    renderInviteList();
    renderVoice(l);
    if (Q.applyVoiceSpeaking) Q.applyVoiceSpeaking();
  }

  async function loadLobby(silent) {
    try {
      const d = await Q.get('/api/lobby');
      state.lobby = d.lobby || null;
      state.invites = d.invites || [];
      if (typeof d.matchmakingOpen === 'boolean') state.config.matchmakingOpen = d.matchmakingOpen;
      if (Array.isArray(d.openRegions)) state.config.openRegions = d.openRegions;
      if (typeof d.serverAddr === 'string') state.config.serverAddr = d.serverAddr;
      if (typeof d.serverMode === 'string') state.config.serverMode = d.serverMode;
      renderLobby();
    } catch (e) {
      if (!silent) notice(e.message, true);
    }
  }

  async function loadFriends() {
    try {
      const d = await Q.get('/api/friends');
      state.friends = d.accepted || [];
      renderPlayFriends();
    } catch (_) {}
  }

  async function act(action, extra, id) {
    const target = id || (state.lobby && state.lobby.id);
    if (!target) return;
    try {
      const d = await Q.post('/api/lobby/' + encodeURIComponent(target), Object.assign({ action: action }, extra || {}));
      if (d.lobby) state.lobby = d.lobby;
      if (action === 'leave' || action === 'cancel') state.lobby = null;
      notice('');
      if (action === 'leave' || action === 'cancel') {
        renderLobby();
        // Leaving the queue returns you to a fresh waiting lobby with the Queue up button.
        if (state.user && !state.locked) await ensureLobby();
        else loadLobby(true);
      } else {
        renderLobby();
        loadLobby(true);
      }
    } catch (e) {
      showAccessBoxIfNeeded(e);
      notice(e.message, true);
      renderMatchStatus();
    }
  }

  function initControls() {
    document.querySelectorAll('#region-seg button').forEach(function (b) {
      b.addEventListener('click', async function () {
        if (state.lobby && state.lobby.state === 'finding') {
          Q.toast('Leave the search to change region', true);
          renderRegion();
          return;
        }
        const want = b.dataset.v;
        if (state.allowedRegion && want !== state.allowedRegion) {
          denyRegionSwitch(b);
          return;
        }
        if (!(await changeRegionTo(want))) return;
        setPingStatus('Not tested');
        const locEl = $('match-location');
        if (locEl) locEl.textContent = 'Auto (lowest avg ping)';
        if (state.user && !state.locked) runPingTest(false);
      });
    });
    const pingBtn = $('ping-test');
    if (pingBtn) pingBtn.addEventListener('click', function () { runPingTest(true); });
    const referralInput = $('referral-code');
    const referralBtn = $('referral-save');
    async function submitReferral() {
      if (!referralInput || !referralBtn || referralBtn.disabled) return;
      const code = referralInput.value.trim();
      const msg = $('referral-msg');
      if (!code) { msg.textContent = 'Enter an access code first.'; referralInput.focus(); return; }
      const oldLabel = referralBtn.textContent;
      referralBtn.disabled = true;
      referralBtn.textContent = 'Checking...';
      msg.textContent = '';
      try {
        const d = await Q.post('/api/referral', { code: code });
        state.user = d.user;
        Q.session.user = d.user;
        state.locked = false;
        $('referral-box').hidden = true;
        msg.textContent = '';
        Q.toast('Queueing unlocked — queue up once to activate your own access code');
        await ensureLobby();
        renderLobby();
        runPingTest(false);
      } catch (e) {
        msg.textContent = e.message;
        Q.toast(e.message, true);
      } finally {
        referralBtn.disabled = false;
        referralBtn.textContent = oldLabel;
      }
    }
    if (referralBtn) referralBtn.addEventListener('click', submitReferral);
    if (referralInput) referralInput.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { e.preventDefault(); submitReferral(); }
    });
    $('alert-test').addEventListener('click', function () {
      initAudio();
      if (state.alertStopTimer) { stopAlert(); return; }
      startAlert();
    });
    const mute = $('alert-mute');
    if (mute) {
      try { mute.checked = localStorage.getItem('q-alert-muted') === '1'; } catch (_) {}
      mute.addEventListener('change', function () {
        try { localStorage.setItem('q-alert-muted', mute.checked ? '1' : '0'); } catch (_) {}
        if (mute.checked) stopAlert();
      });
    }
    const alertVol = $('alert-volume');
    const alertVolVal = $('alert-volume-val');
    const renderAlertVolume = function (vol) {
      if (alertVol) {
        if (Number(alertVol.value) !== vol) alertVol.value = String(vol);
        alertVol.setAttribute('aria-valuetext', vol + '%');
      }
      if (alertVolVal) alertVolVal.textContent = vol + '%';
      if (state.alertAudio) { try { state.alertAudio.volume = vol / 100; } catch (_) {} }
    };
    if (alertVol) {
      renderAlertVolume(alertVolume());
      alertVol.addEventListener('input', function () { renderAlertVolume(saveAlertVolume(alertVol.value)); });
      alertVol.addEventListener('change', function () { renderAlertVolume(saveAlertVolume(alertVol.value)); });
    }
    $('alert-file').addEventListener('change', function (e) {
      const f = e.target.files && e.target.files[0];
      if (!f) return;
      if (f.size > 1500000) { Q.toast('Sound must be under 1.5 MB', true); e.target.value = ''; return; }
      const rd = new FileReader();
      rd.onload = function () {
        try { localStorage.setItem('q-alert-sound', rd.result); Q.toast('Alert sound saved in this browser'); }
        catch (_) { Q.toast('Could not save that sound', true); }
      };
      rd.readAsDataURL(f);
      e.target.value = '';
    });
    $('ready-btn').addEventListener('click', async function () {
      initAudio();
      if (!state.lobby) {
        const ok = await ensureLobby();
        if (!ok || !state.lobby) return;
      }
      if (state.lobby.state === 'finding') return;
      if (!queueOpen(state.lobby.region)) {
        notice('Queueing is closed until the owner opens servers.');
        renderMatchStatus();
        renderLobby();
        return;
      }
      const doReady = function () {
        if (state.lobby && state.lobby.state !== 'finding') act('ready', { ready: true });
      };
      if (!Q.micStream) { Q.micPrompt(doReady); return; }
      doReady();
    });
    $('leave-btn').addEventListener('click', function () {
      if (!state.lobby || this.hidden || this.disabled) return;
      act('leave');
    });
    const lobbyMute = $('lobby-mute-btn');
    if (lobbyMute) lobbyMute.addEventListener('click', function () {
      const sid = this.dataset.sid;
      if (!sid || !Q.togglePeerMute) return;
      const muted = Q.togglePeerMute(sid);
      const name = this.dataset.name || 'Player';
      this.textContent = (muted ? 'Unmute ' : 'Mute ') + name;
      this.classList.toggle('btn-primary', muted);
      Q.toast(muted ? 'Muted ' + name : 'Unmuted ' + name);
    });
    $('voice-btn').addEventListener('click', async function () {
      const l = state.lobby;
      const peer = lobbyVoicePeer(l);
      if (!peer) return;
      if (Q.voiceActive()) {
        Q.leaveVoice();
        this.textContent = 'Join voice';
        $('voice-status').textContent = '';
        return;
      }
      this.disabled = true;
      this.textContent = 'Connecting voice...';
      const ok = await Q.startVoice(peer.steamid64);
      this.disabled = false;
      if (ok) {
        this.textContent = 'Leave voice';
        $('voice-status').textContent = 'Voice: connecting';
      } else {
        this.textContent = 'Join voice';
        Q.toast('Could not start voice', true);
      }
    });
    const lobbyOutput = $('lobby-output');
    if (lobbyOutput) {
      lobbyOutput.addEventListener('change', function () { Q.setAudioOutput(lobbyOutput.value); });
      Q.refreshAudioDevices();
    }
    $('invite-btn').addEventListener('click', async function () {
      if (await ensureLobby()) openFriendPicker();
    });
    $('slot-guest').addEventListener('click', async function () {
      if ($('slot-guest').hasAttribute('data-player-id')) return;
      if (state.locked) { Q.toast('Unlock queueing with an access code first', true); return; }
      if (await ensureLobby()) openFriendPicker();
    });
  }

  async function init() {
    await Q.ready;
    state.user = Q.session.user;
    state.config = Q.session.config || {};
    state.region = (state.user && state.user.region) || 'NA';
    loadStoredRegionLock();
    if (state.allowedRegion && state.region !== state.allowedRegion) state.region = state.allowedRegion;
    // Play stays hidden until the real browser voice setup (mic + headset + check) finishes.
    if (Q.openVoiceSetup) {
      try { await Q.openVoiceSetup(); } catch (_) {}
    }
    const playShell = $('play-shell');
    if (playShell) playShell.hidden = false;
    // Keep the mic monitored in Play so the player's own PFP mic icon shows
    // whenever they talk — even queued solo with no one else in the lobby.
    if (state.user && Q.startLocalMonitor) Q.startLocalMonitor();
    renderRegion();
    renderMatchStatus();
    renderWebAppCard();
    renderPlayElo();
    const webAppBtn = $('open-webapp-btn');
    if (webAppBtn) webAppBtn.addEventListener('click', function () { if (Q.openWebApp) Q.openWebApp(); });
    Q.seasonBanner($('season-play'), { hype: 'Warm up in the lobby' });
    $('mic-banner').hidden = !!Q.micStream;
    $('mic-enable-banner').addEventListener('click', async function () {
      const ok = await Q.ensureMic();
      $('mic-banner').hidden = !!Q.micStream;
      if (ok && Q.startLocalMonitor) Q.startLocalMonitor();
      Q.toast(ok ? 'Microphone connected' : 'Microphone permission was not granted', !ok);
    });
    renderScenes();
    if (!state.user) {
      $('stage').hidden = true;
      $('play-lower').hidden = true;
      $('invites-card').hidden = true;
      $('referral-box').hidden = true;
      const auth = $('play-auth');
      auth.hidden = false;
      auth.innerHTML = '<div class="empty"><strong>Sign in with Steam to queue up</strong>' +
        'Your real Steam identity creates your queue and saves your stats.' +
        '<div style="margin-top:18px">' + Q.steamButton('Sign in through Steam', '/lobby') + '</div></div>';
      return;
    }
    const locked = !state.user.canMatchmake;
    state.locked = locked;
    $('referral-box').hidden = !locked;
    initControls();
    window.addEventListener('q-relationship-change', function () {
      loadFriends();
      loadLobby(true);
    });
    try { ensureAlertAudio(customAlertSrc() || DEFAULT_ALERT_SRC); } catch (_) {}
    await loadFriends();
    await loadLobby(true);
    if (state.allowedRegion && state.user.region !== state.allowedRegion && !(state.lobby && state.lobby.state === 'finding')) {
      await changeRegionTo(state.allowedRegion);
    }
    // One button flow: the lobby exists up front, and the main button is Queue up -> QUEUED.
    if (!locked && !state.lobby) await ensureLobby();
    if (!locked) runPingTest(false);
    setInterval(function () {
      if (document.visibilityState !== 'visible') return;
      loadLobby(true);
      loadFriends();
    }, 4000);
  }
  init();
})();
