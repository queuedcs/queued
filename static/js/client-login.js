(function () {
  'use strict';
  const Q = window.Q;
  const WARNING =
    '<div class="notice warn" style="margin:14px 0">' +
    '<strong>You are approving the Queued Windows client, not a website sign-in.</strong> ' +
    'Only approve if you just clicked “Sign in in your browser” in the Queued app on your own PC. ' +
    'Never share this code or approve a link someone sent you. Codes expire in 5 minutes.' +
    '</div>';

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
        '<div class="eyebrow">Queued Windows client</div>' +
        '<h1 style="font-size:clamp(26px,5vw,38px)">Approve this client</h1>' +
        WARNING +
        '<p>Sign in with Steam, then approve the code shown in your client.</p>' +
        '<div class="code-box" style="margin:10px 0 18px">' + Q.esc(code) + '</div>' +
        Q.steamButton('Sign in through Steam', '/client-login?code=' + encodeURIComponent(code), true, true);
      return;
    }
    box.innerHTML =
      '<div class="eyebrow">Queued Windows client</div>' +
      '<h1 style="font-size:clamp(26px,5vw,38px)">Approve this client?</h1>' +
      WARNING +
      '<div class="kv"><span>Signed in as</span><span>' + Q.esc(Q.nameOf(user)) + '</span></div>' +
      '<div class="kv"><span>Code</span><span class="mono">' + Q.esc(code) + '</span></div>' +
      '<p class="tiny muted">Only approve if you just started this from your Queued Windows client.</p>' +
      '<button class="btn btn-primary" id="approve-client">Approve Queued Windows client</button>' +
      '<div class="tiny muted" id="approve-msg" style="margin-top:10px"></div>';

    let nonce = '';
    const loadNonce = async function () {
      const d = await Q.get('/api/client/approval?code=' + encodeURIComponent(code), false);
      nonce = d.nonce || '';
    };
    try { await loadNonce(); } catch (_) {}

    document.getElementById('approve-client').addEventListener('click', async function () {
      this.disabled = true;
      const msg = document.getElementById('approve-msg');
      try {
        if (!nonce) await loadNonce();
        await Q.post('/api/client/approve', { userCode: code, approvalNonce: nonce });
        msg.textContent = 'Approved. You can return to the Queued Windows client.';
      } catch (e) {
        msg.textContent = e.message;
        try { await loadNonce(); } catch (_) {}
        this.disabled = false;
      }
    });
  }
  init();
})();
