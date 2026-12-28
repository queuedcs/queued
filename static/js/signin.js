/* Sign-in page: persistent Steam identity, official Steam mark, verification errors. */
(function () {
  'use strict';
  const Q = window.Q;
  Q.ready.then(function () {
    const params = new URLSearchParams(location.search);
    const next = params.get('next') || '/lobby';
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
    } else if (window.queuedClient && window.queuedClient.browserLogin) {
      cta.innerHTML =
        '<button class="btn btn-steam btn-lg" id="browser-login">' +
        '<img src="/assets/steam.svg" alt="" width="22" height="22"><span>Sign in in your browser</span></button>' +
        '<div class="tiny muted" id="browser-login-status" style="margin-top:10px">Your browser opens, you sign in there, and this window updates.</div>';
      document.getElementById('browser-login').addEventListener('click', async function () {
        const b = this;
        const s = document.getElementById('browser-login-status');
        b.disabled = true;
        s.textContent = 'Opening your browser…';
        try {
          await window.queuedClient.browserLogin();
          s.textContent = 'Waiting for approval in your browser…';
        } catch (e) {
          s.textContent = 'Browser sign-in did not finish. Try again.';
          b.disabled = false;
        }
      });
    } else {
      cta.innerHTML = Q.steamButton('Sign in through Steam', next, true, true);
    }
    if (Q.session.config && Q.session.config.steamApiConfigured) {
      document.getElementById('steam-key-note').textContent = 'Public Steam name, avatar & country';
    }
  });
})();
