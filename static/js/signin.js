/* Sign-in page: persistent Steam identity, official Steam mark, verification errors. */
(function () {
  'use strict';
  const Q = window.Q;
  Q.ready.then(function () {
    const params = new URLSearchParams(location.search);
    const next = params.get('next') || '/lobby';
    let inClient = false;
    try { inClient = sessionStorage.getItem('q_client') === '1'; } catch (_) {}
    inClient = inClient || /Electron|QueuedClient/i.test(navigator.userAgent) ||
      document.cookie.indexOf('q_client=1') >= 0;
    if (params.get('error') === 'invite') {
      Q.toast('Queued is invite-only. Use a valid invite code from an existing player.', true);
    } else if (params.get('error')) {
      Q.toast('Steam sign-in could not be verified. Please try again.', true);
    }
    const user = Q.session.user;
    const cta = document.getElementById('steam-cta');
    if (user) {
      cta.innerHTML =
        '<div class="panel-plain" style="text-align:left;margin-bottom:16px">' +
          '<div style="display:flex;align-items:center;gap:12px">' + Q.avatarOf(user, 44) +
            '<div><strong>' + Q.esc(Q.nameOf(user)) + '</strong>' +
            (user.isCreator ? ' <span class="pill creator-chip">Creator</span>' : '') +
            '<div class="tiny muted">Signed in on every page</div></div>' +
          '</div>' +
          '<div style="margin-top:14px;display:flex;gap:10px;flex-wrap:wrap">' +
            '<a class="btn btn-primary btn-sm" href="' + Q.esc(next) + '">Continue →</a>' +
            '<button class="btn btn-ghost btn-sm" id="signout-btn">Sign out</button>' +
          '</div>' +
        '</div>';
      const so = document.getElementById('signout-btn');
      if (so) so.addEventListener('click', async function () {
        try { await Q.post('/api/auth/logout', {}); } catch (_) {}
        location.href = '/';
      });
    } else if (inClient) {
      cta.innerHTML =
        '<button class="btn btn-steam btn-lg" id="browser-login" disabled>' +
        '<img src="/assets/steam.svg" alt="" width="22" height="22"><span>Sign in in your browser</span></button>' +
        '<div class="tiny muted" id="browser-login-status" style="margin-top:10px">Preparing…</div>';
      const btn = document.getElementById('browser-login');
      const status = document.getElementById('browser-login-status');
      let device = null;
      const prep = async function () {
        try {
          device = await Q.post('/api/client/device', {});
          btn.disabled = false;
          status.textContent = 'Ready. This opens your browser.';
        } catch (e) {
          status.textContent = 'Could not prepare browser sign-in.';
        }
      };
      prep();
      btn.addEventListener('click', async function () {
        if (!device) return;
        // Open synchronously inside the click so the popup is never blocked.
        window.open(device.verifyUrl, '_blank');
        btn.disabled = true;
        status.textContent = 'Waiting for approval in your browser…';
        const deadline = Date.now() + (device.expiresIn || 600) * 1000;
        while (Date.now() < deadline) {
          await new Promise(function (r) { setTimeout(r, (device.interval || 2) * 1000); });
          let t;
          try { t = await Q.post('/api/client/token', { deviceCode: device.deviceCode }); } catch (_) { continue; }
          if (t.status === 'approved' && t.token) {
            location.href = '/client-auth?token=' + encodeURIComponent(t.token);
            return;
          }
          if (['expired', 'used', 'invalid'].indexOf(t.status) >= 0) break;
        }
        status.textContent = 'Sign-in expired. Preparing a new code…';
        btn.disabled = true;
        device = null;
        prep();
      });
    } else {
      cta.innerHTML = Q.steamButton('Sign in through Steam', next, true, true);
    }
    if (Q.session.config && Q.session.config.steamApiConfigured) {
      document.getElementById('steam-key-note').textContent = 'Public Steam name, avatar & country';
    }
  });
})();
