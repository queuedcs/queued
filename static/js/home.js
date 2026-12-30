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
      document.body.classList.add('home-signed-in');
      document.body.classList.toggle('home-queue-locked', !s.user.canMatchmake);
      const actions = document.getElementById('hero-actions');
      actions.innerHTML =
        '<a class="btn btn-lg btn-primary" href="/lobby">Open your lobby</a>' +
        '<a class="btn btn-lg btn-ghost" href="/u/' + encodeURIComponent(s.user.vanity || s.user.steamid64) + '">Your profile</a>';
      const free = document.getElementById('free-cta');
      if (free) {
        free.innerHTML = '<span class="pill">Signed in as ' + Q.esc(Q.nameOf(s.user)) + '</span>';
        free.classList.add('home-cta-centered', 'home-cta-lowered', 'home-cta-user');
      }
      const invite = document.getElementById('home-invite');
      invite.innerHTML = Q.accessBox(s.user, { home: true });
      invite.classList.remove('home-invite-preview');
    } else if (Q.accessPreview) {
      const invite = document.getElementById('home-invite');
      invite.innerHTML = Q.accessPreview();
      invite.classList.add('home-invite-preview');
    }

    const plus = document.getElementById('plus-cta');
    if (s.user && s.user.hasPlus) {
      plus.innerHTML = '<span class="pill">Active member</span>';
      plus.classList.add('home-cta-centered', 'home-cta-member');
    } else if (cfg.plusCheckout) {
      plus.innerHTML = '<a class="btn btn-primary" href="/upgrade">Get Queued Plus</a>';
      plus.classList.add('home-cta-centered');
    } else if (cfg.plusPaymentLink || cfg.duoPaymentLink) {
      const plusLink = cfg.plusPaymentLink || cfg.duoPaymentLink;
      if (s.user && s.user.steamid64) {
        const href = Q.stripeRefUrl ? Q.stripeRefUrl(plusLink, 'plus_' + s.user.steamid64) : plusLink;
        plus.innerHTML = '<a class="btn btn-primary" href="' + Q.esc(href) +
          '" rel="noopener noreferrer">Get Queued Plus via Stripe</a>';
      } else {
        plus.innerHTML = '<a class="btn btn-primary" href="/upgrade">Get Queued Plus</a>';
      }
      plus.classList.add('home-cta-centered');
    } else {
      plus.innerHTML = '<span class="pill pill-muted">Not on sale yet</span>';
    }

    const slides = document.getElementById('hero-slides');
    // Home hero slideshow: rotate through all configured map-site backdrops with a 1s crossfade.
    if (slides) {
      const shots = (cfg.backdrops || []).filter(function (b) { return b && b.image; });
      if (!shots.length) shots.push({ city: 'Anubis', image: '/assets/backdrops/anubis-temple.jpg' });
      function slideClass(b) {
        const city = String(b.city || '').toLowerCase();
        const image = String(b.image || '').toLowerCase();
        const extra = (city === 'anubis' || image.indexOf('anubis') >= 0) ? ' hero-slide-anubis'
          : ((city === 'cache' || image.indexOf('cache-b') >= 0) ? ' hero-slide-cache' : '');
        return 'hero-slide' + extra;
      }
      slides.innerHTML = shots.map(function (b, i) {
        const label = (b.city || 'Map') + (b.site ? ' · ' + b.site : '');
        return '<div class="' + slideClass(b) + (i === 0 ? ' active' : '') + '">' +
          '<img src="' + Q.esc(b.image) + '" alt="' + Q.esc(label) + ' backdrop"></div>';
      }).join('');
      if (shots.length > 1) {
        let cur = 0;
        setInterval(function () {
          if (document.visibilityState === 'hidden') return;
          const els = slides.querySelectorAll('.hero-slide');
          if (!els.length) return;
          els[cur].classList.remove('active');
          cur = (cur + 1) % els.length;
          els[cur].classList.add('active');
        }, 5000);
      }
    }

    const rewards = document.getElementById('home-rewards');
    const list = cfg.rewards || [];
    function renderRewards(entries) {
      rewards.innerHTML = entries.map(function (r) {
        return '<div class="reward-row reward-list-row"><span class="reward-place' + (r.place === 1 ? ' top-place' : '') + '">#' + r.place + '</span>' +
          Q.rewardHolder(r) +
          '<div class="reward-weapon-info">' +
            '<strong class="reward-skin">' + Q.esc(r.skin) + '</strong>' +
            '<div class="reward-meta">' +
              (r.value ? '<span class="reward-price">' + Q.esc(String(r.value).replace(/^~\s*/, '')) + '</span>' : '') +
            '</div>' +
          '</div>' +
          (r.image ? '<img class="reward-img" src="' + Q.esc(r.image) + '" alt="' + Q.esc(r.skin || '') + '">' : '') +
          '</div>';
      }).join('') +
        (entries.length >= (cfg.rewardSlots || 10) ? '' :
        '<div class="reward-row"><span class="reward-place">#4 to #' + (cfg.rewardSlots || 10) + '</span>' +
        '<span class="tiny muted">Additional season reward slots assigned by the owner</span></div>');
    }
    renderRewards(list);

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
    } catch (e) {
      // The reward list stays visible without holders if the rankings request fails.
    }
  }
  init();
})();
