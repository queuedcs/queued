/* Queued profile: every real platform match stat + .rip (csst.at) intel + customization. */
(function () {
  'use strict';
  const Q = window.Q;
  const root = document.getElementById('profile-root');

  function identFromLocation() {
    const p = new URLSearchParams(location.search).get('id');
    if (p) return p;
    const m = location.pathname.match(/^\/u\/([^/]+)/);
    return m ? decodeURIComponent(m[1]) : '';
  }

  function compressImage(file, maxW, quality) {
    return new Promise(function (resolve, reject) {
      const url = URL.createObjectURL(file);
      const img = new Image();
      img.onload = function () {
        try {
          const max = maxW || 1920;
          const scale = Math.min(1, max / img.width);
          const w = Math.max(1, Math.round(img.width * scale));
          const h = Math.max(1, Math.round(img.height * scale));
          const canvas = document.createElement('canvas');
          canvas.width = w; canvas.height = h;
          const ctx = canvas.getContext('2d');
          ctx.fillStyle = '#101722';
          ctx.fillRect(0, 0, w, h);
          ctx.drawImage(img, 0, 0, w, h);
          resolve(canvas.toDataURL('image/jpeg', quality || 0.85).split(',')[1] || '');
        } catch (e) { reject(e); } finally { URL.revokeObjectURL(url); }
      };
      img.onerror = function () { URL.revokeObjectURL(url); reject(new Error('Could not read that image')); };
      img.src = url;
    });
  }

  function stars(avg) {
    const n = Math.max(0, Math.min(5, Number(avg) || 0));
    const full = Math.floor(n);
    const half = n - full >= 0.5;
    return '★'.repeat(full) + (half ? '½' : '') + '☆'.repeat(5 - full - (half ? 1 : 0));
  }

  const REP_TAGS_UI = [
    ['igl', 'IGL'], ['entry', 'Entry'], ['awper', 'AWPer'], ['support', 'Support'], ['lurker', 'Lurker'],
    ['friendly', 'Friendly'], ['good-comms', 'Good comms'], ['team-player', 'Team player'], ['clutch', 'Clutch'],
    ['toxic', 'Toxic'], ['rage-quit', 'Rages'], ['afk', 'AFK'], ['leaves-matches', 'Leaves matches'],
    ['suspected-cheat', 'Suspect'],
  ];
  const FRIEND_ADD_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="9" cy="8" r="3.5"/><path d="M2.8 20c.5-3.4 3-5.4 6.2-5.4 1.1 0 2.1.2 3 .7"/><path d="M18 8v6M15 11h6"/></svg>';
  const FRIEND_CHECK_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12.5l4.2 4.2L19 6.8"/></svg>';

  // Full-width relationship button in the profile header, above Mute voice / Block player.
  function profileFriendHtml(p, name) {
    if (p.friendStatus === 'accepted') {
      return '<div class="profile-friend-wrap" id="profile-friend-wrap">' +
        '<button class="btn btn-sm profile-friend-btn is-friends" id="profile-friend-btn" type="button" aria-haspopup="menu" aria-expanded="false">' +
          '<span class="profile-friend-ic" aria-hidden="true">' + FRIEND_CHECK_ICON + '</span><span>Friends</span></button>' +
        '<div class="profile-friend-menu" id="profile-friend-menu" role="menu" hidden>' +
          '<div class="profile-friend-ask">Remove <strong>' + Q.esc(name) + '</strong> from your friends?</div>' +
          '<button class="btn btn-sm profile-friend-remove" id="profile-friend-remove" type="button" role="menuitem">Remove friend</button>' +
        '</div></div>';
    }
    const outgoing = p.friendStatus === 'pending' && p.friendRequestedByMe;
    const incoming = p.friendStatus === 'pending' && !p.friendRequestedByMe;
    let label = 'Add friend';
    let cls = 'btn btn-sm btn-primary profile-friend-btn';
    let icon = FRIEND_ADD_ICON;
    let disabled = '';
    let title = 'Send a friend request';
    if (outgoing) {
      label = 'Request sent';
      cls = 'btn btn-sm btn-ghost profile-friend-btn';
      disabled = ' disabled';
      title = 'Friend request sent';
    } else if (incoming) {
      label = 'Accept request';
      title = 'Accept this friend request';
    } else if (p.blocked) {
      cls = 'btn btn-sm btn-ghost profile-friend-btn';
      disabled = ' disabled';
      title = 'Unblock this player first';
    }
    return '<div class="profile-friend-wrap" id="profile-friend-wrap">' +
      '<button class="' + cls + '" id="profile-friend-btn" type="button" title="' + Q.esc(title) + '"' + disabled + '>' +
        '<span class="profile-friend-ic" aria-hidden="true">' + icon + '</span><span>' + Q.esc(label) + '</span></button></div>';
  }

  function repSummary(rep) {
    if (!rep || !rep.count) return '<p class="tiny muted">No ratings yet.</p>';
    return '<div class="stars" style="font-size:24px;color:var(--accent)">' + stars(rep.average) + '</div>' +
      '<div class="tiny muted" style="margin-bottom:8px">' + Q.esc(rep.average) + ' / 5</div>' +
      (Object.keys(rep.tags || {}).length
        ? '<div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px">' +
          Object.keys(rep.tags).map(function (t) {
            return '<span class="pill pill-muted">' + Q.esc(t.replace(/-/g, ' ')) + ' · ' + rep.tags[t] + '</span>';
          }).join('') + '</div>'
        : '');
  }

  function duoSection(p) {
    const list = p.duoPartners || [];
    const card = function (d) {
      const pt = d.partner || {};
      const url = '/u/' + encodeURIComponent(pt.vanity || pt.steamid64 || '');
      const kv = function (k, v) {
        return '<div class="duo-stat"><div class="k">' + Q.esc(k) + '</div><div class="v">' + Q.esc(v) + '</div></div>';
      };
      return '<div class="duo-card" data-player-id="' + Q.esc(pt.steamid64 || '') + '" data-player-name="' + Q.esc(Q.nameOf(pt)) + '">' +
        '<div class="duo-head">' + Q.avatarOf(pt, 40) +
          '<div style="flex:1;min-width:0"><a href="' + Q.esc(url) + '"><strong>' + Q.esc(Q.nameOf(pt)) + '</strong></a>' +
          '<div class="tiny muted">' + d.matches + ' duo games together · ' + d.wins + 'W ' + d.losses + 'L</div></div>' +
          '<span class="pill">' + Q.esc(d.winrate) + '% win</span>' +
        '</div>' +
        '<div class="duo-grid">' +
          kv('Record', d.wins + 'W ' + d.losses + 'L') +
          kv('Combined K/D', d.kd) +
          kv('ADR', d.adr) +
          kv('HS %', d.hs_pct) +
          kv('KAST', d.kastKnown ? d.kast + '%' : '—') +
          kv('Rating', d.ratingKnown ? d.rating : '—') +
        '</div></div>';
    };
    return '<div class="panel" style="margin-top:20px">' +
      '<div class="panel-head"><h3>Most played duo partners</h3>' +
      '<span class="pill pill-muted">' + list.length + ' partner' + (list.length === 1 ? '' : 's') + '</span></div>' +
      (list.length ? list.map(card).join('')
        : '<div class="empty"><strong>No duo matches yet</strong>Duo games are tracked per partner and count toward your ELO with the duo win/loss values.</div>') +
      '</div>';
  }

  function vouchPanel(p) {
    if (p.canVouch && p.vouchCode) {
      const sc = Q.secretCode(p.vouchCode);
      return '<div class="panel" style="margin-top:20px">' +
        '<div class="panel-head"><h3>Vouch for a player</h3><span class="pill">Access code</span></div>' +
        '<p class="tiny muted">Share this access code with someone you trust. They enter it on the Play page to unlock queueing, and you are recorded as their voucher.</p>' +
        '<div class="invite-box">' + sc.html + Q.copyCodeButton(sc.id) + '</div></div>';
    }
    if (p.isOwn) {
      const msg = p.canMatchmake
        ? 'Your queue access is active. Queue up once on the Play page to activate your access code; once active, it appears on this profile.'
        : 'Queueing is locked. Enter an access code from a verified player\'s profile on the Play page. After you queue up once, your own code appears here.';
      const pill = p.canMatchmake ? 'Queue up once' : 'Access code needed';
      return '<div class="panel" style="margin-top:20px">' +
        '<div class="panel-head"><h3>Vouch for a player</h3><span class="pill pill-muted">' + pill + '</span></div>' +
        '<p class="tiny muted" style="margin:0">' + msg + '</p></div>';
    }
    return '';
  }

  function rateCard(p, rep, name) {
    const head = '<div class="panel-head"><h3>Rate ' + Q.esc(name) + '</h3>' +
      '<span class="pill pill-muted">' + rep.count + ' rating' + (rep.count === 1 ? '' : 's') + '</span></div>';
    if (!Q.session.user) {
      return '<div class="panel rate-card" id="rate-player" style="margin-top:20px">' + head + repSummary(rep) +
        '<a class="btn btn-sm" style="margin-top:10px" href="/signin?next=' +
        encodeURIComponent('/u/' + (p.vanity || p.steamid64)) + '">Sign in with Steam to rate</a></div>';
    }
    if (p.blocked) {
      return '<div class="panel rate-card" id="rate-player" style="margin-top:20px">' + head + repSummary(rep) +
        '<div class="tiny muted" style="margin-top:10px">Unblock this player to rate them.</div></div>';
    }
    if (!p.canRate) {
      return '<div class="panel rate-card" id="rate-player" style="margin-top:20px">' + head + repSummary(rep) +
        '<div class="tiny muted" style="margin-top:10px">You can rate players after finishing a match with them.</div></div>';
    }
    const mine = p.myReputation || { stars: 0, tags: [] };
    const chosen = Number(mine.stars) || 0;
    return '<div class="panel rate-card" id="rate-player" style="margin-top:20px">' + head + repSummary(rep) +
      '<div class="star-pick" id="star-pick" role="group" aria-label="Star rating">' +
        [1, 2, 3, 4, 5].map(function (n) {
          return '<button type="button" data-star="' + n + '" aria-label="' + n + ' stars" class="' + (n <= chosen ? 'on' : '') + '">★</button>';
        }).join('') + '</div>' +
      '<div class="tag-pick" id="tag-pick">' +
        REP_TAGS_UI.map(function (t) {
          return '<button type="button" class="tag-pill' + ((mine.tags || []).indexOf(t[0]) >= 0 ? ' on' : '') + '" data-tag="' + t[0] + '">' + t[1] + '</button>';
        }).join('') + '</div>' +
      '<button class="btn btn-sm btn-primary" id="rate-save" style="margin-top:12px">Save rating</button>' +
      '<p class="tiny muted" style="margin:8px 0 0">Ratings are logged. Reports are reviewed; ratings alone do not ban.</p></div>';
  }

  function statCard(k, v, sub) {
    return '<div class="stat"><div class="k">' + Q.esc(k) + '</div><div class="v">' + Q.esc(v) +
      '</div>' + (sub ? '<div class="sub">' + Q.esc(sub) + '</div>' : '') + '</div>';
  }

  function socialHtml(socials) {
    const s = socials || {};
    const out = [];
    if (s.steam) out.push('<a class="social-link" href="' + Q.esc(s.steam) + '" target="_blank" rel="noopener noreferrer">Steam ↗</a>');
    if (s.twitch) out.push('<a class="social-link" href="' + Q.esc(s.twitch) + '" target="_blank" rel="noopener noreferrer">Twitch ↗</a>');
    if (s.youtube) out.push('<a class="social-link" href="' + Q.esc(s.youtube) + '" target="_blank" rel="noopener noreferrer">YouTube ↗</a>');
    if (s.discord) out.push('<span class="social-link" title="Discord">Discord: ' + Q.esc(s.discord) + '</span>');
    return out.join('');
  }

  function renderRip(p) {
    const link = Q.session.config.csstRipBase + encodeURIComponent(p.steamid64);
    let html = '<div class="panel"><div class="panel-head"><h3>.rip stats</h3><span class="pill pill-muted">csst.at</span></div>' +
      '<p class="tiny muted">Public CS2 stats aggregated by csst.at. Swap <span class="mono">steamcommunity.com</span> for <span class="mono">steamcommunity.rip</span> to open it yourself.</p>' +
      '<a class="btn btn-sm btn-ghost" href="' + Q.esc(link) + '" target="_blank" rel="noopener noreferrer">Open .rip profile ↗</a>' +
      '<div style="margin-top:14px" id="rip-live"></div></div>';
    return html;
  }

  async function loadRip(steamid64) {
    const el = document.getElementById('rip-live');
    if (!el) return;
    try {
      const d = await Q.get('/api/rip/' + encodeURIComponent(steamid64));
      if (!d.sources || !Object.keys(d.sources).length) {
        el.innerHTML = '<div class="tiny muted">' + Q.esc(d.note || 'No public .rip stats right now. The direct link above works.') + '</div>';
        return;
      }
      const clean = function (s) { return String(s == null ? '' : s).replace(/\s*[—–]\s*/g, ' · '); };
      let html = '';
      Object.keys(d.sources || {}).forEach(function (src) {
        const obj = d.sources[src];
        if (!obj || obj.unavailable) return;
        html += '<div class="rip-source"><h4>' + Q.esc(src) + '</h4>';
        if (obj.title) html += '<div style="font-weight:600;margin-bottom:4px">' + Q.esc(clean(obj.title)) + '</div>';
        if (obj.summary) html += '<div class="tiny muted" style="margin-bottom:8px">' + Q.esc(clean(obj.summary)) + '</div>';
        if (obj.image) html += '<img src="' + Q.esc(obj.image) + '" alt="" style="width:100%;border-radius:6px;margin-bottom:8px">';
        const metrics = obj.metrics || {};
        Object.keys(metrics).forEach(function (k) {
          html += '<div class="kv"><span>' + Q.esc(k) + '</span><span>' + Q.esc(metrics[k]) + '</span></div>';
        });
        Object.keys(obj).forEach(function (k) {
          if (['title', 'summary', 'image', 'metrics'].indexOf(k) >= 0) return;
          const v = obj[k];
          if (v && typeof v === 'object') return;
          html += '<div class="kv"><span>' + Q.esc(k.replace(/_/g, ' ')) + '</span><span>' + Q.esc(v) + '</span></div>';
        });
        html += '</div>';
      });
      el.innerHTML = html || '<div class="tiny muted">No public stats returned for this SteamID64.</div>';
    } catch (e) {
      el.innerHTML = '<div class="tiny muted">Could not fetch .rip intel right now.</div>';
    }
  }

  function render(p) {
    const st = p.stats || {};
    const name = Q.nameOf(p);
    const initials = name.slice(0, 2).toUpperCase();
    document.body.setAttribute('data-profile-sid', p.steamid64 || '');
    document.body.setAttribute('data-profile-ident', identFromLocation() || '');
    const actionsHtml = p.isOwn
      ? '<button class="btn btn-sm" id="customize-btn">Customize profile</button>'
      : (Q.session.user
        ? '<div class="profile-actions" id="profile-actions">' +
            profileFriendHtml(p, name) +
            '<button class="btn btn-sm btn-ghost" id="profile-mute-btn" type="button" aria-pressed="' + (p.muted ? 'true' : 'false') + '">' +
              (p.muted ? 'Unmute voice' : 'Mute voice') + '</button>' +
            '<button class="btn btn-sm ' + (p.blocked ? 'btn-primary' : 'btn-ghost btn-block-player') + ' profile-block-btn" id="profile-block-btn" type="button" aria-pressed="' + (p.blocked ? 'true' : 'false') + '">' +
              (p.blocked ? 'Unblock player' : 'Block player') + '</button>' +
          '</div>'
        : '');
    const bgUrl = p.backgroundUrl || '';
    const bg = ['bg-grid', 'bg-vector', 'bg-deep', 'bg-pulse'].indexOf(p.background) >= 0 ? p.background : 'bg-grid';
    const rep = p.reputation || { count: 0, average: 0, tags: {} };
    const frame = /^frame-[a-z0-9-]{1,40}$/.test(String(p.frame || '')) ? p.frame : 'frame-none';
    if (/^#[0-9a-fA-F]{6}$/.test(p.accent || '')) root.style.setProperty('--accent', p.accent);
    else root.style.removeProperty('--accent');
    const showStats = !!p.show_stats || !!p.isOwn;
    document.title = name + ' · Queued';
    const earnedBadges = (p.badges || []).filter(function (b) { return b.id !== 'creator' && b.id !== 'plus-active'; });
    const streakChip = Q.eloStreak(p.streak, p.streakDelta);
    const chipsHtml =
      Q.rankBadge(p) +
      '<span class="pill pill-muted">' + Q.esc(p.region) + '</span>' +
      Q.tierChip(p) +
      (p.isCreator ? Q.creatorBadge() : '') +
      (p.isStaff ? Q.staffBadge(p.staffTitle) : '') +
      (p.isFounderFriend && !p.isCreator ? Q.founderFriendBadge() : '') +
      (p.referredBy ? '<a class="social-link" href="/u/' + encodeURIComponent(p.referredBy.vanity || p.referredBy.steamid64) + '">Vouched by ' + Q.esc(p.referredBy.display_name) + '</a>' : '') +
      (p.badge && p.badge !== 'badge-none' ? '<span class="badge-chip">✦ ' + Q.esc(p.badge.replace('badge-', '')) + '</span>' : '') +
      (rep.count ? '<span class="pill" title="Community rating"><span class="stars">' + stars(rep.average) + '</span> ' + Q.esc(rep.average) + ' · ' + rep.count + '</span>' : '');
    const bgEntry = bgUrl
      ? ((Q.session && Q.session.config && Q.session.config.backdrops) || []).filter(function (b) { return b.image === bgUrl; })[0]
      : null;
    const bgCredit = bgEntry && bgEntry.credit
      ? '<div class="hero-slide-cap backdrop-credit">' + Q.esc(bgEntry.city || '') + ' · ' + Q.esc(bgEntry.credit) + '</div>'
      : '';
    root.innerHTML =
      (bgUrl
        ? '<div class="profile-banner"><img class="backdrop-img" src="' + Q.esc(bgUrl) + '" alt="">' + bgCredit + '</div>'
        : '<div class="profile-banner ' + bg + '"></div>') +
      '<div class="profile-head' + (p.isCreator ? ' creator' : '') + '">' +
        '<div class="avatar-box ' + frame + '">' + (p.avatar ? '<img src="' + Q.esc(p.avatar) + '" alt="">' : Q.esc(initials)) + '</div>' +
        '<div class="profile-meta">' +
          '<h1>' + Q.esc(name) +
            (p.title ? ' <span class="eyebrow" style="font-size:14px">· ' + Q.esc(p.title) + '</span>' : '') + '</h1>' +
          '<div class="profile-subline">ELO <strong>' + Q.fmt(p.elo) + '</strong>' + (streakChip ? ' ' + streakChip : '') +
            ' · Peak ' + Q.fmt(p.peak_elo) +
            ' · SteamID <span class="mono">' + Q.esc(p.steamid64) + '</span> · Joined ' + Q.timeAgo(p.created_at) + '</div>' +
          '<div class="socials">' + socialHtml(p.socials) +
            (p.steam_profile_url ? '<a class="social-link" href="' + Q.esc(p.steam_profile_url) + '" target="_blank" rel="noopener noreferrer">Steam profile ↗</a>' : '') +
            (p.show_rip ? '<a class="social-link" href="' + Q.esc(Q.session.config.csstRipBase + encodeURIComponent(p.steamid64)) + '" target="_blank" rel="noopener noreferrer">.rip stats ↗</a>' : '') +
            (p.isOwn ? '' : '<a class="social-link" href="/compare?a=' + encodeURIComponent(Q.session.user ? (Q.session.user.vanity || Q.session.user.steamid64) : '') + '&b=' + encodeURIComponent(p.vanity || p.steamid64) + '">Compare stats</a>') +
          '</div>' +
          '<div class="profile-badges" aria-label="Player badges">' + chipsHtml + Q.badgesHtml(earnedBadges) + '</div>' +
          (p.rankReward ? '<div class="reward-row" style="margin-top:12px;max-width:520px"><span class="reward-place">#' +
            p.rankReward.place + '</span><div><strong>Season reward: ' + Q.esc(p.rankReward.skin) + '</strong>' +
            '<div class="tiny muted">Qualified by confirmed matches &amp; ladder position</div></div></div>' : '') +
          (p.bio ? '<p style="margin:10px 0 0;max-width:680px">' + Q.esc(p.bio) + '</p>' : '') +
          (p.isOwn ? '' : '<div class="notice warn profile-block-note" id="profile-blocked-note"' + (p.blocked ? '' : ' hidden') + '>You blocked this player. They cannot message you, invite you, or queue with you.</div>') +
        '</div>' +
        actionsHtml +
      '</div>' +

      '<div class="tabs" id="profile-tabs"' + (showStats ? '' : ' hidden') + '>' +
        '<button class="active" data-tab="stats">Stats &amp; matches</button>' +
        '<button data-tab="skins">Skins &amp; cosmetics</button>' +
      '</div>' +
      '<div class="profile-layout">' +
        '<div id="tab-stats">' +
          '<div class="panel" style="margin-bottom:20px">' +
            '<div class="panel-head"><h3>Overall record</h3><div style="display:flex;gap:8px;flex-wrap:wrap">' +
              '<span class="pill">Rank #' + Q.esc(p.ladderPlace || 'n/a') + '</span>' +
              '<span class="pill pill-muted">Solo + duo-queued</span></div></div>' +
            '<div class="stat-grid">' +
              statCard('Matches', Q.fmt(st.matches)) +
              statCard('Wins', Q.fmt(st.wins), st.matches ? st.winrate + '% win rate' : 'n/a') +
              statCard('K/D', st.matches ? st.kd : 'n/a', st.kills + ' / ' + st.deaths) +
              statCard('ADR', st.matches ? st.adr : 'n/a') +
              statCard('HS %', st.matches ? st.hs_pct + '%' : 'n/a') +
              statCard('KAST', st.matches ? (st.kastKnown ? st.kast + '%' : '—') : 'n/a') +
              statCard('Rating', st.matches ? (st.ratingKnown ? st.rating : '—') : 'n/a') +
              statCard('Streak', st.matches ? (st.streak > 0 ? 'W' + st.streak : st.streak < 0 ? 'L' + Math.abs(st.streak) : '0') : 'n/a') +
            '</div>' +
            (st.matches
              ? '<div class="duo-share"><div class="duo-share-head"><span class="k">Duo queue games</span><strong>' +
                Q.esc(String(st.duoPct == null ? 0 : st.duoPct)) + '%</strong><span class="tiny muted">' +
                Q.fmt(st.duoMatches || 0) + ' of ' + Q.fmt(st.matches) + ' games</span></div>' +
                '<div class="bar"><i style="width:' + Math.max(0, Math.min(100, Number(st.duoPct) || 0)) + '%"></i></div></div>'
              : '') +
          '</div>' +
          '<div class="panel" style="margin-bottom:20px"' + (showStats ? '' : ' hidden') + '>' +
            '<div class="panel-head"><h3>ELO &amp; radar</h3><span class="tiny muted">Ranked matches</span></div>' +
            '<div class="two-charts">' +
              '<div class="chart-box"><canvas id="elo-canvas"></canvas></div>' +
              '<div class="chart-box"><canvas id="radar-canvas"></canvas></div>' +
            '</div>' +
          '</div>' +
          '<div class="panel"' + (showStats ? '' : ' hidden') + '>' +
            '<div class="panel-head"><h3>Match history</h3><span class="pill pill-muted">' + Q.fmt(st.matches) + ' total</span></div>' +
            (st.recent && st.recent.length
              ? '<div class="table-wrap"><table><thead><tr><th>Result</th><th>Map</th><th>Mode</th><th>Region</th><th>K / D / A</th><th>ADR</th><th>HS%</th><th>Rating</th><th>ELO</th><th>When</th></tr></thead><tbody>' +
                st.recent.map(function (m) {
                  const delta = (m.elo_after || 0) - (m.elo_before || 0);
                  return '<tr><td><span class="' + (m.result === 'W' ? 'win' : m.result === 'L' ? 'loss' : 'draw') + '">' + Q.esc(m.result) + '</span></td>' +
                    '<td>' + Q.esc(m.map || 'n/a') + '</td><td>' + Q.esc(m.mode || 'n/a') + '</td><td>' + Q.esc(m.region || 'n/a') + '</td>' +
                    '<td>' + m.kills + ' / ' + m.deaths + ' / ' + m.assists + '</td><td>' + m.adr + '</td><td>' + m.hs_pct + '%</td>' +
                    '<td>' + (m.rating_known === 0 ? '—' : m.rating) + '</td><td>' + (delta > 0 ? '+' : '') + delta + '</td><td>' + Q.timeAgo(m.ended_at) + '</td></tr>';
                }).join('') + '</tbody></table></div>'
              : '<div class="empty"><strong>No completed matches yet</strong>Zero matches recorded on Queued for this player. Match stats appear here after real matches are confirmed.</div>') +
          '</div>' +
          duoSection(p) +
        '</div>' +
        '<div id="tab-skins" hidden>' +
          '<div class="panel" style="margin-bottom:20px">' +
            '<div class="panel-head"><h3>Steam inventory</h3><span class="pill pill-muted">CS2 items</span></div>' +
            '<div id="steam-inv"><div class="tiny muted">Open this tab to load the public inventory…</div></div>' +
          '</div>' +

        '</div>' +
        '<div id="profile-side">' +
          vouchPanel(p) +
          (p.isOwn
            ? '<div class="panel" style="margin-top:20px"><div class="panel-head"><h3>Reputation</h3>' +
              '<span class="pill pill-muted">' + rep.count + ' rating' + (rep.count === 1 ? '' : 's') + '</span></div>' +
              repSummary(rep) + '</div>'
            : rateCard(p, rep, name)) +
          (p.show_rip ? renderRip(p) : '') +
          '<div class="panel" style="margin-top:20px"><div class="panel-head"><h3>Friends</h3>' +
            '<span class="pill pill-muted">' + (p.friendsList || []).length + '</span></div>' +
            ((p.friendsList || []).length
              ? p.friendsList.map(function (f) {
                  return '<div class="friend-mini" data-player-id="' + Q.esc(f.steamid64 || '') + '" data-player-name="' + Q.esc(Q.nameOf(f)) + '">' + Q.avatarOf(f, 28) +
                    '<a href="/u/' + encodeURIComponent(f.vanity || f.steamid64) + '">' + Q.esc(Q.nameOf(f)) + '</a>' +
                    '<span class="tiny muted">' + Q.esc(f.rank || '') + ' · ' + Q.fmt(f.elo) + '</span></div>';
                }).join('')
              : '<div class="tiny muted">No friends yet.</div>') +
          '</div>' +
          '<div class="panel" style="margin-top:20px">' +
            '<div class="panel-head"><h3>Player info</h3></div>' +
            (p.vanity ? '<div class="kv"><span>Custom URL</span><span class="mono">/u/' + Q.esc(p.vanity) + '</span></div>' : '') +
            '<div class="kv"><span>Background</span><span>' + Q.esc(String(p.background).indexOf('map:') === 0 ? 'Map photo' : String(p.background).indexOf('upload:') === 0 ? 'Uploaded photo' : p.background) + '</span></div>' +
            '<div class="kv"><span>Frame</span><span>' + Q.esc(String(p.frame).replace('frame-', '')) + '</span></div>' +
            '<div class="kv"><span>Badge</span><span>' + Q.esc(String(p.badge).replace('badge-', '')) + '</span></div>' +
            '<div class="kv"><span>Membership</span><span>' +
              (p.tier ? 'Queued Plus · ' + Q.esc(p.tier.name) + ' (' + Q.esc(p.paidMonths || 0) + ' paid months)'
                : p.isCreator ? 'Founder access'
                  : p.isStaff ? 'Staff access' + (p.staffTitle ? ' · ' + Q.esc(p.staffTitle) : '')
                    : p.hasPlus ? 'Plus (friend of founder)' : 'Free') + '</span></div>' +
            '<div class="kv"><span>Vouch status</span><span>' +
              (p.canVouch ? 'Eligible · code on profile' : p.canMatchmake ? 'Queue up once to activate code' : 'Locked · needs access code') +
            '</span></div>' +
            '<div class="kv"><span>Badges earned</span><span>' + Q.esc((p.badges || []).length) + ' / ' + Q.esc((p.badgeCatalog || []).length) + '</span></div>' +
          '</div>' +
        '</div>' +
      '</div>';

    document.querySelectorAll('#profile-tabs button').forEach(function (b) {
      b.addEventListener('click', function () {
        document.querySelectorAll('#profile-tabs button').forEach(function (x) { x.classList.toggle('active', x === b); });
        const onSkins = b.dataset.tab === 'skins';
        document.getElementById('tab-stats').hidden = onSkins;
        document.getElementById('tab-skins').hidden = !onSkins;
        const side = document.getElementById('profile-side');
        if (side) side.hidden = onSkins;
        const layout = document.querySelector('.profile-layout');
        if (layout) layout.classList.toggle('skins-active', onSkins);
        if (onSkins) loadInventory(p);
      });
    });
    Q.drawEloChart(document.getElementById('elo-canvas'), p.eloHistory || [], p.elo);
    Q.drawRadar(document.getElementById('radar-canvas'), st);
    if (p.show_rip) loadRip(p.steamid64);
    const cb = document.getElementById('customize-btn');
    if (cb) cb.addEventListener('click', function () { openCustomize(p); });
    const profileFriend = document.getElementById('profile-friend-btn');
    const profileFriendMenu = document.getElementById('profile-friend-menu');
    if (profileFriend) profileFriend.addEventListener('click', async function (e) {
      e.stopPropagation();
      if (p.friendStatus === 'accepted') {
        if (!profileFriendMenu) return;
        const open = profileFriendMenu.hidden;
        profileFriendMenu.hidden = !open;
        profileFriend.setAttribute('aria-expanded', open ? 'true' : 'false');
        return;
      }
      if (profileFriend.disabled) return;
      profileFriend.disabled = true;
      try {
        const d = await Q.addFriend(p.steamid64);
        Q.toast(d && d.status === 'accepted'
          ? 'You are now friends with ' + name
          : 'Friend request sent to ' + name);
        await load();
      } catch (err) {
        Q.toast(err.message || 'Could not add friend', true);
        profileFriend.disabled = false;
      }
    });
    const profileFriendRemove = document.getElementById('profile-friend-remove');
    if (profileFriendRemove) profileFriendRemove.addEventListener('click', async function (e) {
      e.stopPropagation();
      profileFriendRemove.disabled = true;
      try {
        await Q.removeFriend(p.steamid64);
        Q.toast('Removed ' + name + ' from your friends');
        await load();
      } catch (err) {
        Q.toast(err.message || 'Could not remove friend', true);
        profileFriendRemove.disabled = false;
      }
    });
    const profileMute = document.getElementById('profile-mute-btn');
    if (profileMute) profileMute.addEventListener('click', async function () {
      const next = !p.muted;
      profileMute.disabled = true;
      try {
        await Q.setPlayerMuted(p.steamid64, next);
        p.muted = next;
        profileMute.textContent = next ? 'Unmute voice' : 'Mute voice';
        profileMute.setAttribute('aria-pressed', next ? 'true' : 'false');
        Q.toast(next ? 'Muted ' + name : 'Unmuted ' + name);
      } catch (err) {
        Q.toast(err.message || 'Could not save mute setting', true);
      } finally {
        profileMute.disabled = false;
      }
    });
    const profileBlock = document.getElementById('profile-block-btn');
    if (profileBlock) profileBlock.addEventListener('click', async function () {
      const next = !p.blocked;
      profileBlock.disabled = true;
      try {
        await Q.setPlayerBlocked(p.steamid64, next);
        p.blocked = next;
        profileBlock.textContent = next ? 'Unblock player' : 'Block player';
        profileBlock.classList.toggle('btn-primary', next);
        profileBlock.classList.toggle('btn-ghost', !next);
        profileBlock.classList.toggle('btn-block-player', !next);
        profileBlock.setAttribute('aria-pressed', next ? 'true' : 'false');
        const note = document.getElementById('profile-blocked-note');
        if (note) note.hidden = !next;
        Q.toast(next
          ? 'Blocked ' + name + ' — they can no longer message, invite, or queue with you.'
          : 'Unblocked ' + name);
        // Re-render so the rate card and header state reflect the persisted block.
        await load();
      } catch (err) {
        Q.toast(err.message || 'Could not save block setting', true);
      } finally {
        profileBlock.disabled = false;
      }
    });
    const starPick = document.getElementById('star-pick');
    if (starPick) {
      starPick.querySelectorAll('[data-star]').forEach(function (b) {
        b.addEventListener('click', function () {
          starPick.querySelectorAll('[data-star]').forEach(function (x) {
            x.classList.toggle('on', Number(x.dataset.star) <= Number(b.dataset.star));
          });
        });
      });
      const tagPick = document.getElementById('tag-pick');
      tagPick.querySelectorAll('[data-tag]').forEach(function (b) {
        b.addEventListener('click', function () { b.classList.toggle('on'); });
      });
      document.getElementById('rate-save').addEventListener('click', async function () {
        const on = starPick.querySelectorAll('[data-star].on');
        const chosen = on.length ? Number(on[on.length - 1].dataset.star) : 0;
        if (!chosen) { Q.toast('Pick 1 to 5 stars', true); return; }
        const tags = Array.prototype.slice.call(tagPick.querySelectorAll('.on')).map(function (x) { return x.dataset.tag; }).slice(0, 4);
        try {
          await Q.post('/api/reputation', { to: p.steamid64, stars: chosen, tags: tags });
          Q.toast('Rating saved');
          await load();
        } catch (err) { Q.toast(err.message, true); }
      });
    }
  }

  async function loadInventory(p) {
    const el = document.getElementById('steam-inv');
    if (!el || el.dataset.loaded === '1') return;
    el.dataset.loaded = '1';
    el.innerHTML = '<div class="tiny muted">Loading Steam inventory…</div>';
    try {
      const d = await Q.get('/api/inventory/' + encodeURIComponent(p.vanity || p.steamid64));
      const link = '<a href="' + Q.esc(d.link) + '" target="_blank" rel="noopener noreferrer">Steam inventory ↗</a>';
      if (!d.items || !d.items.length) {
        el.innerHTML = '<div class="empty"><strong>No public CS2 items</strong>' +
          Q.esc(d.note || 'Steam returned no items.') +
          '<div style="margin-top:12px">' + link + '</div></div>';
        return;
      }
      el.innerHTML =
        '<div class="inv-grid">' + d.items.map(function (it) {
          return '<div class="inv-item" title="' + Q.esc(it.name) + '">' +
            (it.icon ? '<img loading="lazy" src="/api/steamimg/' + encodeURIComponent(it.icon) + '" alt="">' : '') +
            '<div class="inv-name">' + Q.esc(it.name) + '</div>' +
            (it.count > 1 ? '<span class="inv-count">x' + it.count + '</span>' : '') +
            '</div>';
        }).join('') + '</div>' +
        '<div class="tiny muted" style="margin-top:10px">' + Q.fmt(d.count) + ' CS2 item(s) · ' + link + '</div>';
    } catch (e) {
      el.dataset.loaded = '';
      el.innerHTML = '<div class="tiny muted">' + Q.esc(e.message) + '</div>';
    }
  }

  async function openCustomize(p) {
    const s = p.socials || {};
    let cos = { cosmetics: [], owned: [] };
    try { cos = await Q.get('/api/cosmetics'); } catch (_) {}
    const fullAccess = !!(p.isCreator || p.isStaff);
    let bgs = [];
    if (fullAccess) {
      try { bgs = (await Q.get('/api/backgrounds')).backgrounds || []; } catch (_) {}
    }
    const ownedIds = cos.owned || [];
    const options = function (kind, current) {
      const list = (cos.cosmetics || []).filter(function (c) {
        return c.kind === kind && (c.tier === 'free' || ownedIds.indexOf(c.id) >= 0 ||
          (c.tier === 'creator' && p.isCreator));
      });
      return list.map(function (c) {
        return '<option value="' + Q.esc(c.id) + '"' + (current === c.id ? ' selected' : '') + '>' +
          Q.esc(c.name) + (c.tier === 'paid' ? ' ★' : '') + '</option>';
      }).join('');
    };
    const frameList = (cos.cosmetics || []).filter(function (c) {
      return c.kind === 'frame' && (c.tier === 'free' || ownedIds.indexOf(c.id) >= 0 ||
        (c.tier === 'creator' && p.isCreator));
    });
    const avatarInner = p.avatar ? '<img src="' + Q.esc(p.avatar) + '" alt="">' : 'Q';
    const initials = Q.nameOf(p).slice(0, 2).toUpperCase();
    const framePicker = frameList.map(function (c) {
      return '<button type="button" class="frame-opt' + (c.id === p.frame ? ' active' : '') + '" data-frame="' + Q.esc(c.id) + '" title="' + Q.esc(c.name) + '">' +
        '<span class="avatar-box ' + Q.esc(c.css_value) + '">' + avatarInner + '</span>' +
        '<span class="frame-opt-name">' + Q.esc(c.name) + '</span></button>';
    }).join('');
    const curTheme = (Q.session.user && Q.session.user.theme) || p.theme;
    const html =
      '<form id="custom-form">' +
      '<div class="field"><label>Profile photo</label>' +
        '<div class="avatar-edit-row">' +
          '<span class="avatar-box avatar-edit-preview ' + Q.esc(p.frame || 'frame-none') + '">' + avatarInner + '</span>' +
          '<div class="avatar-edit-controls">' +
            '<input type="file" id="avatar-file" accept="image/png,image/jpeg,image/webp">' +
            '<div class="tiny muted" id="avatar-msg">' +
              (p.customAvatar ? 'Using your custom photo.' : 'Using your Steam photo automatically.') +
              ' Upload a new photo to override it, or switch back to Steam anytime.</div>' +
            '<button type="button" class="btn btn-sm btn-ghost" id="avatar-reset"' + (p.customAvatar ? '' : ' disabled') + '>Use Steam photo</button>' +
          '</div>' +
        '</div>' +
      '</div>' +
      '<div class="form-row">' +
      '<div class="field"><label>Display name (leave blank to sync with Steam)</label><input name="display_name" maxlength="48" value="' + Q.esc(p.customName ? p.display_name : '') + '" placeholder="' + Q.esc(p.display_name) + '"></div>' +
      '<div class="field"><label>Vanity URL (/u/...)</label><input name="vanity" maxlength="24" placeholder="your-tag" value="' + Q.esc(p.vanity || '') + '"></div>' +
      '</div>' +
      '<div class="field"><label>Profile title</label><input name="title" maxlength="48" placeholder="Entry Fragger / IGL / Lurker" value="' + Q.esc(p.title || '') + '"></div>' +
      '<div class="field"><label>Bio</label><textarea name="bio" maxlength="600" placeholder="Tell players how you play…">' + Q.esc(p.bio || '') + '</textarea></div>' +
      '<div class="form-row">' +
      '<div class="field"><label>Accent color</label>' +
        '<div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:6px" id="accent-presets">' +
        ['#7fb6f0', '#5c95d0', '#9bc7ef', '#8bbde9', '#c8a55e', '#e6edf7'].map(function (c) {
          return '<button type="button" data-accent="' + c + '" aria-label="' + c + '" style="width:26px;height:26px;border-radius:50%;border:2px solid var(--line);background:' + c + '"></button>';
        }).join('') + '</div>' +
        '<input name="accent" type="text" maxlength="7" value="' + Q.esc(p.accent || '#7fb6f0') + '"></div>' +
      '<div class="field"><label>Region</label><select name="region">' +
        ['NA', 'EU', 'ASIA'].map(function (rg) {
          return '<option value="' + rg + '"' + (p.region === rg ? ' selected' : '') + '>' + rg + '</option>';
        }).join('') + '</select></div>' +
      '<div class="field"><label>Theme</label><select name="theme">' +
        '<option value="dark"' + (curTheme !== 'light' && curTheme !== 'black' ? ' selected' : '') + '>Main</option>' +
        '<option value="light"' + (curTheme === 'light' ? ' selected' : '') + '>Light</option>' +
        '<option value="black"' + (curTheme === 'black' ? ' selected' : '') + '>Dark</option>' +
      '</select></div>' +
      '</div>' +
      '<div class="form-row">' +
      '<div class="field"><label>Background</label><select name="background" id="bg-select">' +
        options('background', (String(p.background || '').indexOf('map:') === 0 || String(p.background || '').indexOf('upload:') === 0) ? null : p.background) +
        ((Q.session.config.backdrops || []).length
          ? '<optgroup label="Map photos">' + Q.session.config.backdrops.map(function (b) {
              const val = 'map:' + b.image;
              return '<option value="' + Q.esc(val) + '"' + (p.background === val ? ' selected' : '') + '>' +
                Q.esc(b.city + (b.site ? ' · ' + b.site : '')) + '</option>';
            }).join('') + '</optgroup>'
          : '') +
        (bgs.length
          ? '<optgroup label="Your uploads" data-uploads="1">' + bgs.map(function (b) {
              const val = 'upload:' + b.id;
              return '<option value="' + Q.esc(val) + '"' + (p.background === val ? ' selected' : '') + '>Uploaded ' + Q.timeAgo(b.createdAt) + '</option>';
            }).join('') + '</optgroup>'
          : '') +
        '</select></div>' +
      '<div class="field"><label>Badge</label><select name="badge">' + options('badge', p.badge) + '</select></div>' +
      '<div class="field" style="grid-column:1/-1"><label>Avatar frame</label>' +
        '<div class="frame-pick" id="frame-pick">' + framePicker + '</div>' +
        '<input type="hidden" name="frame" value="' + Q.esc(p.frame) + '"></div>' +
      '</div>' +
      '<div class="panel-head" style="margin-top:4px"><h3 style="font-size:16px">Voice</h3><span class="tiny muted">Browser</span></div>' +
      '<div class="form-row">' +
        '<div class="field"><label for="voice-mode">Mic mode</label><select id="voice-mode">' +
          '<option value="open">Open mic</option><option value="push">Push to talk</option></select></div>' +
        '<div class="field"><label>Push-to-talk key</label>' +
          '<button type="button" class="btn btn-sm" id="voice-ptt">' + Q.esc(Q.keyLabel(Q.pttKey())) + '</button></div>' +
        '<div class="field"><label for="voice-device">Microphone</label>' +
          '<select id="voice-device" data-mic-select><option value="">Default</option></select></div>' +
        '<div class="field"><label for="voice-output">Headset / speakers</label>' +
          '<select id="voice-output" data-output-select><option value="">Default</option></select></div>' +
      '</div>' +
      '<div class="form-row">' +
        '<div class="field"><label for="voice-mic-vol">Mic volume <span data-mic-volume-val>100%</span></label>' +
          '<input id="voice-mic-vol" type="range" min="0" max="200" step="5" data-mic-volume aria-label="Microphone volume"></div>' +
        '<div class="field"><label for="voice-output-vol">Headset volume <span data-output-volume-val>100%</span></label>' +
          '<input id="voice-output-vol" type="range" min="0" max="200" step="5" data-output-volume aria-label="Headset volume"></div>' +
      '</div>' +
      (fullAccess
        ? '<div class="field"><label>Upload your own background (PNG, JPEG or WebP)</label>' +
          '<input type="file" id="bg-file" accept="image/png,image/jpeg,image/webp">' +
          '<div class="tiny muted" id="bg-upload-msg">Creator and staff only. Up to 8 uploaded backgrounds. A background you set is public on your profile. Nothing uploads until you pick a file.</div>' +
          '</div>'
        : '') +
      '<div class="form-row">' +
      '<div class="field"><label>Twitch URL</label><input name="twitch" type="url" value="' + Q.esc(s.twitch || '') + '"></div>' +
      '<div class="field"><label>YouTube URL</label><input name="youtube" type="url" value="' + Q.esc(s.youtube || '') + '"></div>' +
      '</div>' +
      '<div class="field"><label>Discord handle</label><input name="discord" value="' + Q.esc(s.discord || '') + '"></div>' +
      '<div style="display:flex;gap:16px;flex-wrap:wrap;margin-bottom:16px">' +
      '<label class="check-row"><input type="checkbox" name="show_rip"' + (p.show_rip ? ' checked' : '') + '> Show .rip intel panel</label>' +
      '<label class="check-row"><input type="checkbox" name="show_stats"' + (p.show_stats ? ' checked' : '') + '> Show stats publicly</label>' +
      '</div>' +
      '<button class="btn btn-primary" type="submit">Save profile</button>' +
      '</form>';
    let pttCleanup = null;
    const modal = Q.openModal('Customize profile', html, function () { if (pttCleanup) pttCleanup(); });
    const vmode = modal.el.querySelector('#voice-mode');
    if (vmode) vmode.value = Q.micMode();
    const vdev = modal.el.querySelector('#voice-device');
    const vout = modal.el.querySelector('#voice-output');
    if (Q.refreshAudioDevices) Q.refreshAudioDevices();
    if (Q.syncVolumeControls) Q.syncVolumeControls();
    const vptt = modal.el.querySelector('#voice-ptt');
    if (vptt) vptt.addEventListener('click', function () {
      if (Q.ptt.capture) return;
      Q.ptt.capture = true;
      vptt.textContent = 'Press a key…';
      const cleanup = function () {
        Q.ptt.capture = false;
        document.removeEventListener('keydown', onKey, true);
        document.removeEventListener('mousedown', onMouse, true);
        if (pttCleanup === cleanup) pttCleanup = null;
      };
      const done = function (code) {
        cleanup();
        vptt.dataset.code = code;
        vptt.textContent = Q.keyLabel(code);
      };
      const onKey = function (e) {
        e.preventDefault();
        if (e.code === 'Escape') { cleanup(); vptt.textContent = Q.keyLabel(Q.pttKey()); return; }
        done(e.code);
      };
      const onMouse = function (e) { e.preventDefault(); e.stopPropagation(); done('Mouse' + (e.button + 1)); };
      pttCleanup = cleanup;
      document.addEventListener('keydown', onKey, true);
      document.addEventListener('mousedown', onMouse, true);
    });
    modal.el.querySelectorAll('#frame-pick [data-frame]').forEach(function (b) {
      b.addEventListener('click', function () {
        modal.el.querySelectorAll('#frame-pick [data-frame]').forEach(function (x) {
          x.classList.toggle('active', x === b);
        });
        modal.el.querySelector('input[name="frame"]').value = b.dataset.frame;
      });
    });
    modal.el.querySelectorAll('#accent-presets [data-accent]').forEach(function (b) {
      b.addEventListener('click', function () {
        modal.el.querySelector('input[name="accent"]').value = b.dataset.accent;
      });
    });
    const avatarFile = modal.el.querySelector('#avatar-file');
    const avatarReset = modal.el.querySelector('#avatar-reset');
    const avatarMsg = modal.el.querySelector('#avatar-msg');
    const setAvatarPreview = function (url) {
      const box = modal.el.querySelector('.avatar-edit-preview');
      if (!box) return;
      box.innerHTML = url ? '<img src="' + Q.esc(url) + '" alt="">' : Q.esc(initials);
    };
    if (avatarFile) avatarFile.addEventListener('change', async function () {
      const f = avatarFile.files && avatarFile.files[0];
      if (!f) return;
      if (['image/png', 'image/jpeg', 'image/webp'].indexOf(f.type) < 0) {
        if (avatarMsg) avatarMsg.textContent = 'Use a PNG, JPEG or WebP image.';
        avatarFile.value = '';
        return;
      }
      avatarFile.disabled = true;
      try {
        if (avatarMsg) avatarMsg.textContent = 'Resizing…';
        const data = await compressImage(f, 512, 0.85);
        if (avatarMsg) avatarMsg.textContent = 'Uploading…';
        const d = await Q.post('/api/avatar', { mime: 'image/jpeg', data: data });
        if (d.user) {
          p.avatar = d.user.avatar || '';
          p.customAvatar = true;
          if (Q.session && Q.session.user) Q.session.user = d.user;
        }
        setAvatarPreview(p.avatar);
        if (avatarReset) avatarReset.disabled = false;
        if (avatarMsg) avatarMsg.textContent = 'Profile photo updated. Close this window to see it on your profile.';
        Q.toast('Profile photo updated');
        load().catch(function () {});
      } catch (err) {
        if (avatarMsg) avatarMsg.textContent = err.message || 'Upload failed';
        Q.toast(err.message || 'Upload failed', true);
      } finally {
        avatarFile.disabled = false;
        avatarFile.value = '';
      }
    });
    if (avatarReset) avatarReset.addEventListener('click', async function () {
      if (avatarReset.disabled) return;
      avatarReset.disabled = true;
      if (avatarMsg) avatarMsg.textContent = 'Restoring Steam photo…';
      try {
        const d = await Q.post('/api/avatar/reset', {});
        if (d.user) {
          p.avatar = d.user.avatar || '';
          p.customAvatar = false;
          if (Q.session && Q.session.user) Q.session.user = d.user;
        }
        setAvatarPreview(p.avatar);
        if (avatarMsg) avatarMsg.textContent = 'Using your Steam photo again.';
        Q.toast('Profile photo reset to Steam');
        load().catch(function () {});
      } catch (err) {
        avatarReset.disabled = false;
        if (avatarMsg) avatarMsg.textContent = err.message || 'Could not reset photo';
        Q.toast(err.message || 'Could not reset photo', true);
      }
    });
    const fileInput = modal.el.querySelector('#bg-file');
    if (fileInput) fileInput.addEventListener('change', async function () {
      const f = fileInput.files && fileInput.files[0];
      const msg = modal.el.querySelector('#bg-upload-msg');
      const submit = modal.el.querySelector('button[type=submit]');
      if (!f) return;
      if (['image/png', 'image/jpeg', 'image/webp'].indexOf(f.type) < 0) { msg.textContent = 'Use a PNG, JPEG or WebP image.'; return; }
      if (submit) submit.disabled = true;
      try {
        msg.textContent = 'Resizing…';
        const data = await compressImage(f);
        msg.textContent = 'Uploading…';
        const d = await Q.post('/api/backgrounds', { mime: 'image/jpeg', data: data });
        const sel = modal.el.querySelector('#bg-select');
        let og = sel.querySelector('optgroup[data-uploads]');
        if (!og) {
          og = document.createElement('optgroup');
          og.label = 'Your uploads';
          og.setAttribute('data-uploads', '1');
          sel.appendChild(og);
        }
        const opt = document.createElement('option');
        opt.value = 'upload:' + d.id;
        opt.textContent = 'Uploaded just now';
        opt.selected = true;
        og.appendChild(opt);
        msg.textContent = 'Uploaded. Click "Save profile" to use it.';
      } catch (e) {
        msg.textContent = e.message || 'Upload failed';
      } finally {
        if (submit) submit.disabled = false;
      }
    });
    modal.el.querySelector('#custom-form').addEventListener('submit', async function (e) {
      e.preventDefault();
      const f = new FormData(e.target);
      const payload = {};
      for (const k of ['display_name', 'vanity', 'title', 'bio', 'accent', 'region', 'theme', 'background', 'frame', 'badge']) {
        payload[k] = String(f.get(k) || '').trim();
      }
      payload.socials = {
        twitch: String(f.get('twitch') || '').trim(),
        youtube: String(f.get('youtube') || '').trim(),
        discord: String(f.get('discord') || '').trim(),
      };
      payload.show_rip = !!f.get('show_rip');
      payload.show_stats = !!f.get('show_stats');
      try {
        const d = await Q.post('/api/profile', payload);
        if (d.user && d.user.theme) Q.applyTheme(d.user.theme);
        if (vmode) Q.setMicMode(vmode.value);
        if (vptt) Q.setPttKey(vptt.dataset.code || Q.pttKey());
        if (vdev) Q.setMicDevice(vdev.value);
        if (vout) Q.setAudioOutput(vout.value);
        modal.close();
        Q.toast('Profile saved');
        if (payload.vanity) history.replaceState(null, '', '/u/' + encodeURIComponent(payload.vanity));
        await load();
      } catch (err) { Q.toast(err.message, true); }
    });
  }

  function focusRateHash() {
    if (location.hash !== '#rate-player') return;
    const card = document.getElementById('rate-player');
    if (!card) return;
    card.classList.remove('rate-flash');
    void card.offsetWidth;
    card.classList.add('rate-flash');
    try { card.scrollIntoView({ behavior: 'smooth', block: 'center' }); }
    catch (_) { card.scrollIntoView(); }
  }

  async function load() {
    await Q.ready;
    const ident = identFromLocation();
    if (!ident) {
      if (!Q.requireSignIn('/account')) return;
      const u = Q.session.user;
      location.replace('/u/' + encodeURIComponent(u.vanity || u.steamid64));
      return;
    }
    try {
      const d = await Q.get('/api/profile/' + encodeURIComponent(ident));
      render(d.profile);
      focusRateHash();
    } catch (e) {
      if (e.status === 401 || e.status === 403) {
        root.innerHTML = '<div class="empty"><strong>Sign in to view this profile</strong>' +
          'This page is private right now.' +
          '<div style="margin-top:16px"><a class="btn btn-sm" href="/signin?next=' +
          encodeURIComponent(location.pathname) + '">Sign in with Steam</a></div></div>';
      } else if (e.status === 404) {
        root.innerHTML = '<div class="empty"><strong>Profile not found</strong>' +
          'No Queued account matches "' + Q.esc(ident) + '". Try their SteamID64 or exact vanity URL.' +
          '<div style="margin-top:16px;display:flex;gap:8px;justify-content:center;flex-wrap:wrap">' +
          '<a class="btn btn-sm" href="/friends">Friends</a>' +
          '<a class="btn btn-sm btn-ghost" href="/leaderboard">Rankings</a></div></div>';
      } else {
        root.innerHTML = '<div class="empty"><strong>Could not load this profile</strong>' +
          Q.esc(e.message || 'Try again in a moment.') + '</div>';
      }
    }
  }
  window.addEventListener('hashchange', focusRateHash);
  document.addEventListener('click', function (e) {
    const menu = document.getElementById('profile-friend-menu');
    if (!menu || menu.hidden) return;
    const wrap = document.getElementById('profile-friend-wrap');
    if (wrap && e.target && wrap.contains(e.target)) return;
    menu.hidden = true;
    const btn = document.getElementById('profile-friend-btn');
    if (btn) btn.setAttribute('aria-expanded', 'false');
  });
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape') return;
    const menu = document.getElementById('profile-friend-menu');
    if (!menu || menu.hidden) return;
    menu.hidden = true;
    const btn = document.getElementById('profile-friend-btn');
    if (btn) {
      btn.setAttribute('aria-expanded', 'false');
      try { btn.focus(); } catch (_) {}
    }
  });
  window.addEventListener('q-relationship-change', function (e) {
    if (!e.detail || !e.detail.blocked) return;
    if (e.detail.steamid64 && e.detail.steamid64 === (document.body.getAttribute('data-profile-sid') || '')) return;
    load();
  });
  load();
})();
