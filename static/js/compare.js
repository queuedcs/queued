(function () {
  'use strict';
  const Q = window.Q;

  function card(p) {
    if (!p) return '<div class="empty"><strong>Profile not found</strong></div>';
    const s = p.stats || {};
    return '<div class="panel" data-player-id="' + Q.esc(p.steamid64 || '') + '" data-player-name="' + Q.esc(Q.nameOf(p)) + '">' +
      '<div class="panel-head"><h3>' + Q.avatarOf(p, 28) + ' ' + Q.esc(Q.nameOf(p)) +
      (p.isCreator ? ' <span class="pill creator-chip">Creator</span>' : '') +
      '</h3><span class="rank-badge"><span class="rank-dot" style="background:' + Q.esc(p.rankColor) + '"></span>' + Q.esc(p.rank) + '</span></div>' +
      '<div class="stat-grid">' +
      '<div class="stat"><div class="k">Solo ELO</div><div class="v">' + Q.fmt(p.elo) + '</div></div>' +
      '<div class="stat"><div class="k">Matches</div><div class="v">' + Q.fmt(s.matches) + '</div></div>' +
      '<div class="stat"><div class="k">Win rate</div><div class="v">' + (s.matches ? s.winrate + '%' : 'n/a') + '</div></div>' +
      '<div class="stat"><div class="k">K/D</div><div class="v">' + (s.matches ? s.kd : 'n/a') + '</div></div>' +
      '<div class="stat"><div class="k">ADR</div><div class="v">' + (s.matches ? s.adr : 'n/a') + '</div></div>' +
      '<div class="stat"><div class="k">HS %</div><div class="v">' + (s.matches ? s.hs_pct : 'n/a') + '</div></div>' +
      '<div class="stat"><div class="k">KAST</div><div class="v">' + (s.matches ? (s.kastKnown ? s.kast + '%' : '—') : 'n/a') + '</div></div>' +
      '<div class="stat"><div class="k">Rating</div><div class="v">' + (s.matches ? (s.ratingKnown ? s.rating : '—') : 'n/a') + '</div></div>' +
      '</div><div style="margin-top:14px"><a class="btn btn-sm btn-ghost" href="/u/' + encodeURIComponent(p.vanity || p.steamid64) + '">Open full profile →</a></div></div>';
  }

  async function run() {
    const a = document.getElementById('a').value.trim();
    const b = document.getElementById('b').value.trim();
    const box = document.getElementById('result');
    if (!a || !b) { Q.toast('Enter both players', true); return; }
    const out = await Promise.all([a, b].map(function (x) {
      return Q.get('/api/profile/' + encodeURIComponent(x)).then(function (d) { return d.profile; }).catch(function () { return null; });
    }));
    history.replaceState(null, '', '/compare?a=' + encodeURIComponent(a) + '&b=' + encodeURIComponent(b));
    box.innerHTML = '<div class="compare-grid">' + card(out[0]) + card(out[1]) + '</div>' +
      '<div class="panel" style="margin-top:18px"><div class="panel-head"><h3>Stat overlay</h3>' +
      '<span class="tiny muted"><span style="color:var(--accent)">■ Player A</span> &nbsp; <span style="color:var(--cyan)">■ Player B</span></span></div>' +
      '<div class="chart-box"><canvas id="compare-canvas" style="height:260px"></canvas></div></div>';
    Q.drawCompareRadar(document.getElementById('compare-canvas'), out[0] && out[0].stats, out[1] && out[1].stats);
  }

  document.getElementById('go').addEventListener('click', run);
  (async function () {
    await Q.ready;
    if (!Q.requireSignIn('/compare')) return;
    const q = new URLSearchParams(location.search);
    const me = Q.session.user;
    document.getElementById('a').value = q.get('a') || (me ? (me.vanity || me.steamid64) : '');
    document.getElementById('b').value = q.get('b') || '';
    if (me && !q.get('a') && !q.get('b')) {
      document.getElementById('result').innerHTML =
        '<div class="empty"><strong>Compare with another player</strong>' +
        'Enter their vanity URL or SteamID64 to compare real stats.</div>';
    }
    if (document.getElementById('a').value && document.getElementById('b').value) run();
  })();
})();
