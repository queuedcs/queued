(function () {
  'use strict';
  const Q = window.Q;
  const root = document.getElementById('match-root');
  let pollTimer = null;
  let lastFeatured = '';

  function mid() {
    const m = location.pathname.match(/^\/match\/([^/]+)/);
    return m ? decodeURIComponent(m[1]) : (new URLSearchParams(location.search).get('id') || '');
  }

  function mapPhoto(map) {
    const b = ((Q.session && Q.session.config && Q.session.config.backdrops) || []).find(function (x) {
      return x.city === map;
    });
    return b ? b.image : '';
  }

  function mapStyle(map) {
    const img = mapPhoto(map);
    return img
      ? ' style="background-image:linear-gradient(rgba(10,16,26,.25),rgba(10,16,26,.82)),url(' + Q.esc(img) + ')"'
      : '';
  }

  function teamColumn(team, players, v, side) {
    const list = players.filter(function (p) { return (p.team || 'A') === team; })
      .sort(function (x, y) { return (y.elo || 0) - (x.elo || 0); });
    return '<div class="team-col ' + side + '">' +
      '<div class="team-col-head"><span class="eyebrow">Team ' + Q.esc(team) + '</span>' +
      (v && v.yourTeam === team ? '<span class="pill">You</span>' : '') + '</div>' +
      (list.length ? list.map(function (p, i) {
        const av = '<span class="avatar-box match-av ' + Q.esc(p.frame || 'frame-none') + '">' +
          (p.avatar ? '<img src="' + Q.esc(p.avatar) + '" alt="">' : '') + '</span>';
        return '<div class="team-player' + (i === 0 ? ' captain' : '') + '" data-player-id="' + Q.esc(p.steamid64 || '') + '" data-player-name="' + Q.esc(p.display_name || '') + '">' +
          '<div class="tp-top">' + (i === 0 ? '<span class="captain-tag">Captain</span>' : '') +
          '<span class="tiny muted">' + Q.fmt(p.elo) + ' ELO</span></div>' +
          '<div class="tp-main">' + Q.voiceAvatar(av, p.steamid64, 'sm') +
          '<a href="/u/' + encodeURIComponent(p.steamid64) + '">' + Q.esc(p.display_name || p.steamid64) + '</a></div></div>';
      }).join('') : '<div class="tiny muted">No players.</div>') +
      '</div>';
  }

  function scene(m, v, players) {
    const teams = v.available ? v.teams
      : Array.from(new Set(players.map(function (p) { return p.team || 'A'; }))).sort();
    if (!teams.length) return '';
    const left = v.yourTeam && teams.indexOf(v.yourTeam) >= 0 ? v.yourTeam : teams[0];
    const right = teams.filter(function (t) { return t !== left; })[0] || '';
    const actions = v.actions || [];
    const last = actions.length ? actions[actions.length - 1] : null;
    const lastBan = actions.filter(function (a) { return (a.action || 'ban') === 'ban'; }).slice(-1)[0] || null;
    const picking = v.phase === 'pick';
    const featured = v.complete ? (v.selectedMap || m.map)
      : picking ? ((v.remaining || [])[0] || '') : (lastBan ? lastBan.map : ((v.remaining || [])[0] || ''));
    const flash = featured && featured !== lastFeatured;
    lastFeatured = featured;
    const turnList = (v.turnTeam ? players.filter(function (p) { return (p.team || 'A') === v.turnTeam; }) : [])
      .sort(function (x, y) { return (y.elo || 0) - (x.elo || 0); });
    const turnCap = turnList[0];
    const turnText = v.complete ? 'Veto complete'
      : v.turnTeam ? ('Captain ' + Q.nameOf(turnCap || {}) + (picking ? ' picks the final map' : ' bans next'))
      : 'Waiting for teams';
    return '<div class="match-scene">' +
      teamColumn(left, players, v, 'left') +
      '<div class="veto-center">' +
        '<div class="map-feature' + (v.complete ? ' complete' : '') + (flash ? ' flash' : '') + '"' + mapStyle(featured) + '>' +
          '<div class="map-feature-body"><div class="map-feature-name">' + Q.esc(featured || 'Map veto') + '</div>' +
          '<div class="map-feature-sub">' + (v.complete
            ? (v.startSideTeam ? 'Team ' + Q.esc(v.startSideTeam) + ' starts T side' : 'MATCH READY')
            : picking ? 'Pick one of the last two maps — winner starts T side'
            : lastBan ? Q.esc(lastBan.display_name || 'Player') + ' banned it' : 'Waiting for the first ban') + '</div></div>' +
          (v.complete ? '<div class="match-ready-stamp">MATCH READY</div>' : '') +
        '</div>' +
        '<div class="veto-turn">' + (v.available
          ? Q.esc(turnText) + (v.canAct && !v.complete ? ' · your turn' : '')
          : Q.esc(v.reason || 'Veto unavailable')) + '</div>' +
        (picking ? '<div class="tiny muted" style="margin:-4px 0 10px">The team that picks the final map starts on T side.</div>' : '') +
        (v.available
          ? '<div class="veto-grid">' + v.pool.map(function (map) {
              const inPool = (v.remaining || []).indexOf(map) >= 0;
              const picked = v.complete && v.selectedMap === map;
              const banned = !inPool || (v.complete && !picked);
              return '<button type="button" class="veto-map' + (banned ? ' banned' : '') + (picked ? ' picked' : '') + '" data-map="' + Q.esc(map) + '"' + mapStyle(map) +
                (banned || !v.canAct || v.complete ? ' disabled' : '') + '>' + Q.esc(map) + '</button>';
            }).join('') + '</div>'
          : '') +
        (last ? '<div class="veto-log"><div class="veto-log-row">' +
          '<span class="pill pill-muted">' + Q.esc(last.team) + '</span>' +
          Q.esc(last.display_name || 'Player') + (last.action === 'pick'
            ? ' picked <strong>' + Q.esc(last.map) + '</strong> as the final map'
            : ' banned <strong>' + Q.esc(last.map) + '</strong>') +
          (v.complete && v.startSideTeam ? ' · Team ' + Q.esc(v.startSideTeam) + ' starts T side' : '') +
          '</div></div>' : '') +
      '</div>' +
      teamColumn(right, players, v, 'right') +
      '</div>';
  }

  function regionName(code) {
    const names = (Q.session && Q.session.config && Q.session.config.regionNames) || {};
    return names[code] || code || 'NA';
  }

  function connectPanel(m) {
    if (!m.server_addr || m.state === 'finished' || m.state === 'cancelled') return '';
    const steam = m.connect_url && String(m.connect_url).indexOf('steam://') === 0
      ? m.connect_url : 'steam://connect/' + m.server_addr;
    const setRegion = Q.session && Q.session.user && Q.session.user.region === m.region;
    return '<div class="connect-hero">' +
      '<div class="eyebrow">' + Q.esc(m.region) + ' · ' + Q.esc(regionName(m.region)) + ' · Match ready</div>' +
      '<h3 style="margin-bottom:4px">Connect to your server</h3>' +
      '<div class="notice" style="margin:0 0 14px;text-align:left">This match is in <strong>' + Q.esc(m.region) +
      ' (' + Q.esc(regionName(m.region)) + ')</strong>. Switch to the ' + Q.esc(m.region) +
      ' region before you connect, then queue in ' + Q.esc(m.region) + ' for your next match.</div>' +
      '<div class="connect-addr mono">' + Q.esc(m.server_addr) + '</div>' +
      '<div class="connect-cmd mono" id="connect-cmd">connect ' + Q.esc(m.server_addr) + '</div>' +
      '<div class="connect-actions">' +
        '<button class="btn btn-primary" id="connect-match">Connect to match</button>' +
        '<button class="btn" id="copy-connect">Copy console command</button>' +
        '<button class="btn btn-ghost" id="copy-link">Copy Steam link</button>' +
      '</div>' +
      '<div style="margin-top:10px"><button class="btn btn-sm" id="set-match-region"' + (setRegion ? ' disabled' : '') + '>' +
        (setRegion ? 'Your queue region is ' + Q.esc(m.region) : 'Set my queue region to ' + Q.esc(m.region)) +
      '</button></div>' +
      '<div class="tiny muted" style="margin-top:8px">If your browser asks to open Steam links, choose Allow.</div>' +
      '</div>';
  }

  function provisionPanel(m) {
    if (m.state !== 'active' || m.server_addr) return '';
    const labels = {
      queued: 'Queued for setup',
      duplicating: 'Creating a fresh server',
      creating: 'Configuring the match',
      booting: 'Booting the server and loading the map'
    };
    return '<div class="panel" style="margin-top:20px"><div class="panel-head"><h3>Starting your match server…</h3>' +
      '<span class="pill pill-muted">' + Q.esc(labels[m.provision_state] || 'Preparing server') + '</span></div>' +
      '<p class="tiny muted" style="margin:0">This page updates by itself. The connect address appears here as soon as the server is ready for all 10 players.</p></div>';
  }

  function cancelledPanel(m) {
    if (m.state !== 'cancelled') return '';
    const reason = m.cancel_reason || m.provision_error || 'The match was canceled before play began.';
    return '<div class="panel" style="margin-top:20px"><div class="panel-head"><h3>Match canceled</h3>' +
      '<span class="pill pill-muted">No ELO change</span></div>' +
      '<p class="tiny muted">' + Q.esc(reason) + '</p>' +
      '<a class="btn btn-sm" href="/lobby">Back to lobby</a></div>';
  }

  function voiceMuteRow(p) {
    const muted = Q.isPeerMuted && Q.isPeerMuted(p.steamid64);
    const blocked = Q.isPeerBlocked && Q.isPeerBlocked(p.steamid64);
    return '<div class="voice-mute-row' + (muted ? ' muted' : '') + '" data-player-id="' + Q.esc(p.steamid64 || '') + '" data-player-name="' + Q.esc(p.display_name || '') + '">' +
      '<span class="voice-mute-name">' + Q.esc(p.display_name || p.steamid64) + (blocked ? ' <span class="pill pill-muted">Blocked</span>' : '') + '</span>' +
      '<button type="button" class="btn btn-sm ' + (muted ? 'btn-primary' : 'btn-ghost') + '" data-voice-mute="' + Q.esc(p.steamid64) + '"' + (blocked ? ' disabled title="Unblock this player from their profile to enable voice"' : '') + '>' +
      (blocked ? 'Blocked' : (muted ? 'Unmute' : 'Mute')) + '</button></div>';
  }

  function voiceContext(m, players, you) {
    if (!you || ['accepting', 'scheduled', 'veto', 'active'].indexOf(m.state) < 0) return null;
    const me = players.find(function (p) { return p.steamid64 === you; });
    if (!me) return null;
    if (m.state === 'active') {
      const team = me.team || '';
      if (!team) return null;
      const mates = players.filter(function (p) { return p.team === team && p.steamid64 !== you; });
      if (!mates.length) return null;
      return {
        team: true, label: 'Team voice', pill: team + ' teammates only',
        desc: 'Only your teammates in this match can hear you. Enemies cannot connect. ' + mates.length + ' teammate(s).',
        peers: mates, joinLabel: 'Join team voice', leaveLabel: 'Leave team voice',
        muteLabel: 'Mute a teammate for yourself (saved to your account):',
      };
    }
    const others = players.filter(function (p) { return p.steamid64 !== you; });
    if (!others.length) return null;
    return {
      team: false, label: 'Match lobby voice', pill: 'All players · pre-game lobby',
      desc: 'All players in this pre-game lobby can hear each other. The moment the game server is created, voice switches to teammates only. ' + others.length + ' other player(s).',
      peers: others, joinLabel: 'Join lobby voice', leaveLabel: 'Leave lobby voice',
      muteLabel: 'Mute a player for yourself (saved to your account):',
    };
  }

  function voicePanel(m, players, you) {
    const ctx = voiceContext(m, players, you);
    if (!ctx) return '';
    return '<div class="panel" id="team-voice-panel" style="margin-top:20px">' +
      '<div class="panel-head"><h3>' + Q.esc(ctx.label) + '</h3><span class="pill pill-muted">' + Q.esc(ctx.pill) + '</span></div>' +
      '<p class="tiny muted">' + Q.esc(ctx.desc) + '</p>' +
      '<div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">' +
        '<button class="btn btn-sm" id="team-voice-btn">' + Q.esc(ctx.joinLabel) + '</button>' +
        '<span class="tiny muted" id="voice-status"></span>' +
      '</div>' +
      '<div class="form-row" style="margin-top:12px;max-width:560px">' +
        '<div class="field" style="margin-bottom:0"><label for="match-mic-vol">Mic volume <span data-mic-volume-val>100%</span></label>' +
          '<input id="match-mic-vol" type="range" min="0" max="200" step="5" data-mic-volume aria-label="Microphone volume"></div>' +
        '<div class="field" style="margin-bottom:0"><label for="match-output-vol">Headset volume <span data-output-volume-val>100%</span></label>' +
          '<input id="match-output-vol" type="range" min="0" max="200" step="5" data-output-volume aria-label="Headset volume"></div>' +
      '</div>' +
      '<div class="field" style="margin-top:12px;max-width:340px"><label for="match-output">Headset / speakers</label>' +
        '<select id="match-output" data-output-select><option value="">Default</option></select></div>' +
      '<div class="voice-mute-list"><div class="tiny muted">' + Q.esc(ctx.muteLabel) + '</div>' +
        ctx.peers.map(voiceMuteRow).join('') + '</div>' +
      '</div>';
  }

  function schedule(m) {
    if (pollTimer) clearTimeout(pollTimer);
    pollTimer = null;
    const state = m && m.state;
    let delay = 0;
    if (state === 'accepting') delay = 2000;           // advance to veto as soon as all 10 accept
    else if (state === 'veto') delay = 2000;           // quick switch from lobby voice to team-only at final pick
    else if (state === 'active') delay = m.server_addr ? 5000 : 2000; // provisioning, then result/cancel updates
    if (!delay) return;
    // Keep polling in background tabs so voice peer rules (all-lobby -> teammates
    // only) switch promptly even when CS2 has focus.
    pollTimer = setTimeout(load, delay);
  }

  async function load() {
    const id = mid();
    if (!id) {
      root.innerHTML = '<div class="empty"><strong>No match selected</strong><a class="btn btn-sm" href="/lobby">Go to lobby</a></div>';
      return;
    }
    try {
      const d = await Q.get('/api/matches/' + encodeURIComponent(id));
      const m = d.match, players = d.players || [], v = d.veto || {};
      document.title = 'Match ' + m.id.slice(0, 8) + ' · Queued';
      const mine = players.find(function (p) { return p.steamid64 === d.you; });
      // Polling re-renders the room; keep any half-filled self-report stats.
      const oldReport = document.getElementById('report-form');
      let reportDraft = null;
      if (oldReport) {
        reportDraft = {};
        oldReport.querySelectorAll('[name]').forEach(function (el) { reportDraft[el.name] = el.value; });
      }
      root.innerHTML =
        '<div class="section-head"><div><div class="eyebrow">' + Q.esc(m.region) + ' · ' + Q.esc(m.mode) +
          ' · ' + Q.esc(m.map || 'Map TBD') + '</div>' +
          '<h1 style="font-size:clamp(30px,5vw,48px)">Match room</h1></div>' +
          '<span class="pill">' + Q.esc(m.state) + '</span></div>' +
        (m.state === 'accepting'
          ? '<div class="panel" style="margin-bottom:20px"><div class="panel-head"><h3>Waiting for players</h3>' +
            '<span class="pill">' + players.filter(function (p) { return p.accepted === 1; }).length +
            ' / ' + players.length + ' accepted</span></div>' +
            (mine && mine.accepted === 1
              ? '<p class="tiny muted" style="margin:0">You accepted. Waiting for the remaining players.</p>'
              : mine
                ? '<p class="tiny muted" style="margin:0 0 10px">Everyone must accept within 30 seconds or the match cancels and returns players to the queue.</p>' +
                  '<div style="display:flex;gap:10px;flex-wrap:wrap">' +
                  '<button class="btn btn-primary" id="match-accept-btn">Accept match</button>' +
                  '<button class="btn btn-ghost" id="match-decline-btn">Decline</button></div>'
                : '<p class="tiny muted" style="margin:0">Waiting for the ten players to accept.</p>') +
            '</div>'
          : '') +
        scene(m, v, players) +
        provisionPanel(m) +
        cancelledPanel(m) +
        connectPanel(m) +
        voicePanel(m, players, d.you) +
        '<div class="panel" style="margin-top:20px"><div class="panel-head"><h3>Server</h3>' +
          (m.connect_url && m.state !== 'finished' && m.state !== 'cancelled' ? '<a class="btn btn-sm btn-primary" href="' + Q.esc(m.connect_url) + '">Connect ↗</a>' : '') + '</div>' +
          (m.location || m.locationLabel ? '<div class="kv"><span>Server location</span><span>' + Q.esc(m.locationLabel || m.location) + '</span></div>' : '') +
          (m.t_start_team ? '<div class="kv"><span>Starting side</span><span>Team ' + Q.esc(m.t_start_team) + ' starts T side</span></div>' : '') +
          '<div class="kv"><span>Match ID</span><span class="mono">' + Q.esc(m.id) + '</span></div>' +
          '<div class="kv"><span>Region</span><span>' + Q.esc(m.region) + ' · ' + Q.esc(regionName(m.region)) + '</span></div>' +
          '<div class="kv"><span>Server</span><span>' + (m.server_addr ? Q.esc(m.server_addr)
            : (m.state === 'active' ? 'Starting…' : 'Not assigned')) + '</span></div>' +
          '<div class="kv"><span>Created</span><span>' + Q.timeAgo(m.created_at) + '</span></div>' +
        '</div>' +
        '<div class="panel" style="margin-top:20px"><div class="panel-head"><h3>Scoreboard</h3><span class="pill pill-muted">' + players.length + ' player(s)</span></div>' +
        (players.length
          ? '<div class="table-wrap"><table><thead><tr><th>Player</th><th>Result</th><th>K / D / A</th><th>ADR</th><th>HS%</th><th>KAST</th><th>Rating</th><th>ELO Δ</th><th>Confirmed</th></tr></thead><tbody>' +
            players.map(function (p) {
              const delta = (p.elo_after || 0) - (p.elo_before || 0);
              const av = '<span class="avatar-box match-av ' + Q.esc(p.frame || 'frame-none') + '">' +
                (p.avatar ? '<img src="' + Q.esc(p.avatar) + '" alt="">' : '') + '</span>';
              const statCells = p.statsHidden
                ? '<td>Private</td><td>Private</td><td>Private</td><td>Private</td><td>Private</td><td>Private</td><td>Private</td>'
                : '<td class="' + (p.result === 'W' ? 'win' : p.result === 'L' ? 'loss' : 'draw') + '">' + Q.esc(p.result || 'n/a') + '</td>' +
                  '<td>' + p.kills + ' / ' + p.deaths + ' / ' + p.assists + '</td><td>' + p.adr + '</td><td>' + p.hs_pct + '%</td>' +
                  '<td>' + (p.kast_known === 0 ? '—' : p.kast + '%') + '</td><td>' + (p.rating_known === 0 ? '—' : p.rating) + '</td><td>' + (delta > 0 ? '+' : '') + delta + '</td>' +
                  '<td>' + (p.confirmed ? 'Yes' : (m.state === 'accepting' ? (p.accepted === 1 ? 'Accepted' : (p.accepted === -1 ? 'Declined' : 'Pending')) : 'Pending')) + '</td>';
              return '<tr data-player-id="' + Q.esc(p.steamid64 || '') + '" data-player-name="' + Q.esc(p.display_name || '') + '"><td><span class="lb-agent">' + Q.voiceAvatar(av, p.steamid64, 'sm') +
                '<a href="/u/' + encodeURIComponent(p.steamid64) + '">' + Q.esc(p.display_name || p.steamid64) + '</a></span></td>' +
                statCells + '</tr>';
            }).join('') + '</tbody></table></div>'
          : '<div class="empty"><strong>No players assigned</strong></div>') +
        '</div>' +
        (mine && !mine.confirmed && m.state === 'active'
          ? '<div class="panel" style="margin-top:20px"><div class="panel-head"><h3>Report your match stats</h3></div>' +
            '<p class="tiny muted">Stats are saved with your match. ELO and the final result update when the game server confirms the match.</p>' +
            '<form id="report-form"><div class="form-row">' +
            '<div class="field"><label>Result</label><select name="result"><option value="W">Win</option><option value="L">Loss</option><option value="D">Draw</option></select></div>' +
            '<div class="field"><label>Kills</label><input name="kills" type="number" min="0" value="0"></div>' +
            '<div class="field"><label>Deaths</label><input name="deaths" type="number" min="0" value="0"></div>' +
            '<div class="field"><label>Assists</label><input name="assists" type="number" min="0" value="0"></div>' +
            '<div class="field"><label>ADR</label><input name="adr" type="number" step="0.1" min="0" value="0"></div>' +
            '<div class="field"><label>HS %</label><input name="hs_pct" type="number" step="0.1" min="0" max="100" value="0"></div>' +
            '<div class="field"><label>KAST %</label><input name="kast" type="number" step="0.1" min="0" max="100" value="0"></div>' +
            '<div class="field"><label>Rating</label><input name="rating" type="number" step="0.01" min="0" value="0"></div>' +
            '</div><button class="btn btn-primary" type="submit">Confirm my stats</button></form></div>'
          : '');

      if (reportDraft) {
        const rf = document.getElementById('report-form');
        if (rf) rf.querySelectorAll('[name]').forEach(function (el) {
          if (Object.prototype.hasOwnProperty.call(reportDraft, el.name)) el.value = reportDraft[el.name];
        });
      }
      if (Q.syncVolumeControls) Q.syncVolumeControls();
      if (Q.applyVoiceSpeaking) Q.applyVoiceSpeaking();
      document.querySelectorAll('[data-voice-mute]').forEach(function (b) {
        b.addEventListener('click', function () {
          if (!Q.togglePeerMute) return;
          const muted = Q.togglePeerMute(b.dataset.voiceMute);
          b.textContent = muted ? 'Unmute' : 'Mute';
          b.classList.toggle('btn-primary', muted);
          b.classList.toggle('btn-ghost', !muted);
          const row = b.closest('.voice-mute-row');
          if (row) row.classList.toggle('muted', muted);
        });
      });
      document.querySelectorAll('.veto-map[data-map]:not(:disabled)').forEach(function (b) {
        b.addEventListener('click', async function () {
          try {
            await Q.post('/api/matches/' + encodeURIComponent(id) + '/veto', { map: b.dataset.map });
            Q.toast((v.phase === 'pick' ? 'Picked ' : 'Banned ') + b.dataset.map);
            await load();
          } catch (e) { Q.toast(e.message, true); }
        });
      });
      const matchAcceptBtn = document.getElementById('match-accept-btn');
      if (matchAcceptBtn) {
        matchAcceptBtn.addEventListener('click', async function () {
          matchAcceptBtn.disabled = true;
          try {
            await Q.post('/api/matches/' + encodeURIComponent(id) + '/accept', {});
            Q.toast('Match accepted');
            await load();
          } catch (e) {
            Q.toast(e.message || 'Could not accept the match', true);
            matchAcceptBtn.disabled = false;
            await load();
          }
        });
      }
      const matchDeclineBtn = document.getElementById('match-decline-btn');
      if (matchDeclineBtn) {
        matchDeclineBtn.addEventListener('click', async function () {
          matchDeclineBtn.disabled = true;
          try {
            await Q.post('/api/matches/' + encodeURIComponent(id) + '/decline', {});
            location.href = '/lobby';
          } catch (e) {
            Q.toast(e.message || 'Could not decline the match', true);
            matchDeclineBtn.disabled = false;
            await load();
          }
        });
      }
      const setRegionBtn = document.getElementById('set-match-region');
      if (setRegionBtn) {
        setRegionBtn.addEventListener('click', async function () {
          try {
            await Q.post('/api/profile', { region: m.region });
            if (Q.session && Q.session.user) Q.session.user.region = m.region;
            setRegionBtn.textContent = 'Your queue region is ' + m.region;
            setRegionBtn.disabled = true;
            Q.toast('Queue region set to ' + m.region);
          } catch (e) { Q.toast(e.message, true); }
        });
      }
      const connectBtn = document.getElementById('connect-match');
      if (connectBtn) {
        const steam = m.connect_url && String(m.connect_url).indexOf('steam://') === 0
          ? m.connect_url : 'steam://connect/' + m.server_addr;
        const go = function () { location.href = steam; };
        connectBtn.addEventListener('click', go);
        document.getElementById('copy-connect').addEventListener('click', function () {
          Q.copy(document.getElementById('connect-cmd').textContent, 'Console command copied');
        });
        document.getElementById('copy-link').addEventListener('click', function () {
          Q.copy(steam, 'Steam link copied');
        });
      }
      const teamVoiceBtn = document.getElementById('team-voice-btn');
      const vctx = voiceContext(m, players, d.you);
      if (teamVoiceBtn && vctx) {
        const peerIds = vctx.peers.map(function (p) { return p.steamid64; });
        const syncVoice = function () {
          const on = !!(Q.voiceActive && Q.voiceActive());
          const connecting = !!(Q.voice && !Q.voice.disabled && Q.voice.readyForAuto && !on);
          teamVoiceBtn.textContent = on ? vctx.leaveLabel : (connecting ? 'Connecting voice...' : vctx.joinLabel);
          const st = document.getElementById('voice-status');
          if (st && on) st.textContent = 'Voice: active';
          else if (st && !connecting) st.textContent = '';
        };
        teamVoiceBtn.addEventListener('click', async function () {
          if (Q.voiceActive && Q.voiceActive()) {
            if (Q.leaveVoice) Q.leaveVoice(); else Q.stopVoice();
            syncVoice();
            return;
          }
          teamVoiceBtn.disabled = true;
          teamVoiceBtn.textContent = 'Connecting voice...';
          const ok = await Q.startVoice(peerIds);
          teamVoiceBtn.disabled = false;
          if (ok) {
            const st = document.getElementById('voice-status');
            if (st) st.textContent = 'Voice: connecting';
          } else {
            Q.toast('Could not start voice', true);
          }
          syncVoice();
        });
        Q.refreshAudioDevices();
        const matchOut = document.getElementById('match-output');
        if (matchOut) matchOut.addEventListener('change', function () { Q.setAudioOutput(matchOut.value); });
        // Auto-maintain allowed voice peers: all players in the pre-game lobby,
        // then teammates only once m.state becomes active. Also keep the local
        // mic monitored so your own PFP mic icon lights when you talk.
        if (Q.startLocalMonitor && Q.voice && Q.voice.readyForAuto && !Q.voice.disabled && !Q.voice.monitor) {
          Q.startLocalMonitor();
        }
        if (Q.syncVoicePeers && Q.voice && Q.voice.readyForAuto && !Q.voice.disabled) {
          Q.syncVoicePeers(peerIds).then(syncVoice).catch(syncVoice);
        }
        syncVoice();
      } else {
        if (Q.voiceActive && Q.voiceActive()) Q.stopVoice();
        else if (Q.syncVoicePeers && Q.voice && Q.voice.readyForAuto && !Q.voice.disabled) Q.syncVoicePeers([]);
        if (Q.stopLocalMonitor && Q.voice && Q.voice.monitor) Q.stopLocalMonitor();
      }
      const form = document.getElementById('report-form');
      if (form) form.addEventListener('submit', async function (e) {
        e.preventDefault();
        const f = new FormData(form);
        const payload = { result: f.get('result') };
        ['kills', 'deaths', 'assists', 'adr', 'hs_pct', 'kast', 'rating'].forEach(function (k) {
          payload[k] = Number(f.get(k) || 0);
        });
        try {
          await Q.post('/api/matches/' + encodeURIComponent(id) + '/report', payload);
          Q.toast('Stats saved');
          load();
        } catch (err) { Q.toast(err.message, true); }
      });
      schedule(m);
    } catch (e) {
      root.innerHTML = '<div class="empty"><strong>Match not found</strong>' + Q.esc(e.message) +
        '<div style="margin-top:14px"><a class="btn btn-sm" href="/lobby">Back to lobby</a></div></div>';
    }
  }
  window.addEventListener('beforeunload', function () {
    if (Q.voiceActive && Q.voiceActive()) Q.stopVoice();
  });
  window.addEventListener('q-relationship-change', function (e) {
    if (e.detail && (e.detail.blocked || e.detail.muted)) load();
  });
  load();
})();
