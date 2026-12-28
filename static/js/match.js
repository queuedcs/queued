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
        return '<div class="team-player' + (i === 0 ? ' captain' : '') + '">' +
          '<div class="tp-top">' + (i === 0 ? '<span class="captain-tag">Captain</span>' : '') +
          '<span class="tiny muted">' + Q.fmt(p.elo) + ' ELO</span></div>' +
          '<div class="tp-main"><span class="avatar-box match-av ' + Q.esc(p.frame || 'frame-none') + '">' +
          (p.avatar ? '<img src="' + Q.esc(p.avatar) + '" alt="">' : '') + '</span>' +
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
    const last = v.actions && v.actions.length ? v.actions[v.actions.length - 1] : null;
    const featured = v.complete ? (v.selectedMap || m.map) : (last ? last.map : (v.remaining || [])[0] || '');
    const flash = featured && featured !== lastFeatured;
    lastFeatured = featured;
    const turnList = (v.turnTeam ? players.filter(function (p) { return (p.team || 'A') === v.turnTeam; }) : [])
      .sort(function (x, y) { return (y.elo || 0) - (x.elo || 0); });
    const turnCap = turnList[0];
    const turnText = v.complete ? 'Veto complete'
      : v.turnTeam ? 'Captain ' + Q.nameOf(turnCap || {}) + ' bans next' : 'Waiting for teams';
    return '<div class="match-scene">' +
      teamColumn(left, players, v, 'left') +
      '<div class="veto-center">' +
        '<div class="map-feature' + (v.complete ? ' complete' : '') + (flash ? ' flash' : '') + '"' + mapStyle(featured) + '>' +
          '<div class="map-feature-body"><div class="map-feature-name">' + Q.esc(featured || 'Map veto') + '</div>' +
          '<div class="map-feature-sub">' + (v.complete ? 'MATCH READY'
            : last ? Q.esc(last.display_name || 'Player') + ' banned it' : 'Waiting for the first ban') + '</div></div>' +
          (v.complete ? '<div class="match-ready-stamp">MATCH READY</div>' : '') +
        '</div>' +
        '<div class="veto-turn">' + (v.available
          ? Q.esc(turnText) + (v.yourTurn && !v.complete ? ' · your turn' : '')
          : Q.esc(v.reason || 'Veto unavailable')) + '</div>' +
        (v.available
          ? '<div class="veto-grid">' + v.pool.map(function (map) {
              const banned = (v.remaining || []).indexOf(map) < 0;
              return '<button type="button" class="veto-map' + (banned ? ' banned' : '') + '" data-map="' + Q.esc(map) + '"' + mapStyle(map) +
                (banned || !v.yourTurn || v.complete ? ' disabled' : '') + '>' + Q.esc(map) + '</button>';
            }).join('') + '</div>'
          : '') +
        (last ? '<div class="veto-log"><div class="veto-log-row">' +
          '<span class="pill pill-muted">' + Q.esc(last.team) + '</span>' +
          Q.esc(last.display_name || 'Player') + ' banned <strong>' + Q.esc(last.map) + '</strong></div></div>' : '') +
      '</div>' +
      teamColumn(right, players, v, 'right') +
      '</div>';
  }

  function regionName(code) {
    const names = (Q.session && Q.session.config && Q.session.config.regionNames) || {};
    return names[code] || code || 'NA';
  }

  function connectPanel(m) {
    if (!m.server_addr) return '';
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
      '<label class="check-row" style="margin-top:12px"><input type="checkbox" id="auto-connect"> Auto-connect when a match is ready (client only)</label>' +
      '<div class="tiny muted" style="margin-top:4px">If your browser asks to open Steam links, choose Allow.</div>' +
      '</div>';
  }

  function schedule(state) {
    if (pollTimer) clearTimeout(pollTimer);
    pollTimer = null;
    if (state !== 'veto') return;
    if (document.visibilityState === 'visible') {
      pollTimer = setTimeout(load, 4000);
    } else {
      const once = function () {
        if (document.visibilityState !== 'visible') return;
        document.removeEventListener('visibilitychange', once);
        load();
      };
      document.addEventListener('visibilitychange', once);
    }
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
      root.innerHTML =
        '<div class="section-head"><div><div class="eyebrow">' + Q.esc(m.region) + ' · ' + Q.esc(m.mode) +
          ' · ' + Q.esc(m.map || 'Map TBD') + '</div>' +
          '<h1 style="font-size:clamp(30px,5vw,48px)">Match room</h1></div>' +
          '<span class="pill">' + Q.esc(m.state) + '</span></div>' +
        (m.state === 'accepting'
          ? '<div class="panel" style="margin-bottom:20px"><div class="panel-head"><h3>Waiting for players</h3>' +
            '<span class="pill">' + players.filter(function (p) { return p.accepted === 1; }).length +
            ' / ' + players.length + ' accepted</span></div>' +
            '<p class="tiny muted">Everyone must accept in the client before the veto starts.</p></div>'
          : '') +
        scene(m, v, players) +
        connectPanel(m) +
        '<div class="panel" style="margin-top:20px"><div class="panel-head"><h3>Server</h3>' +
          (m.connect_url ? '<a class="btn btn-sm btn-primary" href="' + Q.esc(m.connect_url) + '">Connect ↗</a>' : '') + '</div>' +
          '<div class="kv"><span>Match ID</span><span class="mono">' + Q.esc(m.id) + '</span></div>' +
          '<div class="kv"><span>Region</span><span>' + Q.esc(m.region) + ' · ' + Q.esc(regionName(m.region)) + '</span></div>' +
          '<div class="kv"><span>Server</span><span>' + (m.server_addr ? Q.esc(m.server_addr) : 'Not assigned') + '</span></div>' +
          '<div class="kv"><span>Created</span><span>' + Q.timeAgo(m.created_at) + '</span></div>' +
        '</div>' +
        '<div class="panel" style="margin-top:20px"><div class="panel-head"><h3>Scoreboard</h3><span class="pill pill-muted">' + players.length + ' player(s)</span></div>' +
        (players.length
          ? '<div class="table-wrap"><table><thead><tr><th>Player</th><th>Result</th><th>K / D / A</th><th>ADR</th><th>HS%</th><th>KAST</th><th>Rating</th><th>ELO Δ</th><th>Confirmed</th></tr></thead><tbody>' +
            players.map(function (p) {
              const delta = (p.elo_after || 0) - (p.elo_before || 0);
              return '<tr><td><span class="lb-agent">' + (p.avatar ? '<img src="' + Q.esc(p.avatar) + '" alt="" style="width:24px;height:24px">' : '') +
                '<a href="/u/' + encodeURIComponent(p.steamid64) + '">' + Q.esc(p.display_name || p.steamid64) + '</a></span></td>' +
                '<td class="' + (p.result === 'W' ? 'win' : p.result === 'L' ? 'loss' : 'draw') + '">' + Q.esc(p.result || 'n/a') + '</td>' +
                '<td>' + p.kills + ' / ' + p.deaths + ' / ' + p.assists + '</td><td>' + p.adr + '</td><td>' + p.hs_pct + '%</td>' +
                '<td>' + p.kast + '%</td><td>' + p.rating + '</td><td>' + (delta > 0 ? '+' : '') + delta + '</td>' +
                '<td>' + (p.confirmed ? 'Yes' : 'Pending') + '</td></tr>';
            }).join('') + '</tbody></table></div>'
          : '<div class="empty"><strong>No players assigned</strong></div>') +
        '</div>' +
        (mine && !mine.confirmed && m.state === 'active'
          ? '<div class="panel" style="margin-top:20px"><div class="panel-head"><h3>Report your match stats</h3></div>' +
            '<p class="tiny muted">Stats are applied to ELO, leaderboard and profile history only after all participants confirm.</p>' +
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

      document.querySelectorAll('.veto-map[data-map]:not(:disabled)').forEach(function (b) {
        b.addEventListener('click', async function () {
          try {
            await Q.post('/api/matches/' + encodeURIComponent(id) + '/veto', { map: b.dataset.map });
            Q.toast('Banned ' + b.dataset.map);
            await load();
          } catch (e) { Q.toast(e.message, true); }
        });
      });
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
        const ac = document.getElementById('auto-connect');
        try { ac.checked = localStorage.getItem('q_auto_connect') === '1'; } catch (_) {}
        ac.addEventListener('change', function () {
          try { localStorage.setItem('q_auto_connect', ac.checked ? '1' : '0'); } catch (_) {}
        });
        if (ac.checked && Q.isClient() && !window.__autoConnected) {
          window.__autoConnected = true;
          setTimeout(go, 1200);
        }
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
          Q.toast('Stats confirmed');
          load();
        } catch (err) { Q.toast(err.message, true); }
      });
      schedule(m.state);
    } catch (e) {
      root.innerHTML = '<div class="empty"><strong>Match not found</strong>' + Q.esc(e.message) +
        '<div style="margin-top:14px"><a class="btn btn-sm" href="/lobby">Back to lobby</a></div></div>';
    }
  }
  load();
})();
