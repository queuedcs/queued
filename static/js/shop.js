(function () {
  'use strict';
  const Q = window.Q;
  let all = [], owned = [], links = {}, user = null, filter = 'all', paymentLink = '';

  function preview(c) {
    if (c.kind === 'background') return '<div class="cos-preview ' + Q.esc(c.css_value) + '" style="width:100%"></div>';
    if (c.kind === 'frame') return '<div class="cos-preview"><div class="avatar-box ' + Q.esc(c.css_value) + '" style="margin:0;width:56px;height:56px;font-size:20px">Q</div></div>';
    return '<div class="cos-preview"><span class="rank-badge"><span class="rank-dot"></span>' + Q.esc(c.name) + '</span></div>';
  }

  function money(cents) {
    return cents ? '$' + (cents / 100).toFixed(2) : '';
  }

  function card(c) {
    const have = owned.indexOf(c.id) >= 0;
    const equipped = user && user[c.kind] === c.id;
    const link = links[c.id] || paymentLink || '';
    const price = money(c.price_cents);
    let action;
    if (!user) {
      action = '<a class="btn btn-sm" href="/signin?next=%2Fshop">Sign in to ' +
        (c.tier === 'paid' ? 'unlock' : 'equip') + '</a>';
    } else if (have) {
      action = equipped
        ? '<button class="btn btn-sm btn-ghost" disabled>Equipped</button>'
        : '<button class="btn btn-sm btn-primary" data-equip="' + Q.esc(c.id) + '">Equip</button>';
    } else if (c.tier === 'paid' && link) {
      action = '<a class="btn btn-sm" href="' + Q.esc(link) + '" rel="noopener noreferrer">Unlock' + (price ? ' · ' + price : '') + '</a>';
    } else if (c.tier === 'paid') {
      action = '<span class="pill pill-muted">' + (price ? price + ' · ' : '') + 'not on sale yet</span>';
    } else {
      action = '<span class="pill pill-muted">Unavailable</span>';
    }
    return '<div class="cos-card">' + preview(c) +
      '<div class="cos-body"><div class="eyebrow" style="font-size:10px">' + Q.esc(c.kind) + ' · ' + Q.esc(c.tier) + '</div>' +
      '<h4>' + Q.esc(c.name) + '</h4><p>' + Q.esc(c.description) + '</p>' +
      (price && !have ? '<div class="tiny muted" style="margin-bottom:8px">' + Q.esc(price) + '</div>' : '') +
      action + '</div></div>';
  }

  function render() {
    const box = document.getElementById('cosmetics');
    const items = all.filter(function (c) { return c.tier !== 'creator' && (filter === 'all' || c.kind === filter); });
    box.innerHTML = items.length ? items.map(card).join('')
      : '<div class="empty"><strong>Nothing here yet</strong>No cosmetics in this category.</div>';
    box.querySelectorAll('[data-equip]').forEach(function (b) {
      b.addEventListener('click', async function () {
        try {
          await Q.post('/api/cosmetics/equip', { id: b.dataset.equip });
          Q.toast('Equipped');
          Q.session = await Q.get('/api/me');
          user = Q.session.user;
          owned = (await Q.get('/api/cosmetics')).owned || owned;
          render();
        } catch (e) { Q.toast(e.message, true); }
      });
    });
  }

  async function load() {
    await Q.ready;
    const d = await Q.get('/api/cosmetics');
    all = d.cosmetics || [];
    owned = d.owned || [];
    links = d.links || {};
    paymentLink = d.paymentLink || '';
    user = Q.session.user;
    document.querySelectorAll('#shop-filter button').forEach(function (b) {
      b.addEventListener('click', function () {
        filter = b.dataset.kind;
        document.querySelectorAll('#shop-filter button').forEach(function (x) { x.classList.toggle('active', x === b); });
        render();
      });
    });
    if (!user) {
      document.getElementById('shop-notice').innerHTML =
        '<div class="notice">You can browse everything. <a href="/signin?next=%2Fshop">Sign in with Steam</a> to buy or equip.</div>';
    } else if (!Object.keys(links).length && !paymentLink) {
      document.getElementById('shop-notice').innerHTML =
        '<div class="notice">Cosmetics are previews for now. Stripe links are added by the owner before anything can be bought.</div>';
    }
    render();
  }
  load();
})();
