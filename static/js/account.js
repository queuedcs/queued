(function () {
  'use strict';
  const Q = window.Q;
  const root = document.getElementById('account-root');

  async function init() {
    await Q.ready;
    if (!Q.requireSignIn('/account')) return;
    const u = Q.session.user, cfg = Q.session.config || {};
    root.innerHTML =
      '<div class="section-head"><div><div class="eyebrow">Account</div><h1 style="font-size:clamp(30px,5vw,48px)">' +
      Q.avatarOf(u, 38) + ' ' + Q.esc(Q.nameOf(u)) + (u.isCreator ? ' ' + Q.creatorBadge() : '') +
      (u.staffTitle ? ' ' + Q.staffBadge(u.staffTitle) : '') + '</h1></div>' +
      '<button class="btn btn-sm btn-ghost" id="account-logout">Sign out</button></div>' +
      '<div class="panel" style="margin-bottom:20px">' +
        '<div class="panel-head"><h3>Steam identity</h3><span class="pill">Verified via OpenID</span></div>' +
        '<div class="kv"><span>SteamID64</span><span class="mono">' + Q.esc(u.steamid64) + '</span></div>' +
        '<div class="kv"><span>Display name</span><span>' + Q.esc(u.display_name || 'n/a') + '</span></div>' +
        '<div class="kv"><span>Country</span><span>' + Q.esc(u.country || 'n/a') + '</span></div>' +
        '<div class="kv"><span>Discord (optional)</span><span>' +
          (u.discordLinked ? Q.esc(u.discordName || 'Linked')
            : (cfg.discordConfigured ? '<a href="/api/auth/discord/login">Connect Discord</a>' : 'Not linked')) +
          ' · <a href="https://discord.gg/kH34jE8V8X" target="_blank" rel="noopener noreferrer">Join Queued Discord ↗</a>' +
        '</span></div>' +
        '<div class="kv"><span>Signed in</span><span>' + Q.timeAgo(u.last_seen_at) + '</span></div>' +
        (u.steam_profile_url ? '<a class="btn btn-sm btn-ghost" style="margin-top:14px" href="' + Q.esc(u.steam_profile_url) + '" target="_blank" rel="noopener noreferrer">Open Steam profile ↗</a>' : '') +
      '</div>' +
      '<div id="account-access" style="margin-bottom:20px"></div>' +
      '<div class="panel" style="margin-bottom:20px">' +
        '<div class="panel-head"><h3>Membership</h3>' + (u.tier ? Q.tierChip(u) : '<span class="pill pill-muted">Free</span>') + '</div>' +
        '<p class="tiny">Membership is activated only by signed Stripe webhook events. Plus lets you invite one accepted friend into your lobby, use lobby voice and queue as a duo. ' +
        Q.esc(u.paidMonths || 0) + ' cumulative paid month(s) counted toward your tier.</p>' +
        (u.hasPlus
          ? '<span class="pill">Active</span> <a class="btn btn-sm btn-ghost" href="/upgrade">Membership details</a>'
          : ((cfg.plusCheckout || cfg.plusPaymentLink || cfg.duoPaymentLink)
            ? '<a class="btn btn-primary" href="/upgrade">Get Queued Plus</a> <a class="btn btn-ghost" href="/upgrade">Details</a>'
            : '<a class="btn btn-ghost" href="/upgrade">See Plus &amp; tiers</a> <span class="pill pill-muted">Not on sale yet</span>')) +
      '</div>' +
      '<div class="panel">' +
        '<div class="panel-head"><h3>Shortcuts</h3></div>' +
        '<div style="display:flex;flex-wrap:wrap;gap:10px">' +
          '<a class="btn btn-sm" href="/u/' + encodeURIComponent(u.vanity || u.steamid64) + '">View &amp; customize profile</a>' +
          '<a class="btn btn-sm btn-ghost" href="/lobby">Play &amp; queue</a>' +
          '<a class="btn btn-sm btn-ghost" href="/friends">Friends &amp; messages</a>' +
          '<a class="btn btn-sm btn-ghost" href="/support">Support</a>' +
        '</div>' +
      '</div>';
    document.getElementById('account-access').innerHTML = Q.accessBox(u);
    const lo = document.getElementById('account-logout');
    if (lo) lo.addEventListener('click', async function () {
      try { await Q.post('/api/auth/logout', {}); } catch (_) {}
      location.href = '/';
    });
    const dq = new URLSearchParams(location.search).get('discord');
    if (dq === 'linked') Q.toast('Discord connected');
    else if (dq === 'taken') Q.toast('That Discord is already linked to another account', true);
    else if (dq === 'error') Q.toast('Discord connection failed', true);
    else if (dq === 'unconfigured') Q.toast('Discord linking is not configured yet', true);
  }
  init();
})();
