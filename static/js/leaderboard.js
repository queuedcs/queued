(function () {
  'use strict';
  const Q = window.Q;
  let region = 'NA', mode = 'solo', rows = [], pairs = [], rewards = [];

  function empty(title, body) {
    return '<div class="empty"><strong>' + Q.esc(title) + '</strong>' + Q.esc(body) + '</div>';
  }

  function render() {
    const q = document.getElementById('filter').value.trim().toLowerCase();
    const box = document.getElementById('ladder');
    if (mode === 'duo') {
      const list = pairs.filter(function (p) {
        const an = ((p.a && p.a.display_name) || '').toLowerCase();
        const bn = ((p.b && p.b.display_name) || '').toLowerCase();
        return !q || an.indexOf(q) >= 0 || bn.indexOf(q) >= 0;
      });
      if (!list.length) {
        box.innerHTML = empty(q ? 'No matching pairs' : 'No duo pairs in ' + region,
          q ? 'Try a different player name.' : 'A pair appears here after a confirmed duo match.');
        return;
      }
      box.innerHTML = '<table><thead><tr><th>#</th><th>Pair</th><th>Rank</th><th>Duo ELO</th><th>Peak</th><th>Matches</th><th>Wins</th><th>Win %</th></tr></thead><tbody>' +
        list.map(function (p, i) {
          const a = p.a || {}, b = p.b || {};
          return '<tr><td class="rank-col">' + (i + 1) + '</td>' +
            '<td><span class="lb-agent" data-player-id="' + Q.esc(a.steamid64 || '') + '" data-player-name="' + Q.esc(Q.nameOf(a)) + '">' + Q.avatarOf(a, 24) + '<a href="/u/' + encodeURIComponent(a.vanity || a.steamid64) + '">' + Q.esc(Q.nameOf(a)) + '</a>' +
            '<span class="tiny muted">+</span>' + Q.avatarOf(b, 24) + '<a href="/u/' + encodeURIComponent(b.vanity || b.steamid64) + '" data-player-id="' + Q.esc(b.steamid64 || '') + '" data-player-name="' + Q.esc(Q.nameOf(b)) + '">' + Q.esc(Q.nameOf(b)) + '</a></span></td>' +
            '<td>' + Q.rankBadge(p) + '</td>' +
            '<td>' + Q.fmt(p.elo) + '</td><td>' + Q.fmt(p.peak_elo) + '</td><td>' + p.matches + '</td><td>' + p.wins + '</td><td>' + p.winrate + '%</td></tr>';
        }).join('') + '</tbody></table>';
      return;
    }
    const list = rows.filter(function (p) {
      return !q || (p.display_name || '').toLowerCase().indexOf(q) >= 0 ||
        (p.qidLabel || '').toLowerCase().indexOf(q) >= 0 ||
        (p.vanity || '').toLowerCase().indexOf(q) >= 0 ||
        p.steamid64.indexOf(q) >= 0;
    });
    if (!list.length) {
      box.innerHTML = empty(q ? 'No matching players' : 'No ranked players in ' + region,
        q ? 'Try a different name or SteamID64.' : 'There are zero ranked players in this view right now. Play a real match to appear here.');
      return;
    }
    box.innerHTML = '<table><thead><tr><th>#</th><th>Player</th><th>Rank</th><th>ELO</th><th>Peak</th><th>Matches</th><th>Wins</th><th>Win %</th><th>Membership</th><th>Reward</th></tr></thead><tbody>' +
      list.map(function (p, i) {
        return '<tr><td class="rank-col">' + (i + 1) + '</td>' +
          '<td><span class="lb-agent" data-player-id="' + Q.esc(p.steamid64 || '') + '" data-player-name="' + Q.esc(Q.nameOf(p)) + '">' + Q.avatarOf(p, 26) + '<a href="/u/' + encodeURIComponent(p.vanity || p.steamid64) + '">' + Q.esc(p.display_name) + '</a>' +
          (p.isCreator ? '<span class="pill creator-chip">Creator</span>' : '') + '</span></td>' +
          '<td>' + Q.rankBadge(p) + '</td>' +
          '<td>' + Q.fmt(p.elo) + '</td><td>' + Q.fmt(p.peak_elo) + '</td><td>' + p.matches + '</td><td>' + p.wins + '</td>' +
          '<td>' + p.winrate + '%</td><td>' + (p.tier ? Q.tierChip(p) : 'Free') + '</td>' +
          '<td>' + (p.reward ? Q.esc(p.reward) : 'None') + '</td></tr>';
      }).join('') + '</tbody></table>';
  }

  function renderRewards() {
    const el = document.getElementById('reward-strip');
    if (mode !== 'solo' || !rewards.length) { el.innerHTML = ''; return; }
    const seasonName = (((Q.session && Q.session.config) || {}).season || {}).name || '';
    el.innerHTML = '<div class="panel"><div class="panel-head"><h3>Season rank rewards</h3><span class="pill">' + Q.esc(seasonName || 'Season') + ' · Top 10</span></div>' +
      rewards.map(function (r) {
        return '<div class="reward-row"><span class="reward-place">#' + r.place + '</span>' +
          (r.image ? '<img class="reward-img" src="' + Q.esc(r.image) + '" alt="">' : '') +
          '<strong>' + Q.esc(r.skin) + '</strong>' +
          (r.value ? '<span class="pill pill-muted">' + Q.esc(r.value) + '</span>' : '') +
          Q.rewardHolder(r) + '</div>';
      }).join('') +
      '<p class="tiny muted" style="margin:10px 0 0">Top 10 overall on the All-regions solo ladder hold these rewards. Duo pairs have their own ladder and are not mixed in.</p></div>';
  }

  function renderRankLadder() {
    const el = document.getElementById('rank-ladder');
    if (!el) return;
    const cfg = (Q.session && Q.session.config) || {};
    const ranks = cfg.ranks || [];
    const rules = cfg.eloRules || {};
    if (!ranks.length) { el.innerHTML = ''; return; }
    const abs = function (v, fallback) { const n = Number(v); return isFinite(n) ? Math.abs(n) : fallback; };
    el.innerHTML = '<div class="panel"><div class="panel-head"><h3>ELO Ranks</h3>' +
      '<span class="pill pill-muted">1,000 → 15,000 · every 1,000 ELO</span></div>' +
      '<p class="tiny muted" style="margin:0 0 12px">Every player starts at ' + Q.fmt(isFinite(Number(rules.start)) ? Number(rules.start) : 1000) +
      ' ELO. Solo wins are +' + abs(rules.soloWin, 35) + ' and losses −' + abs(rules.soloLoss, 35) +
      '; players queued as a duo receive +' + abs(rules.duoWin, 20) + ' for a win and −' + abs(rules.duoLoss, 50) + ' for a loss' +
      '. Queue only matches players within ' + Q.fmt(isFinite(Number(rules.range)) ? Number(rules.range) : 3000) +
      ' ELO of each other. Rank badges glow from Tier 8 up to Supreme. Win or loss streaks of ' + (Number(rules.streakMin) || 3) +
      '+ games show on the player profile with the streak\'s ELO total.</p>' +
      '<div class="rank-ladder">' + ranks.map(function (r) {
        return '<div class="rank-ladder-item">' + Q.rankBadge({ rank: r.name, rankColor: r.color, rankTier: r.tier, elo: r.threshold }) +
          '<span class="tiny muted">' + (r.tier ? Q.fmt(r.threshold) + ' ELO' : 'Below 1,000 ELO') + '</span></div>';
      }).join('') + '</div></div>';
  }

  async function load() {
    const d = await Q.get('/api/leaderboard?region=' + region + '&mode=' + mode);
    rows = d.players || [];
    pairs = d.pairs || [];
    rewards = d.rewards || [];
    renderRewards();
    render();
  }

  document.querySelectorAll('#region-seg button').forEach(function (b) {
    b.addEventListener('click', function () {
      region = b.dataset.v;
      document.querySelectorAll('#region-seg button').forEach(function (x) { x.classList.toggle('active', x === b); });
      load();
    });
  });
  document.querySelectorAll('#mode-seg button').forEach(function (b) {
    b.addEventListener('click', function () {
      mode = b.dataset.m;
      document.querySelectorAll('#mode-seg button').forEach(function (x) { x.classList.toggle('active', x === b); });
      load();
    });
  });
  document.getElementById('filter').addEventListener('input', render);
  (async function () {
    await Q.ready;
    renderSeason();
    renderRankLadder();
    load();
  })();

  function renderSeason() {
    Q.seasonBanner(document.getElementById('season-panel'), { hype: 'Get ready to play' });
  }
})();
