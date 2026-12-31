/* Queued shared shell: navigation, persistent Steam identity, theme toggle, modal. */
(function () {
  'use strict';
  const Q = window.Q;
  const secretCodes = {};
  let secretSeq = 0;

  Q.mutedPlayers = Q.mutedPlayers || {};
  Q.blockedPlayers = Q.blockedPlayers || {};
  Q.isPlayerBlocked = function (sid) { return !!(sid && Q.blockedPlayers && Q.blockedPlayers[sid]); };

  // Persisted per-profile voice mute (shared by right-click menu, profile page and voice UI).
  Q.setPlayerMuted = async function (sid, muted) {
    if (!sid) return false;
    const d = await Q.post('/api/voice/mute', { steamid64: sid, muted: !!muted });
    const list = (d && Array.isArray(d.voiceMutes)) ? d.voiceMutes.slice() : Object.keys(Q.mutedPlayers || {});
    if (!d || !Array.isArray(d.voiceMutes)) {
      if (muted && list.indexOf(sid) < 0) list.push(sid);
      if (!muted) { const i = list.indexOf(sid); if (i >= 0) list.splice(i, 1); }
    }
    Q.mutedPlayers = {};
    list.forEach(function (x) { if (x) Q.mutedPlayers[x] = true; });
    if (Q.session && Q.session.user) Q.session.user.voiceMutes = list.slice();
    if (Q.applyOutputVolumes) Q.applyOutputVolumes();
    window.dispatchEvent(new CustomEvent('q-relationship-change', { detail: { steamid64: sid, muted: !!muted, blocked: false } }));
    return !!muted;
  };

  // Persisted per-profile block: cuts friendship/invites/messages/queueing together.
  Q.setPlayerBlocked = async function (sid, blocked) {
    if (!sid) return false;
    const d = await Q.post('/api/player/block', { steamid64: sid, blocked: !!blocked });
    const list = (d && Array.isArray(d.blockedPlayers)) ? d.blockedPlayers.slice() : [];
    Q.blockedPlayers = {};
    list.forEach(function (x) { if (x) Q.blockedPlayers[x] = true; });
    if (Q.session && Q.session.user) {
      Q.session.user.blockedPlayers = list.slice();
      if (d && d.pending) Q.session.pending = d.pending;
    }
    if (blocked && Q.stopVoice && Q.voice && Q.voiceActive && Q.voiceActive()) {
      try { Q.stopVoice(sid); } catch (_) {}
    }
    if (Q.applyOutputVolumes) Q.applyOutputVolumes();
    const badge = document.getElementById('q-friends-badge');
    const pend = (Q.session && Q.session.pending) || {};
    if (badge && !(pend.friendRequests || pend.lobbyInvites || pend.unreadMessages)) badge.remove();
    window.dispatchEvent(new CustomEvent('q-relationship-change', { detail: { steamid64: sid, blocked: !!blocked, muted: false } }));
    return !!blocked;
  };

  // Friend requests shared by the profile Add friend button and right-click player menu.
  Q.addFriend = async function (ident) {
    if (!ident) return { ok: false, status: '' };
    const d = await Q.post('/api/friends', { action: 'add', ident: String(ident) });
    const sid = (d && d.friend && d.friend.steamid64) || '';
    window.dispatchEvent(new CustomEvent('q-relationship-change', {
      detail: { steamid64: sid, blocked: false, muted: false, friend: true, friendStatus: d && d.status },
    }));
    return d;
  };

  Q.removeFriend = async function (sid) {
    if (!sid) return { ok: false };
    const d = await Q.post('/api/friends', { action: 'remove', steamid64: String(sid) });
    window.dispatchEvent(new CustomEvent('q-relationship-change', {
      detail: { steamid64: sid, blocked: false, muted: false, friend: true, friendStatus: 'removed' },
    }));
    return d;
  };

  function applyTheme(t, persist) {
    const v = t === 'light' ? 'light' : t === 'black' ? 'black' : 'dark';
    document.documentElement.setAttribute('data-theme', v);
    try { localStorage.setItem('q-theme', v); } catch (_) {}
    if (persist && Q.session && Q.session.user) {
      Q.post('/api/profile', { theme: v }).then(function (d) {
        if (d && d.user) Q.session.user = d.user;
      }).catch(function () {});
    }
  }
  Q.applyTheme = applyTheme;

  Q.steamButton = function (label, next, large, direct) {
    const target = next || '/lobby';
    // Sign in through Steam; queue access is unlocked separately with an access code.
    const href = direct
      ? '/api/auth/steam/login?next=' + encodeURIComponent(target)
      : '/signin?next=' + encodeURIComponent(target);
    return '<a class="btn btn-steam' + (large ? ' btn-lg' : '') + '" href="' + href + '">' +
      '<img src="/assets/steam.svg" alt="" width="22" height="22">' +
      '<span>' + Q.esc(label || 'Sign in through Steam') + '</span></a>';
  };

  Q.isWebAppWindow = function () {
    try { return new URLSearchParams(location.search).get('webapp') === '1'; } catch (_) { return false; }
  };

  // Same-origin popup window: identical session, cookies, sign-in and access-code gate.
  Q.openWebApp = function () {
    if (Q.isWebAppWindow()) {
      try { window.focus(); } catch (_) {}
      return null;
    }
    const w = 1280;
    const h = 860;
    const left = Math.max(0, Math.round(((window.screen && screen.availWidth) || w) / 2 - w / 2));
    const top = Math.max(0, Math.round(((window.screen && screen.availHeight) || h) / 2 - h / 2));
    const features = 'popup=yes,width=' + w + ',height=' + h + ',left=' + left + ',top=' + top + ',resizable=yes,scrollbars=yes';
    let win = null;
    try { win = window.open('/lobby?webapp=1', 'queued-webapp', features); } catch (_) {}
    if (win) {
      try { win.focus(); } catch (_) {}
      return win;
    }
    Q.toast('Pop-up blocked — allow pop-ups for Queued, then try Open web app again.', true);
    return null;
  };

  Q.nameOf = function (u) {
    if (!u) return 'Player';
    return u.display_name || 'Player';
  };

  Q.accessPreview = function () {
    return '<div class="access-preview">' +
      '<span class="tiny muted">Only share your access code with trusted players.</span>' +
      '<strong class="access-voucher-note">You are recorded as their voucher.</strong>' +
    '</div>';
  };

  const CODE_EYE_SVG = '<svg class="eye-open" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2.5 12s3.5-6.5 9.5-6.5 9.5 6.5 9.5 6.5-3.5 6.5-9.5 6.5S2.5 12 2.5 12Z"/><circle cx="12" cy="12" r="2.8"/></svg>' +
    '<svg class="eye-closed" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2.5 12s3.5-6.5 9.5-6.5 9.5 6.5 9.5 6.5-3.5 6.5-9.5 6.5S2.5 12 2.5 12Z"/><circle cx="12" cy="12" r="2.8"/><path d="M4 4l16 16"/></svg>';

  // Access codes are masked by default; the eye toggles visibility and Copy code still copies the real value without showing it.
  Q.secretCode = function (code) {
    code = String(code || '');
    const id = 'qc' + (++secretSeq);
    secretCodes[id] = code;
    return {
      id: id,
      html: '<span class="code-reveal">' +
        '<span class="code-box code-secret" data-secret-id="' + id + '" data-secret-masked="1" aria-label="Access code hidden">' + '•'.repeat(Math.max(4, code.length)) + '</span>' +
        '<button class="code-eye" type="button" data-toggle-secret="' + id + '" aria-label="Show access code" aria-pressed="false" title="Show code">' + CODE_EYE_SVG + '</button>' +
      '</span>'
    };
  };
  Q.copyCodeButton = function (id) {
    return '<button class="btn btn-sm" type="button" data-copy-code-id="' + Q.esc(id) + '">Copy code</button>';
  };

  Q.accessBox = function (u, opts) {
    u = u || {};
    opts = opts || {};
    if (u.canVouch && u.accessCode) {
      const sc = Q.secretCode(u.accessCode);
      if (opts.home) {
        return '<div class="home-access-wrap">' +
          '<div class="invite-box access-box home-access-box">' +
            '<span class="access-box-label">YOUR ACCESS CODE</span>' +
            sc.html +
            Q.copyCodeButton(sc.id) +
          '</div>' +
          '<div class="access-preview home-access-note">' +
            '<span class="tiny muted">Share with players you trust. They enter it to unlock matchmaking.</span>' +
            '<strong class="access-voucher-note">You are recorded as their voucher.</strong>' +
          '</div>' +
        '</div>';
      }
      return '<div class="invite-box access-box">' +
        '<span class="tiny muted">YOUR ACCESS CODE</span>' +
        sc.html +
        Q.copyCodeButton(sc.id) +
        '<span class="tiny muted">Share this with people you trust. They enter it on Play to unlock queueing, and you are recorded as their voucher.</span></div>';
    }
    if (u.canMatchmake) {
      return '<div class="invite-box access-box">' +
        '<span class="tiny muted">ACCESS CODE LOCKED</span>' +
        '<span class="pill pill-muted">Queue up once</span>' +
        '<span class="tiny muted">Your queue access is active. Queue up once on the Play page to activate your own access code.</span></div>';
    }
    if (opts.home) {
      return '<div class="home-access-notice">' +
        '<div class="home-access-head">' +
          '<span class="home-lock-badge" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="10.5" width="14" height="10" rx="2.5"/><path d="M8.2 10.5V7.8a3.8 3.8 0 0 1 7.6 0v2.7"/><circle cx="12" cy="15.3" r="1.3" fill="currentColor" stroke="none"/><path d="M12 16.6v1.7"/></svg></span>' +
          '<span class="home-access-kicker">QUEUE ACCESS LOCKED</span>' +
        '</div>' +
        '<strong class="home-access-title">Access code needed</strong>' +
        '<p class="home-access-copy">Enter an access code from a verified player\'s profile.</p>' +
      '</div>';
    }
    return '<div class="invite-box access-box">' +
      '<span class="tiny muted">QUEUE ACCESS LOCKED</span>' +
      '<span class="pill pill-muted">Access code needed</span>' +
      '<span class="tiny muted">Enter an access code from a verified player\'s profile on the Play page to unlock queueing.</span></div>';
  };

  Q.avatarOf = function (u, size) {
    const s = size || 22;
    if (!u || !u.avatar) return '';
    const playerAttrs = u.steamid64
      ? ' data-player-id="' + Q.esc(u.steamid64) + '" data-player-name="' + Q.esc(Q.nameOf(u)) + '"'
      : '';
    return '<img src="' + Q.esc(u.avatar) + '" alt=""' + playerAttrs +
      ' style="width:' + s + 'px;height:' + s + 'px;border-radius:4px;object-fit:cover">';
  };

  // Season reward row: current top-10 overall player (PFP + name, linked to profile) or Unclaimed.
  Q.rewardHolder = function (r) {
    const h = r && r.holder;
    if (!h) return '<span class="reward-holder empty" title="No ranked player holds this slot yet">Unclaimed</span>';
    const url = '/u/' + encodeURIComponent(h.vanity || h.steamid64 || '');
    const name = Q.nameOf(h);
    const av = Q.avatarOf(h, 26) || '<span class="reward-holder-initial">' + Q.esc(String(name).slice(0, 1).toUpperCase() || '?') + '</span>';
    const title = 'Rank #' + (h.place || '') + ' · ' + Q.fmt(h.elo) + ' ELO';
    return '<a class="reward-holder" href="' + Q.esc(url) + '" title="' + Q.esc(title) + '"' +
      (h.steamid64 ? ' data-player-id="' + Q.esc(h.steamid64) + '" data-player-name="' + Q.esc(name) + '"' : '') + '>' +
      av + '<span class="reward-holder-name">' + Q.esc(name) + '</span></a>';
  };

  Q.voiceMicIcon = function () {
    return '<span class="voice-mic" aria-hidden="true"><svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor"><rect x="8.5" y="2" width="7" height="12" rx="3.5"/><path d="M5.5 11.5a1 1 0 0 1 2 0 4.5 4.5 0 0 0 9 0 1 1 0 0 1 2 0 6.5 6.5 0 0 1-5.5 6.4V20h2.8a1 1 0 1 1 0 2H8.2a1 1 0 1 1 0-2H11v-2.1a6.5 6.5 0 0 1-5.5-6.4Z"/></svg></span>';
  };

  Q.voiceAvatar = function (innerHtml, sid, extraClass) {
    return '<span class="voice-avatar' + (extraClass ? ' ' + extraClass : '') + '" data-voice-sid="' + Q.esc(sid || '') + '" data-player-id="' + Q.esc(sid || '') + '">' +
      innerHtml + Q.voiceMicIcon() + '</span>';
  };

  Q.creatorBadge = function () {
    return '<span class="pill creator-chip" title="Queued creator">Creator</span>';
  };

  Q.staffBadge = function (title) {
    const full = title || 'Staff';
    const short = full.split(/\s+/).map(function (w) { return w[0] || ''; }).join('').toUpperCase().slice(0, 4) || 'Staff';
    return '<span class="pill staff-chip" title="' + Q.esc(full) + '" aria-label="' + Q.esc(full) + '">' +
      Q.esc(short) + '</span>';
  };

  // Rank badge: Level 1-8, one per 1,000 ELO from 1,000 to 8,000 (tier 0 = Unranked).
  Q.rankBadge = function (p) {
    p = p || {};
    const color = p.rankColor || '#7f95b3';
    const elo = Number(p.elo || 0);
    let tier = Number(p.rankTier);
    if (p.rankTier == null || !isFinite(tier) || tier < 0) {
      tier = Math.max(0, Math.min(8, Math.floor(elo / 1000)));
    }
    tier = Math.max(0, Math.min(8, Math.round(tier)));
    const name = tier ? 'Level ' + tier : 'Unranked';
    const title = tier
      ? name + ' · ' + (tier * 1000).toLocaleString() + '+ ELO'
      : 'Unranked · below 1,000 ELO';
    return '<span class="rank-badge rank-t' + tier + '" style="--rank-color:' + Q.esc(color) + '" title="' + Q.esc(title) + '">' +
      '<span class="rank-dot"></span>' + Q.esc(name) + '</span>';
  };

  // FACEIT-style level cube (Queued brand mark shape) for Level 1-8.
  // extraClass: rank-level-sm / rank-level-xs for compact placements.
  Q.rankLevel = function (p, extraClass) {
    p = p || {};
    const elo = Number(p.elo || 0);
    let tier = Number(p.rankTier);
    if (p.rankTier == null || !isFinite(tier) || tier < 0) tier = Math.floor(elo / 1000);
    tier = Math.max(0, Math.min(8, Math.round(tier || 0)));
    const color = /^#[0-9a-fA-F]{6}$/.test(p.rankColor || '') ? p.rankColor : '#7f95b3';
    const display = tier ? String(tier) : '–';
    const title = tier
      ? 'Level ' + tier + ' · ' + (tier * 1000).toLocaleString() + '+ ELO'
      : 'Unranked · below 1,000 ELO';
    return '<span class="rank-level rank-t' + tier + (extraClass ? ' ' + extraClass : '') + '" style="--rank-color:' + Q.esc(color) + '" title="' + Q.esc(title) + '" aria-label="' + Q.esc(title) + '">' +
      '<span class="rank-level-cube"><span class="rank-level-k">LVL</span><span class="rank-level-n">' + display + '</span></span></span>';
  };

  // Profile streak chip: only shows for runs of STREAK_MIN+ consecutive wins or losses.
  // label = current ELO run total (e.g. +105 for 3 solo wins, -150 for 3 duo losses).
  Q.eloStreak = function (streak, delta) {
    const n = Number(streak) || 0;
    const cfg = (Q.session && Q.session.config) || {};
    const min = Number((cfg.eloRules && cfg.eloRules.streakMin) || 3);
    if (Math.abs(n) < min) return '';
    let points = Number(delta);
    if (!isFinite(points)) points = 0;
    const sign = points > 0 ? '+' : points < 0 ? '−' : '';
    const label = sign + Math.abs(points) + ' · ' + Math.abs(n) + (n > 0 ? 'W' : 'L') + ' streak';
    const title = 'Current ' + Math.abs(n) + '-game ' + (n > 0 ? 'win' : 'loss') + ' streak · ' +
      (points > 0 ? '+' : points < 0 ? '−' : '') + Math.abs(points) + ' ELO';
    return '<span class="streak-chip ' + (n > 0 ? 'win' : 'loss') + '" title="' + Q.esc(title) + '">' + Q.esc(label) + '</span>';
  };

  Q.founderFriendBadge = function () {
    return '<span class="pill ff-chip" title="Friend of the founder">Founder\'s Friend</span>';
  };

  Q.tierChip = function (u) {
    if (!u || !u.tier) return '';
    const t = u.tier;
    const label = t.creator ? 'Creator Plus' : (t.name + ' Plus');
    return '<span class="tier-chip tier-' + Q.esc(t.tone || 'silver') + '" title="Queued Plus ' + Q.esc(t.name || '') + ' · ' + Q.esc(t.months || 0) + ' cumulative paid month(s)">◆ ' + Q.esc(label) + '</span>';
  };

  Q.seasonBanner = function (el, opts) {
    if (!el) return;
    const s = ((Q.session && Q.session.config) || {}).season || {};
    if (!s.startsLabel && !s.startsAt) { el.innerHTML = ''; return; }
    // Month-level season labels ("January 2027") — queueing is controlled only by the owner trigger.
    const startLabel = s.startsLabel || 'January 2027';
    const endLabel = s.endsLabel || 'March 2027';
    const label = s.state === 'upcoming' ? 'Starts' : s.state === 'active' ? 'Ends' : 'Status';
    const value = s.state === 'upcoming' ? startLabel : s.state === 'active' ? endLabel : 'Season ended';
    const dates = s.state === 'upcoming' ? ('Season starts ' + startLabel) : (startLabel + ' – ' + endLabel);
    const hype = (opts && opts.hype) || (s.state === 'upcoming' ? 'Get ready to play'
      : s.state === 'active' ? 'The climb is live' : 'Season complete');
    el.innerHTML = '<div class="season-banner ' + Q.esc(s.state || '') + '">' +
      '<div class="season-copy"><div class="season-kicker">' + Q.esc(s.name || 'Season One') + '</div>' +
      '<div class="season-hype">' + Q.esc(hype) + '</div>' +
      '<div class="season-dates">' + Q.esc(dates) + '</div></div>' +
      '<div class="season-clock"><div class="season-clock-label">' + label + '</div>' +
      '<div class="season-count">' + Q.esc(value) + '</div></div></div>';
  };

  Q.badgeIcon = function (shape) {
    return ({ diamond: '★', circle: '●', hex: '⬢', shield: '🛡' })[shape] || '★';
  };

  Q.badgesHtml = function (badges) {
    if (!badges || !badges.length) return '<span class="tiny muted">No badges earned yet. Badges unlock from real matches, ELO, invites and paid tenure.</span>';
    return badges.map(function (b) {
      return '<span class="ach-badge tone-' + Q.esc(b.tier || 'silver') + '" title="' + Q.esc(b.desc || '') + '"><span class="bicon">' + Q.badgeIcon(b.shape) + '</span>' + Q.esc(b.name) + '</span>';
    }).join('');
  };

  Q.copy = function (text, okMsg) {
    if (navigator.clipboard) {
      navigator.clipboard.writeText(text).then(function () { Q.toast(okMsg || 'Copied'); },
        function () { Q.toast(text); });
    } else {
      Q.toast(text);
    }
  };

  Q.refreshSession = async function () {
    try { Q.session = await Q.get('/api/me'); } catch (_) {}
    return Q.session;
  };

  // Custom scrollbars stay hidden and only appear while the page or a panel is
  // being scrolled (plus a gentle wake-up when the pointer reaches the right edge).
  function initScrollFeel() {
    const HIDE_MS = 900;
    const root = document.documentElement;
    const timers = new WeakMap();
    function reveal(el) {
      if (!el || el.nodeType !== 1 || !el.classList) return;
      if (!el.classList.contains('q-scrolling')) el.classList.add('q-scrolling');
      const prev = timers.get(el);
      if (prev) clearTimeout(prev);
      timers.set(el, setTimeout(function () {
        timers.delete(el);
        el.classList.remove('q-scrolling');
      }, HIDE_MS));
    }
    window.addEventListener('scroll', function () { reveal(root); }, { passive: true });
    document.addEventListener('scroll', function (e) {
      const t = e.target;
      if (t && t.nodeType === 1) reveal(t);
      else reveal(root);
    }, true);
    document.addEventListener('pointermove', function (e) {
      if (e.pointerType === 'touch') return;
      if (e.clientX >= window.innerWidth - 14) reveal(root);
    }, { passive: true });
  }

  // ---------- Player context menu (left- or right-click any profile representation) ----------
  const PM_ICONS = {
    profile: '<svg class="q-pm-ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="8" r="4"/><path d="M4.5 21c.6-4 3.7-6.3 7.5-6.3s6.9 2.3 7.5 6.3"/></svg>',
    rate: '<svg class="q-pm-ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3.2l2.6 5.4 5.9.8-4.3 4.1 1.1 5.9L12 16.6l-5.3 2.8 1.1-5.9L3.5 9.4l5.9-.8Z"/></svg>',
    friendAdd: '<svg class="q-pm-ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="9" cy="8" r="3.5"/><path d="M2.8 20c.5-3.4 3-5.4 6.2-5.4 1.1 0 2.1.2 3 .7"/><path d="M18 8v6M15 11h6"/></svg>',
    friendCheck: '<svg class="q-pm-ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="9" cy="8" r="3.5"/><path d="M2.8 20c.5-3.4 3-5.4 6.2-5.4 1.1 0 2.1.2 3 .7"/><path d="M15 11.5l2 2 4-4.2"/></svg>',
    mute: '<svg class="q-pm-ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 9.5v5h3.5L12 18V6L7.5 9.5H4Z"/><path d="M16 9.5l5 5M21 9.5l-5 5"/></svg>',
    block: '<svg class="q-pm-ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="8.6"/><path d="M6 6l12 12"/></svg>',
  };
  let playerMenuEl = null;
  let playerMenuToken = 0;

  function closePlayerMenu() {
    playerMenuToken += 1;
    if (playerMenuEl) {
      playerMenuEl.remove();
      playerMenuEl = null;
    }
  }

  function playerTargetFromEvent(e, leftClick) {
    const t = e.target;
    if (!t || !t.closest) return null;
    if (t.closest('#q-player-menu')) return null;
    if (t.closest('button, input, textarea, select, [contenteditable="true"]')) return null;
    if (leftClick) {
      if (t.closest('a.btn, label, summary, [role="button"], .post-body')) return null;
      const anyLink = t.closest('a[href]');
      if (anyLink && (anyLink.getAttribute('href') || '').indexOf('/u/') !== 0) return null;
    }
    const link = t.closest('a[href^="/u/"]');
    const tagged = t.closest('[data-player-id], [data-player-ident]');
    if (!tagged && !link) return null;
    let sid = '', ident = '', name = '';
    if (tagged) {
      sid = tagged.getAttribute('data-player-id') || '';
      ident = tagged.getAttribute('data-player-ident') || '';
      name = tagged.getAttribute('data-player-name') || '';
    }
    if (link) {
      const raw = link.getAttribute('href') || '';
      let linkIdent = raw.replace(/^\/u\//, '').split(/[/?#]/)[0] || '';
      try { linkIdent = decodeURIComponent(linkIdent); } catch (_) {}
      if (!ident && !sid) ident = linkIdent;
      if (!name) name = (link.textContent || '').trim();
    }
    if (!sid && !ident) return null;
    return { sid: sid, ident: ident || sid, name: name, el: tagged || link };
  }

  function skipPlayerMenuTarget(target) {
    const ids = [target.sid, target.ident].filter(Boolean).map(function (x) { return String(x).toLowerCase(); });
    const pSid = (document.body.getAttribute('data-profile-sid') || '').toLowerCase();
    const pIdent = (document.body.getAttribute('data-profile-ident') || '').toLowerCase();
    if (pSid && ids.indexOf(pSid) >= 0) return true;
    if (pIdent && ids.indexOf(pIdent) >= 0) return true;
    const me = Q.session && Q.session.user;
    if (!me) return false;
    const selfIds = [me.steamid64, me.vanity].filter(Boolean).map(function (x) { return String(x).toLowerCase(); });
    return ids.some(function (x) { return selfIds.indexOf(x) >= 0; });
  }

  function openPlayerMenu(target, x, y) {
    closePlayerMenu();
    const token = ++playerMenuToken;
    const signedIn = !!(Q.session && Q.session.user);
    const menu = document.createElement('div');
    menu.className = 'q-player-menu';
    menu.id = 'q-player-menu';
    menu.setAttribute('role', 'menu');
    menu.setAttribute('aria-label', 'Player actions');
    menu.innerHTML =
      '<div class="q-player-menu-head"><span class="q-player-menu-avatar" aria-hidden="true"></span>' +
        '<div class="q-player-menu-who"><strong class="q-player-menu-name">' + Q.esc(target.name || 'Player') + '</strong>' +
        '<span class="q-player-menu-sub">' + (signedIn ? 'Loading player…' : 'Sign in to add friends, mute or block') + '</span></div></div>' +
      '<div class="q-player-menu-sep"></div>' +
      '<button type="button" class="q-player-menu-item" role="menuitem" data-pmenu="profile">' + PM_ICONS.profile + '<span>Profile</span></button>' +
      '<button type="button" class="q-player-menu-item" role="menuitem" data-pmenu="rate">' + PM_ICONS.rate + '<span>Rate player</span></button>' +
      '<button type="button" class="q-player-menu-item" role="menuitem" data-pmenu="friend"' + (signedIn ? '' : ' disabled') + '>' + PM_ICONS.friendAdd + '<span>' + (signedIn ? 'Add friend' : 'Sign in to add friends') + '</span></button>' +
      '<div class="q-player-menu-sep"></div>' +
      '<button type="button" class="q-player-menu-item" role="menuitem" data-pmenu="mute"' + (signedIn ? '' : ' disabled') + '>' + PM_ICONS.mute + '<span>' + (signedIn ? 'Mute voice' : 'Sign in to mute') + '</span></button>' +
      '<button type="button" class="q-player-menu-item danger" role="menuitem" data-pmenu="block"' + (signedIn ? '' : ' disabled') + '>' + PM_ICONS.block + '<span>' + (signedIn ? 'Block player' : 'Sign in to block') + '</span></button>';
    document.body.appendChild(menu);
    playerMenuEl = menu;
    const state = {
      sid: target.sid || '', ident: target.ident || ''.toLowerCase(), name: target.name || 'Player',
      player: null, loaded: !signedIn, blocked: false, muted: false, canRate: false, busy: false,
      friendStatus: '', friendRequestedByMe: false,
      profileUrl: '/u/' + encodeURIComponent(target.ident || target.sid || ''),
    };
    const place = function () {
      if (!menu.isConnected) return;
      const pad = 14;
      const r = menu.getBoundingClientRect();
      const left = Math.max(pad, Math.min(x, window.innerWidth - r.width - pad));
      const top = Math.max(pad, Math.min(y, window.innerHeight - r.height - pad));
      menu.style.left = Math.round(left) + 'px';
      menu.style.top = Math.round(top) + 'px';
    };
    if (window.requestAnimationFrame) requestAnimationFrame(function () { if (playerMenuEl === menu) place(); });
    if (document.fonts && document.fonts.ready && document.fonts.ready.then) {
      document.fonts.ready.then(function () { if (playerMenuEl === menu) place(); }).catch(function () {});
    }
    const sync = function () {
      if (playerMenuEl !== menu) return;
      const name = state.name || 'Player';
      const nameEl = menu.querySelector('.q-player-menu-name');
      if (nameEl) nameEl.textContent = name;
      const subEl = menu.querySelector('.q-player-menu-sub');
      if (subEl) {
        if (state.player) {
          const bits = [];
          const pl = state.player;
          if (pl.qidLabel) bits.push(pl.qidLabel);
          if (pl.rank) bits.push(pl.rank);
          if (pl.elo != null) bits.push(Q.fmt(pl.elo) + ' ELO');
          subEl.textContent = bits.join(' · ') || 'Player';
        } else if (signedIn) subEl.textContent = state.loaded ? 'Player' : 'Loading player…';
        else subEl.textContent = 'Sign in to add friends, mute or block';
      }
      const avEl = menu.querySelector('.q-player-menu-avatar');
      if (avEl) {
        if (state.player && state.player.avatar) {
          avEl.innerHTML = '<img src="' + Q.esc(state.player.avatar) + '" alt="">';
        } else {
          avEl.textContent = name.slice(0, 1).toUpperCase();
        }
      }
      const muteBtn = menu.querySelector('[data-pmenu="mute"]');
      const blockBtn = menu.querySelector('[data-pmenu="block"]');
      const ready = signedIn && state.loaded && !state.busy;
      if (muteBtn) {
        muteBtn.disabled = !ready;
        muteBtn.classList.toggle('on', signedIn && state.muted);
        muteBtn.querySelector('span:last-child').textContent = signedIn
          ? (state.muted ? 'Unmute voice' : 'Mute voice') : 'Sign in to mute';
        muteBtn.title = !signedIn ? 'Sign in with Steam to mute players' : (!ready ? 'Loading player…' : (state.muted ? 'Stop muting this player in voice' : 'Mute this player in voice (saved to your account)'));
      }
      if (blockBtn) {
        blockBtn.disabled = !ready;
        blockBtn.classList.toggle('danger', !state.blocked);
        blockBtn.classList.toggle('on', signedIn && state.blocked);
        blockBtn.querySelector('span:last-child').textContent = signedIn
          ? (state.blocked ? 'Unblock player' : 'Block player') : 'Sign in to block';
        blockBtn.title = !signedIn ? 'Sign in with Steam to block players' : (!ready ? 'Loading player…' : (state.blocked ? 'Allow messages, invites and queueing together again' : 'Block this player (saved to your account)'));
      }
      const rateBtn = menu.querySelector('[data-pmenu="rate"]');
      if (rateBtn) {
        rateBtn.title = signedIn && state.loaded && !state.canRate
          ? 'You can rate players after finishing a match with them'
          : 'Open the rating section on this profile';
      }
      const friendBtn = menu.querySelector('[data-pmenu="friend"]');
      if (friendBtn) {
        const status = state.friendStatus;
        const accepted = status === 'accepted';
        const outgoing = status === 'pending' && state.friendRequestedByMe;
        const incoming = status === 'pending' && !state.friendRequestedByMe;
        let label = 'Add friend';
        let icon = PM_ICONS.friendAdd;
        let disabled = !signedIn || !state.loaded || state.busy;
        let tip = 'Send a friend request';
        if (!signedIn) {
          label = 'Sign in to add friends';
          tip = 'Sign in with Steam to add friends';
        } else if (accepted) {
          label = 'Friends';
          icon = PM_ICONS.friendCheck;
          disabled = true;
          tip = 'You are already friends';
        } else if (outgoing) {
          label = 'Request sent';
          disabled = true;
          tip = 'Friend request sent';
        } else if (incoming) {
          label = 'Accept request';
          tip = 'Accept this friend request';
          if (state.blocked) { disabled = true; tip = 'Unblock this player first'; }
        } else if (state.blocked) {
          disabled = true;
          tip = 'Unblock this player first';
        }
        friendBtn.disabled = disabled;
        friendBtn.classList.toggle('on', accepted || outgoing);
        friendBtn.innerHTML = icon + '<span>' + Q.esc(label) + '</span>';
        friendBtn.title = tip;
      }
      place();
    };
    sync();
    menu.addEventListener('click', async function (ev) {
      const btn = ev.target.closest('[data-pmenu]');
      if (!btn || btn.disabled) return;
      ev.preventDefault();
      ev.stopPropagation();
      const action = btn.dataset.pmenu;
      if (action === 'profile') {
        const href = state.profileUrl;
        closePlayerMenu();
        if (href) location.href = href;
        return;
      }
      if (action === 'rate') {
        const href = state.profileUrl + '#rate-player';
        closePlayerMenu();
        location.href = href;
        return;
      }
      const sid = state.sid || (state.player && state.player.steamid64);
      if (!sid) { Q.toast('Player not found', true); return; }
      if (state.busy) return;
      state.busy = true;
      sync();
      try {
        if (action === 'friend') {
          const d = await Q.addFriend(sid);
          state.friendStatus = d && d.status === 'accepted' ? 'accepted' : 'pending';
          state.friendRequestedByMe = state.friendStatus === 'pending';
          Q.toast((d && d.status === 'accepted' ? 'You are now friends with ' : 'Friend request sent to ') + (state.name || 'player'));
        } else if (action === 'mute') {
          const next = !state.muted;
          await Q.setPlayerMuted(sid, next);
          state.muted = next;
          Q.toast((next ? 'Muted ' : 'Unmuted ') + (state.name || 'player'));
        } else if (action === 'block') {
          const next = !state.blocked;
          await Q.setPlayerBlocked(sid, next);
          state.blocked = next;
          Q.toast(next
            ? 'Blocked ' + (state.name || 'player') + ' — they can no longer message, invite, or queue with you.'
            : 'Unblocked ' + (state.name || 'player'));
        }
      } catch (err) {
        Q.toast(err.message || 'Could not save that setting', true);
      } finally {
        state.busy = false;
        if (playerMenuEl === menu) sync();
      }
    });
    if (signedIn) {
      const lookup = target.sid || target.ident;
      Q.get('/api/player/' + encodeURIComponent(lookup)).then(function (d) {
        if (playerMenuEl !== menu || token !== playerMenuToken) return;
        if (d.isSelf) { closePlayerMenu(); return; }
        const pSid = document.body.getAttribute('data-profile-sid') || '';
        if (d.player && d.player.steamid64 && pSid && d.player.steamid64 === pSid) {
          closePlayerMenu();
          return;
        }
        state.player = d.player || null;
        state.sid = (d.player && d.player.steamid64) || state.sid;
        state.name = (d.player && d.player.display_name) || state.name;
        state.profileUrl = '/u/' + encodeURIComponent(
          (d.player && (d.player.vanity || d.player.steamid64)) || target.ident || target.sid
        );
        state.blocked = !!d.blocked;
        state.muted = !!d.muted;
        state.canRate = !!d.canRate;
        state.friendStatus = d.friendStatus || '';
        state.friendRequestedByMe = !!d.friendRequestedByMe;
        state.loaded = true;
        sync();
      }).catch(function () {
        if (playerMenuEl !== menu) return;
        state.loaded = true;
        const sub = menu.querySelector('.q-player-menu-sub');
        if (sub) sub.textContent = 'Could not load player';
      });
    }
  }

  function initPlayerContextMenu() {
    document.addEventListener('click', function (e) {
      if (document.body.hasAttribute('data-no-left-player-menu')) return;
      if (e.button !== 0 || !e.detail || e.defaultPrevented) return;
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      const target = playerTargetFromEvent(e, true);
      if (!target || skipPlayerMenuTarget(target)) return;
      let x = e.clientX, y = e.clientY;
      if (!x && !y && target.el && target.el.getBoundingClientRect) {
        const r = target.el.getBoundingClientRect();
        x = r.left + 16; y = r.top + 16;
      }
      e.preventDefault();
      if (playerMenuEl) closePlayerMenu();
      openPlayerMenu(target, x, y);
    });
    document.addEventListener('contextmenu', function (e) {
      const target = playerTargetFromEvent(e);
      if (!target) return;
      if (skipPlayerMenuTarget(target)) return;
      e.preventDefault();
      if (playerMenuEl) closePlayerMenu();
      let x = e.clientX, y = e.clientY;
      if (!x && !y && target.el && target.el.getBoundingClientRect) {
        const r = target.el.getBoundingClientRect();
        x = r.left + 16; y = r.top + 16;
      }
      openPlayerMenu(target, x, y);
    });
    document.addEventListener('mousedown', function (e) {
      if (playerMenuEl && !(e.target.closest && e.target.closest('#q-player-menu'))) closePlayerMenu();
    }, true);
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape') closePlayerMenu(); });
    window.addEventListener('resize', closePlayerMenu);
    window.addEventListener('blur', closePlayerMenu);
    window.addEventListener('scroll', function () { if (playerMenuEl) closePlayerMenu(); }, true);
    window.addEventListener('pageshow', closePlayerMenu);
  }

  async function initShell() {
    initScrollFeel();
    if (Q.isWebAppWindow()) document.body.classList.add('webapp-window');
    if (!document.querySelector('link[rel="icon"]')) {
      [['32x32', '/assets/icon-32.png'], ['16x16', '/assets/icon-16.png']].forEach(function (pair) {
        const icon = document.createElement('link');
        icon.rel = 'icon';
        icon.type = 'image/png';
        icon.sizes = pair[0];
        icon.href = pair[1];
        document.head.appendChild(icon);
      });
    }
    if (!document.querySelector('link[rel="apple-touch-icon"]')) {
      const apple = document.createElement('link');
      apple.rel = 'apple-touch-icon';
      apple.sizes = '180x180';
      apple.href = '/assets/icon-180.png';
      document.head.appendChild(apple);
    }
    if (!document.querySelector('meta[name="theme-color"]')) {
      const tc = document.createElement('meta');
      tc.name = 'theme-color';
      tc.content = '#101722';
      document.head.appendChild(tc);
    }
    const saved = (function () { try { return localStorage.getItem('q-theme'); } catch (_) { return null; } })();
    applyTheme(saved || 'dark');
    await Q.ready;
    const user = Q.session.user;
    Q.blockedPlayers = {};
    if (user) {
      (user.blockedPlayers || []).forEach(function (sid) { if (sid) Q.blockedPlayers[sid] = true; });
      if (!Q.mutedPlayers) Q.mutedPlayers = {};
      (user.voiceMutes || []).forEach(function (sid) { if (sid) Q.mutedPlayers[sid] = true; });
    }
    if (user && user.theme) applyTheme(user.theme);

    const path = location.pathname;
    const pending = Q.session.pending || {};
    const attention = (pending.friendRequests || 0) + (pending.lobbyInvites || 0) + (pending.unreadMessages || 0);
    const items = [
      ['/', 'Home'],
      ['/lobby', 'Play'],
      ['/leaderboard', 'Leaderboard'],
      ['/compare', 'Players'],
      ['/forum', 'Forum'],
      ['/support', 'Support'],
      ['/shop', 'Shop'],
    ];
    const links = items.map(function (it) {
      const active = it[0] === '/' ? path === '/' : path.indexOf(it[0]) === 0;
      return '<a href="' + it[0] + '"' + (active ? ' class="active"' : '') + '>' + Q.esc(it[1]) + '</a>';
    }).join('');

    const upgrade = user && user.hasPlus
      ? '<span class="pill" title="Queued Plus is active on this account">◆ Upgraded</span>'
      : '<a class="btn btn-sm btn-upgrade" href="/upgrade">Upgrade</a>';
    const navExtra = upgrade;
    // Discord invite button sits to the right of Upgrade / Upgraded in every state and page.
    const discordLink = '<a class="discord-link" href="https://discord.gg/Wc38gUtye" target="_blank" rel="noopener noreferrer" title="Join the Queued Discord" aria-label="Join the Queued Discord">' +
      '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M20.317 4.37a19.79 19.79 0 0 0-4.885-1.515.074.074 0 0 0-.079.037c-.211.375-.445.865-.608 1.25a18.27 18.27 0 0 0-5.487 0 12.64 12.64 0 0 0-.617-1.25.077.077 0 0 0-.079-.037A19.736 19.736 0 0 0 3.677 4.37a.07.07 0 0 0-.032.027C.533 9.046-.32 13.58.099 18.057a.082.082 0 0 0 .031.056 19.9 19.9 0 0 0 5.993 3.03.078.078 0 0 0 .084-.028c.462-.63.874-1.295 1.226-1.994a.076.076 0 0 0-.041-.106 13.107 13.107 0 0 1-1.872-.892.077.077 0 0 1-.008-.128c.126-.094.252-.192.372-.291a.074.074 0 0 1 .078-.01c3.928 1.793 8.18 1.793 12.061 0a.074.074 0 0 1 .079.009c.12.099.246.198.373.292a.077.077 0 0 1-.006.128 12.3 12.3 0 0 1-1.873.891.077.077 0 0 0-.041.107c.36.698.772 1.363 1.225 1.993a.076.076 0 0 0 .084.028 19.84 19.84 0 0 0 6.002-3.029.077.077 0 0 0 .032-.055c.5-5.177-.838-9.674-3.549-13.66a.061.061 0 0 0-.031-.029ZM8.02 15.33c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.956-2.419 2.157-2.419 1.21 0 2.176 1.096 2.157 2.42 0 1.333-.956 2.418-2.157 2.418Zm7.975 0c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.955-2.419 2.157-2.419 1.21 0 2.176 1.096 2.157 2.42 0 1.333-.946 2.418-2.157 2.418Z"/></svg></a>';
    const account = user
      ? '<div class="account-menu">' +
          '<button class="pill account-chip' + (user.isCreator ? ' creator-pfp' : '') + '" id="q-account-btn" aria-label="Account menu">' +
            Q.avatarOf(user, 24) +
            '<span>' + Q.esc(Q.nameOf(user)) + '</span>' +
            (user.isCreator ? ' ★' : '') + (user.isStaff ? ' ✦' : '') +
            (user.isFounderFriend && !user.isCreator ? ' ❖' : '') +
          '</button>' +
          '<div class="account-dropdown" id="q-account-dropdown" hidden>' +
            '<a href="/u/' + encodeURIComponent(user.vanity || user.steamid64) + '">Your profile</a>' +
            '<a href="/friends">Friends &amp; messages' + (attention ? ' <span class="badge-dot" id="q-friends-badge" title="New request or message">!</span>' : '') + '</a>' +
            '<a href="/account">Account &amp; access code</a>' +
            '<a href="/shop">Profile cosmetics</a>' +
            '<button type="button" id="q-logout">Sign out</button>' +
          '</div>' +
        '</div>' +
        '<button class="icon-btn" id="q-theme-btn" title="Toggle theme" aria-label="Toggle theme">◐</button>' +
        navExtra + discordLink
      : Q.steamButton('Steam sign in', path + location.search) +
        '<button class="icon-btn" id="q-theme-btn" title="Toggle theme" aria-label="Toggle theme">◐</button>' +
        navExtra + discordLink;

    const header = document.createElement('header');
    header.className = 'site-header';
    header.innerHTML = '<div class="wrap nav">' +
      '<a class="brand" href="/"><span class="brand-mark">Q</span><span>Queued</span></a>' +
      '<button class="icon-btn nav-toggle" id="q-nav-toggle" aria-label="Menu">☰</button>' +
      '<nav class="nav-links" id="q-nav-links">' + links + '</nav>' +
      '<div class="nav-actions">' + account + '</div>' +
      '</div>';
    document.body.insertBefore(header, document.body.firstChild);

    const footer = document.createElement('footer');
    footer.className = 'site-footer';
    footer.innerHTML = '<div class="wrap footer-row">' +
      '<div><strong style="color:var(--text);letter-spacing:.1em">QUEUED</strong> · Invite only, solo queue ranked matchmaking platform. Verified Steam identities, real matches, real rewards, and free CS2 skins for top players at the end of each season.</div>' +
      '<div class="footer-links"><a href="/">Home</a><a href="/how-it-works">How it works</a><a href="/lobby">Play</a><a href="/leaderboard">Leaderboard</a><a href="/compare">Players</a><a href="/friends">Friends</a><a href="/forum">Forum</a><a href="/account">Account</a><a href="/support">Support</a><a href="/shop">Shop</a><a href="/beta">Beta Test</a><a href="/partners">Partners</a><a href="https://www.youtube.com/@queuedcs" target="_blank" rel="noopener noreferrer">YouTube</a><a href="https://x.com/Queuedcs" target="_blank" rel="noopener noreferrer">X</a><a href="https://discord.gg/Wc38gUtye" target="_blank" rel="noopener noreferrer">Discord</a></div>' +
      '</div>';
    document.body.appendChild(footer);

    const toastWrap = document.createElement('div');
    toastWrap.className = 'toast-wrap';
    document.body.appendChild(toastWrap);
    initPlayerContextMenu();

    const tbtn = document.getElementById('q-theme-btn');
    if (tbtn) tbtn.addEventListener('click', function () {
      const cur = document.documentElement.getAttribute('data-theme');
      applyTheme(cur === 'dark' ? 'light' : cur === 'light' ? 'black' : 'dark', true);
    });
    const nt = document.getElementById('q-nav-toggle');
    const navLinks = document.getElementById('q-nav-links');
    const closeNav = function () { if (navLinks) navLinks.classList.remove('open'); };
    if (nt) nt.addEventListener('click', function (e) {
      e.stopPropagation();
      navLinks.classList.toggle('open');
    });
    if (navLinks) navLinks.addEventListener('click', function (e) {
      if (e.target.closest('a')) closeNav();
    });
    document.addEventListener('click', function (e) {
      if (!e.target.closest || (!e.target.closest('.nav-links') && !e.target.closest('#q-nav-toggle'))) closeNav();
    });
    window.addEventListener('pageshow', closeNav);
    window.addEventListener('resize', closeNav);
    const qlo = document.getElementById('q-logout');
    if (qlo) qlo.addEventListener('click', async function () {
      try { await Q.post('/api/auth/logout', {}); } catch (_) {}
      location.href = '/';
    });
    const abtn = document.getElementById('q-account-btn');
    const adrop = document.getElementById('q-account-dropdown');
    if (abtn && adrop) {
      const closeMenu = function () { adrop.hidden = true; };
      abtn.addEventListener('click', function (e) {
        e.stopPropagation();
        adrop.hidden = !adrop.hidden;
      });
      adrop.addEventListener('click', function (e) {
        if (e.target.closest('a,button')) closeMenu();
      });
      document.addEventListener('click', function (e) {
        if (!e.target.closest || !e.target.closest('.account-menu')) closeMenu();
      });
      document.addEventListener('keydown', function (e) { if (e.key === 'Escape') closeMenu(); });
      window.addEventListener('pageshow', closeMenu);
      window.addEventListener('resize', closeMenu);
      document.getElementById('q-nav-links').addEventListener('click', function (e) {
        if (e.target.closest('a')) closeMenu();
      });
    }

    Q.openModal = function (title, contentHtml, onClose) {
      const bd = document.createElement('div');
      bd.className = 'modal-backdrop';
      bd.innerHTML = '<div class="modal"><div class="modal-head"><h3>' + Q.esc(title) +
        '</h3><button class="icon-btn" aria-label="Close">✕</button></div><div class="modal-body">' + contentHtml + '</div></div>';
      document.body.appendChild(bd);
      const close = function () { if (onClose) onClose(); bd.remove(); };
      bd.querySelector('.icon-btn').addEventListener('click', close);
      bd.addEventListener('click', function (e) { if (e.target === bd) close(); });
      return { el: bd, close: close };
    };

    document.addEventListener('click', function (e) {
      const tg = e.target.closest && e.target.closest('[data-toggle-secret]');
      if (tg) {
        const id = tg.getAttribute('data-toggle-secret');
        const wrap = tg.closest('.code-reveal');
        const box = wrap && wrap.querySelector('[data-secret-id]');
        if (!box) return;
        const code = secretCodes[id] || '';
        const masked = box.getAttribute('data-secret-masked') === '1';
        if (masked) {
          box.textContent = code;
          box.removeAttribute('data-secret-masked');
          box.classList.add('revealed');
          box.setAttribute('aria-label', 'Access code visible');
          tg.setAttribute('aria-pressed', 'true');
          tg.setAttribute('aria-label', 'Hide access code');
          tg.title = 'Hide code';
        } else {
          box.textContent = '•'.repeat(Math.max(4, code.length));
          box.setAttribute('data-secret-masked', '1');
          box.classList.remove('revealed');
          box.setAttribute('aria-label', 'Access code hidden');
          tg.setAttribute('aria-pressed', 'false');
          tg.setAttribute('aria-label', 'Show access code');
          tg.title = 'Show code';
        }
        return;
      }
      const cp = e.target.closest && e.target.closest('[data-copy-code-id]');
      if (cp) {
        const code = secretCodes[cp.getAttribute('data-copy-code-id')] || '';
        if (!code) return;
        const fail = function () { Q.toast('Could not copy code. Use the eye icon to show it.', true); };
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(code).then(function () { Q.toast('Access code copied'); }, fail);
        } else {
          fail();
        }
      }
    });

    // Mandatory safety notice before any Steam sign-in redirect.
    document.addEventListener('click', function (e) {
      const a = e.target.closest && e.target.closest('a[href*="/api/auth/steam/login"]');
      if (!a || a.closest('.modal')) return;
      e.preventDefault();
      const href = a.getAttribute('href');
      const go = href + (href.indexOf('?') >= 0 ? '&' : '?') + 'ack=1';
      const m = Q.openModal('Before you sign in with Steam',
        '<p><strong>Queued never asks for your Steam password.</strong></p>' +
        '<p>You sign in on Steam\'s own page at steamcommunity.com, then come right back here.</p>' +
        '<ul class="tiny" style="color:var(--text-2);padding-left:18px;line-height:1.8">' +
          '<li>We only receive your public SteamID64, name and avatar.</li>' +
          '<li>Never enter your Steam password on any site that is not Steam.</li>' +
          '<li>Nothing happens until you continue.</li>' +
        '</ul>' +
        '<div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:14px">' +
          '<a class="btn btn-steam" href="' + Q.esc(go) + '">' +
            '<img src="/assets/steam.svg" alt="" width="22" height="22"><span>Continue to Steam</span></a>' +
          '<button class="btn btn-ghost" id="steam-gate-cancel">Cancel</button>' +
        '</div>');
      m.el.querySelector('#steam-gate-cancel').addEventListener('click', m.close);
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initShell);
  } else {
    initShell();
  }
})();
