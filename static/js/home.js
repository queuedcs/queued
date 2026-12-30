(function () {
  'use strict';
  const Q = window.Q;
  const faqWebApp = document.getElementById('faq-open-webapp');
  if (faqWebApp) faqWebApp.addEventListener('click', function () { if (Q.openWebApp) Q.openWebApp(); });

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
    // Home hero shows only the Anubis chicken photo; static, no slideshow rotation.
    if (slides) {
      const anubis = (cfg.backdrops || []).filter(function (b) {
        return b.image && (String(b.city || '').toLowerCase() === 'anubis' || String(b.image).toLowerCase().indexOf('anubis') >= 0);
      })[0];
      const anubisSrc = (anubis && anubis.image) || '/assets/backdrops/anubis-temple.jpg';
      slides.innerHTML = '<div class="hero-slide hero-slide-anubis active"><img src="' + Q.esc(anubisSrc) + '" alt="Anubis chicken"></div>';
    }

    const rewards = document.getElementById('home-rewards');
    const list = cfg.rewards || [];
    function renderRewards(entries) {
      rewards.innerHTML = entries.map(function (r) {
        return '<div class="reward-row"><span class="reward-place">#' + r.place + '</span>' +
          (r.image ? '<img class="reward-img" src="' + Q.esc(r.image) + '" alt="">' : '') +
          '<strong>' + Q.esc(r.skin) + '</strong>' +
          (r.value ? '<span class="pill pill-muted">' + Q.esc(r.value) + '</span>' : '') +
          '<span class="tiny muted">Top ' + r.place + ' solo ladder</span>' +
          Q.rewardHolder(r) + '</div>';
      }).join('') +
        (entries.length >= (cfg.rewardSlots || 10) ? '' :
        '<div class="reward-row"><span class="reward-place">#4 to #' + (cfg.rewardSlots || 10) + '</span>' +
        '<span class="tiny muted">Additional season reward slots assigned by the owner</span></div>');
    }
    renderRewards(list);

    const box = document.getElementById('home-ladder');
    try {
      const data = await Q.get('/api/leaderboard?region=ALL');
      const players = data.players || [];
      renderRewards((data.rewards && data.rewards.length) ? data.rewards : list);
      const topCard = document.getElementById('top-stat');
      const topName = document.getElementById('top-player');
      const topSub = document.getElementById('top-sub');
      if (topName) {
        if (players.length) {
          const top = players[0];
          if (topCard) topCard.classList.add('has-player');
          topName.setAttribute('data-player-id', top.steamid64 || '');
          topName.setAttribute('data-player-name', top.display_name || '');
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
            '<td><span class="lb-agent" data-player-id="' + Q.esc(p.steamid64 || '') + '" data-player-name="' + Q.esc(p.display_name || '') + '">' + (p.avatar ? '<img src="' + Q.esc(p.avatar) + '" alt="" style="width:26px;height:26px">' : '') +
            '<a href="/u/' + encodeURIComponent(p.vanity || p.steamid64) + '">' + Q.esc(p.display_name) + '</a>' +
            (p.isCreator ? '<span class="pill creator-chip">Creator</span>' : '') + '</span></td>' +
            '<td>' + Q.rankBadge(p) + '</td>' +
            '<td>' + Q.fmt(p.elo) + '</td><td>' + p.matches + '</td><td>' + p.wins + '/' + (p.matches - p.wins) + '</td>' +
            '<td>' + p.winrate + '%</td><td>' + (p.reward ? Q.esc(p.reward) : 'None') + '</td></tr>';
        }).join('') + '</tbody></table>';
    } catch (e) {
      box.innerHTML = '<div class="empty"><strong>Could not load rankings</strong>' + Q.esc(e.message) + '</div>';
    }
  }
  init();
})();
