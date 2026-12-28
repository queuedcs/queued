(function () {
  'use strict';
  const Q = window.Q;

  async function init() {
    await Q.ready;
    const code = new URLSearchParams(location.search).get('code') || '';
    const box = document.getElementById('client-login-box');
    if (!code) {
      box.innerHTML = '<div class="empty"><strong>No code</strong>Open the sign-in link from your Queued client.</div>';
      return;
    }
    const user = Q.session.user;
    if (!user) {
      box.innerHTML =
        '<div class="eyebrow">Client sign-in</div>' +
        '<h1 style="font-size:clamp(26px,5vw,38px)">Approve this client</h1>' +
        '<p>Sign in with Steam, then approve the code shown in your client.</p>' +
        '<div class="code-box" style="margin:10px 0 18px">' + Q.esc(code) + '</div>' +
        Q.steamButton('Sign in through Steam', '/client-login?code=' + encodeURIComponent(code), true, true);
      return;
    }
    box.innerHTML =
      '<div class="eyebrow">Client sign-in</div>' +
      '<h1 style="font-size:clamp(26px,5vw,38px)">Approve this client?</h1>' +
      '<div class="kv"><span>Signed in as</span><span>' + Q.esc(Q.nameOf(user)) + '</span></div>' +
      '<div class="kv"><span>Code</span><span class="mono">' + Q.esc(code) + '</span></div>' +
      '<p class="tiny muted">Only approve if you just started this from your Queued client.</p>' +
      '<button class="btn btn-primary" id="approve-client">Approve client</button>' +
      '<div class="tiny muted" id="approve-msg" style="margin-top:10px"></div>';
    document.getElementById('approve-client').addEventListener('click', async function () {
      this.disabled = true;
      try {
        await Q.post('/api/client/approve', { userCode: code });
        document.getElementById('approve-msg').textContent = 'Approved. You can return to the client.';
      } catch (e) {
        document.getElementById('approve-msg').textContent = e.message;
        this.disabled = false;
      }
    });
  }
  init();
})();
