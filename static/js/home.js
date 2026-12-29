(function () {
  'use strict';
  const Q = window.Q;

  async function init() {
    await Q.ready;
    const s = Q.session;
    const cfg = s.config || {};

    if (cfg.announcement) {
      document.getElementById('announcement').innerHTML =
        '<div class="notice">' + Q.esc(cfg.announcement) + '</div>';
    }
    Q.seasonBanner(document.getElementById('season-strip'), { hype: 'Get ready to play' });
    Object.keys(cfg.counts || {}).forEach(function (k) {
      document.querySelectorAll('[data-count="' + k + '"]').forEach(function (el) {
        el.textContent = Q.fmt(cfg.counts[k]);
      });
    });
    const srv = document.getElementById('srv-state');
    if (srv) {
      const cloudMode = cfg.serverMode === 'dathost' || cfg.serverMode === 'mixed';
      srv.textContent = cfg.matchmakingOpen
        ? ('Live' + (cfg.serverAddr ? ' · ' + cfg.serverAddr : (cloudMode ? ' · DatHost cloud' : '')))
        : (cfg.serverAddr ? 'Configured · queue paused'
          : (cloudMode ? 'DatHost cloud ready · queue paused' : 'Not configured. Queues open when a real server is live'));
      document.querySelector('#live-strip .live-dot').className =
        'live-dot' + (cfg.matchmakingOpen ? ' on' : '');
    }

    if (s.user) {
      const actions = document.getElementById('hero-actions');
      actions.innerHTML =
        '<a class="btn btn-lg btn-primary" href="/lobby">Open your lobby</a>' +
        '<a class="btn btn-lg btn-ghost" href="/u/' + encodeURIComponent(s.user.vanity || s.user.steamid64) + '">Your profile</a>';
      const free = document.getElementById('free-cta');
      if (free) free.innerHTML = '<span class="pill">Signed in as ' + Q.esc(Q.nameOf(s.user)) + '</span>';
      document.getElementById('home-invite').innerHTML = Q.accessBox(s.user);
    }

    const plus = document.getElementById('plus-cta');
    if (s.user && s.user.hasPlus) {
      plus.innerHTML = '<span class="pill">Active member</span>';
    } else if (cfg.plusCheckout) {
      plus.innerHTML = '<a class="btn btn-primary" href="/upgrade">Get Queued Plus</a>';
    } else if (cfg.plusPaymentLink || cfg.duoPaymentLink) {
      const plusLink = cfg.plusPaymentLink || cfg.duoPaymentLink;
      if (s.user && s.user.steamid64) {
        const href = Q.stripeRefUrl ? Q.stripeRefUrl(plusLink, 'plus_' + s.user.steamid64) : plusLink;
        plus.innerHTML = '<a class="btn btn-primary" href="' + Q.esc(href) +
          '" rel="noopener noreferrer">Get Queued Plus via Stripe</a>';
      } else {
        plus.innerHTML = '<a class="btn btn-primary" href="/upgrade">Get Queued Plus</a>';
      }
    } else {
      plus.innerHTML = '<span class="pill pill-muted">Not on sale yet</span>';
    }

    const slides = document.getElementById('hero-slides');
    const shots = (cfg.backdrops || []).filter(function (b) { return b.image; });
    if (slides && shots.length) {
      let cur = 0;
      slides.innerHTML = shots.map(function (b, i) {
        const isCache = b.city === 'Cache' || String(b.image || '').indexOf('cache-b') >= 0;
        return '<div class="hero-slide' + (i === 0 ? ' active' : '') + (isCache ? ' hero-slide-cache' : '') + '"><img src="' + Q.esc(b.image) + '" alt=""></div>';
      }).join('');
      function showShot(i) {
        cur = i;
        slides.querySelectorAll('.hero-slide').forEach(function (el, j) { el.classList.toggle('active', j === cur); });
      }
      if (shots.length > 1) setInterval(function () {
        if (document.visibilityState === 'hidden') return;
        showShot((cur + 1) % shots.length);
      }, 5000);
    }

    const rewards = document.getElementById('home-rewards');
    const list = cfg.rewards || [];
    rewards.innerHTML = list.map(function (r) {
      return '<div class="reward-row"><span class="reward-place">#' + r.place + '</span>' +
        (r.image ? '<img class="reward-img" src="' + Q.esc(r.image) + '" alt="">' : '') +
        '<strong>' + Q.esc(r.skin) + '</strong>' +
        (r.value ? '<span class="pill pill-muted">' + Q.esc(r.value) + '</span>' : '') +
        '<span class="tiny muted">Top ' + r.place + ' solo ladder</span></div>';
    }).join('') +
      (list.length >= (cfg.rewardSlots || 10) ? '' :
      '<div class="reward-row"><span class="reward-place">#4 to #' + (cfg.rewardSlots || 10) + '</span>' +
      '<span class="tiny muted">Additional season reward slots assigned by the owner</span></div>');

    const box = document.getElementById('home-ladder');
    try {
      const data = await Q.get('/api/leaderboard?region=ALL');
      const players = data.players || [];
      const topCard = document.getElementById('top-stat');
      const topName = document.getElementById('top-player');
      const topSub = document.getElementById('top-sub');
      if (topName) {
        if (players.length) {
          const top = players[0];
          if (topCard) topCard.classList.add('has-player');
          topName.innerHTML = (top.avatar ? '<img src="' + Q.esc(top.avatar) + '" alt="">' : '') +
            '<a href="/u/' + encodeURIComponent(top.vanity || top.steamid64) + '">' + Q.esc(top.display_name) + '</a>';
          topSub.textContent = top.rank + ' · ' + Q.fmt(top.elo) + ' ELO';
        } else {
          if (topCard) topCard.classList.remove('has-player');
          topName.textContent = 'Open';
          topSub.textContent = 'No ranked players yet';
        }
      }
      if (!players.length) {
        box.innerHTML = '<div class="empty"><strong>No ranked players yet</strong>' +
          'Zero players have signed in and completed a match. Be the first on the board.</div>';
        return;
      }
      box.innerHTML = '<table><thead><tr><th>#</th><th>Player</th><th>Rank</th><th>ELO</th><th>Matches</th><th>W/L</th><th>Win %</th><th>Reward</th></tr></thead><tbody>' +
        players.slice(0, 8).map(function (p, i) {
          return '<tr><td class="rank-col">' + (i + 1) + '</td>' +
            '<td><span class="lb-agent">' + (p.avatar ? '<img src="' + Q.esc(p.avatar) + '" alt="" style="width:26px;height:26px">' : '') +
            '<a href="/u/' + encodeURIComponent(p.vanity || p.steamid64) + '">' + Q.esc(p.display_name) + '</a>' +
            (p.isCreator ? '<span class="pill creator-chip">Creator</span>' : '') + '</span></td>' +
            '<td><span class="rank-badge"><span class="rank-dot" style="background:' + Q.esc(p.rankColor) + '"></span>' + Q.esc(p.rank) + '</span></td>' +
            '<td>' + Q.fmt(p.elo) + '</td><td>' + p.matches + '</td><td>' + p.wins + '/' + (p.matches - p.wins) + '</td>' +
            '<td>' + p.winrate + '%</td><td>' + (p.reward ? Q.esc(p.reward) : 'None') + '</td></tr>';
        }).join('') + '</tbody></table>';
    } catch (e) {
      box.innerHTML = '<div class="empty"><strong>Could not load rankings</strong>' + Q.esc(e.message) + '</div>';
    }
  }
  init();
})();
