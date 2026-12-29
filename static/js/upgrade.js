(function () {
  'use strict';
  const Q = window.Q;
  const TIERS = [
    { name: 'Silver', months: 1, tone: 'silver', icon: '◆', blurb: 'Your first paid month. The ladder starts here.' },
    { name: 'Gold', months: 6, tone: 'gold', icon: '◆', blurb: 'Half a year. Gold shine on your profile.' },
    { name: 'Platinum', months: 12, tone: 'platinum', icon: '◆', blurb: 'One full year. Platinum edge.' },
    { name: 'Diamond', months: 24, tone: 'diamond', icon: '◆', blurb: 'Two years. Diamond light.' },
    { name: 'Onyx', months: 36, tone: 'onyx', icon: '◆', blurb: 'Three years. Onyx aura.' },
    { name: 'Legacy', months: 48, tone: 'legacy', icon: '✦', blurb: 'Four years. Legacy shimmer for good.' },
  ];
  async function init() {
    await Q.ready;
    const root = document.getElementById('upgrade-root');
    const u = Q.session.user, cfg = Q.session.config || {};
    const link = cfg.plusPaymentLink || cfg.duoPaymentLink || '';
    const paid = u ? (u.paidMonths || 0) : null;
    const creator = !!(u && u.isCreator);
    const staff = !!(u && u.isStaff);
    const fullAccess = creator || staff;
    const effective = fullAccess ? 48 : paid;
    let currentIdx = -1;
    if (effective !== null) TIERS.forEach(function (t, i) { if (effective >= t.months) currentIdx = i; });
    let cta;
    if (!u) {
      cta = Q.steamButton('Sign in with Steam first', '/upgrade') +
        '<p class="tiny muted" style="margin-top:10px">Plus unlocks after you are signed in and Stripe confirms payment.</p>';
    } else if (u.hasPlus) {
      cta = '<span class="pill">Active: ' + Q.esc(u.tier ? u.tier.name : 'Plus') + '</span>' +
        '<p class="tiny muted" style="margin-top:10px">' + Q.esc(u.paidMonths || 0) + ' cumulative paid month(s). Tenure keeps counting if you lapse and return.</p>';
    } else if (cfg.plusCheckout) {
      cta = '<button class="btn btn-primary btn-lg" id="plus-buy">Get Queued Plus</button>' +
        '<p class="tiny muted" style="margin-top:10px">Secure Stripe checkout. Queued never sees or stores your card details.</p>';
    } else if (link) {
      const plusRef = u && u.steamid64 ? ('plus_' + u.steamid64) : '';
      const href = Q.stripeRefUrl ? Q.stripeRefUrl(link, plusRef) : link;
      cta = '<a class="btn btn-primary btn-lg" href="' + Q.esc(href) + '" rel="noopener noreferrer">Get Queued Plus via Stripe</a>' +
        '<p class="tiny muted" style="margin-top:10px">Secure Stripe checkout. Queued never sees or stores your card details.</p>';
    } else {
      cta = '<span class="pill pill-muted">Not on sale yet</span><p class="tiny muted" style="margin-top:10px">Nothing on this page can charge you.</p>';
    }
    root.innerHTML =
      '<div class="cards-2">' +
        '<div class="card"><div class="num">FREE</div><h3>Solo queue</h3><p>Steam sign-in, access-code queue gate, friends &amp; messages, ranked ladder, full stats, customizable profile, season rewards.</p></div>' +
        '<div class="card" style="border-color:var(--accent)"><div class="num">PLUS · ' + Q.esc(cfg.plusPriceLabel || '$3.99/mo') + '</div><h3>Invite a friend</h3><p>Everything in Free, plus invite one accepted friend into your lobby and talk in lobby voice. Duo queue is temporarily disabled while solo 5v5 matchmaking is being finalized. Your paid-tenure tier badge shows on your profile, in lobbies and on the ladder.</p><div style="margin-top:14px">' + cta + '</div></div>' +
      '</div>' +
      '<div class="panel tenure-panel" style="margin-top:20px"><div class="panel-head"><h3>Paid-tenure tiers</h3><span class="pill pill-muted">Cumulative months</span></div>' +
      '<div class="tiny muted" style="margin-bottom:12px">' +
        (creator ? 'Creator access includes every tier.'
          : staff ? 'Staff access includes every tier.'
          : paid === null ? 'Sign in to see where you are.'
            : 'You have ' + paid + ' cumulative paid month(s).') + '</div>' +
      '<div class="tenure-ladder">' + TIERS.map(function (t, i) {
        const reached = effective !== null && effective >= t.months;
        const current = i === currentIdx;
        let status = '';
        if (effective !== null) {
          if (current) status = '<span class="pill">Your tier</span>';
          else if (reached) status = '<span class="pill pill-muted">Reached</span>';
          else status = '<span class="pill pill-muted">' + (t.months - effective) + ' month' + (t.months - effective === 1 ? '' : 's') + ' to go</span>';
        }
        return '<div class="tenure-card tone-' + t.tone + (reached ? ' reached' : '') + (current ? ' current' : '') + '">' +
          '<div class="tenure-emblem">' + t.icon + '</div>' +
          '<div style="flex:1;min-width:0"><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">' +
          '<strong>' + Q.esc(t.name) + '</strong><span class="tiny muted">' + t.months + '+ months</span>' + status + '</div>' +
          '<div class="tiny muted">' + Q.esc(t.blurb) + '</div></div></div>';
      }).join('') + '</div>' +
      '<p class="tiny muted" style="margin:10px 0 0">Lapsed months are remembered. Resubscribing resumes your tier count. It never resets. The checkmark is reserved for a future ID-verification badge.</p></div>';
    const buy = document.getElementById('plus-buy');
    if (buy) buy.addEventListener('click', async function () {
      buy.disabled = true;
      try {
        const d = await Q.post('/api/checkout/plus', {});
        location.href = d.url;
      } catch (e) {
        Q.toast(e.message, true);
        buy.disabled = false;
      }
    });
    const status = new URLSearchParams(location.search).get('checkout');
    if (status === 'success') Q.toast('Stripe is confirming your payment');
    if (status === 'cancel') Q.toast('Checkout cancelled');
  }
  init();
})();
