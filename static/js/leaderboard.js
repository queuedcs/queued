(function () {
  'use strict';
  const Q = window.Q;
  let region = 'NA', rows = [], rewards = [], rankCounts = null;

  function empty(title, body) {
    return '<div class="empty"><strong>' + Q.esc(title) + '</strong>' + Q.esc(body) + '</div>';
  }

  function render() {
    const q = document.getElementById('filter').value.trim().toLowerCase();
    const box = document.getElementById('ladder');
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
    if (!rewards.length) { el.innerHTML = ''; return; }
    const seasonName = (((Q.session && Q.session.config) || {}).season || {}).name || '';
    el.innerHTML = '<div class="panel"><div class="panel-head panel-head-rewards"><h3>Season rank rewards</h3>' +
      '<div class="season-awards-note"><span class="season-awards-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M8 4h8v4a4 4 0 0 1-8 0V4Z"/><path d="M8 5H4.5v1A3.5 3.5 0 0 0 8 9.5"/><path d="M16 5h3.5v1A3.5 3.5 0 0 1 16 9.5"/><path d="M12 12v4"/><path d="M9 20h6"/><path d="M10 16h4v4h-4z"/></svg></span><span class="season-awards-text">Season awards are gifted at end of season.</span></div>' +
      '<span class="pill">' + Q.esc(seasonName || 'Season') + ' · Top 10</span></div>' +
      rewards.map(function (r) {
        return '<div class="reward-row reward-list-row"><span class="reward-place' + (r.place === 1 ? ' top-place' : '') + '">#' + r.place + '</span>' +
          Q.rewardHolder(r) +
          '<div class="reward-weapon-info">' +
            '<strong class="reward-skin">' + Q.esc(r.skin) + '</strong>' +
            (r.value ? '<div class="reward-meta"><span class="reward-price">' + Q.esc(String(r.value).replace(/^~\s*/, '')) + '</span></div>' : '') +
          '</div>' +
          (r.image ? '<img class="reward-img" src="' + Q.esc(r.image) + '" alt="' + Q.esc(r.skin || '') + '">' : '') +
          '</div>';
      }).join('') +
      '</div>';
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
      '<span class="pill pill-muted">1,000 → 8,000</span></div>' +
      '<p class="tiny muted" style="margin:0 0 12px">ELO starts at ' + Q.fmt(isFinite(Number(rules.start)) ? Number(rules.start) : 1000) +
      '. Wins are +' + abs(rules.soloWin, 35) + ' and losses −' + abs(rules.soloLoss, 35) +
      '; if duo queued you receive +' + abs(rules.duoWin, 20) + ' for a win and −' + abs(rules.duoLoss, 50) + ' for a loss' +
      '. Queued matches players within ' + Q.fmt(isFinite(Number(rules.range)) ? Number(rules.range) : 1000) +
      ' ELO.</p>' +
      '<div class="rank-ladder">' + ranks.map(function (r) {
        const n = Array.isArray(rankCounts) && rankCounts[r.tier] != null ? Math.max(0, Number(rankCounts[r.tier]) || 0) : null;
        const countHtml = n === null ? '' :
          '<span class="rank-count' + (n ? '' : ' zero') + '" title="' + Q.esc(n + (n === 1 ? ' player' : ' players') + ' currently in ' + r.name) + '">' +
          Q.fmt(n) + ' ' + (n === 1 ? 'player' : 'players') + '</span>';
        return '<div class="rank-ladder-item">' +
          Q.rankLevel({ rank: r.name, rankColor: r.color, rankTier: r.tier, elo: r.threshold }, 'rank-level-sm') +
          '<span class="rank-ladder-name">' + Q.esc(r.name) + '</span>' +
          countHtml +
          '<span class="tiny muted rank-range">' + (r.tier ? Q.fmt(r.threshold) + ' ELO' : 'Below 1,000 ELO') + '</span></div>';
      }).join('') + '</div></div>';
  }

  async function load() {
    const d = await Q.get('/api/leaderboard?region=' + region);
    rows = d.players || [];
    rewards = d.rewards || [];
    if (Array.isArray(d.rankCounts)) rankCounts = d.rankCounts;
    renderRewards();
    render();
    renderRankLadder();
  }

  document.querySelectorAll('#region-seg button').forEach(function (b) {
    b.addEventListener('click', function () {
      region = b.dataset.v;
      document.querySelectorAll('#region-seg button').forEach(function (x) { x.classList.toggle('active', x === b); });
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
