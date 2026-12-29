/* Queued API client — no secrets in frontend, no fabricated values. */
(function () {
  'use strict';
  const Q = (window.Q = window.Q || {});

  Q.get = async function (url, retry) {
    let res;
    try {
      res = await fetch(url, { credentials: 'same-origin', headers: { Accept: 'application/json' } });
    } catch (e) {
      if (retry === false) throw e;
      await new Promise(function (r) { setTimeout(r, 400); });
      return Q.get(url, false);
    }
    if (res.status >= 500 && retry !== false) {
      await new Promise(function (r) { setTimeout(r, 400); });
      return Q.get(url, false);
    }
    let data = {};
    try { data = await res.json(); } catch (_) {}
    if (!res.ok) {
      const err = new Error(data.error || ('Request failed (' + res.status + ')'));
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  };

  Q.stripeRefUrl = function (url, ref) {
    if (!url || !ref) return url || '';
    try {
      const u = new URL(url, location.origin);
      u.searchParams.set('client_reference_id', ref);
      return u.toString();
    } catch (_) {
      return url + (url.indexOf('?') >= 0 ? '&' : '?') + 'client_reference_id=' + encodeURIComponent(ref);
    }
  };

  Q.post = async function (url, body) {
    const res = await fetch(url, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify(body || {}),
    });
    let data = {};
    try { data = await res.json(); } catch (_) {}
    if (!res.ok) {
      const err = new Error(data.error || ('Request failed (' + res.status + ')'));
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  };

  Q.esc = function (s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c];
    });
  };

  Q.fmt = function (n) {
    const v = Number(n || 0);
    return Number.isFinite(v) ? v.toLocaleString() : '0';
  };

  Q.timeAgo = function (ts) {
    if (!ts) return 'Unknown';
    const d = Math.max(0, Math.floor(Date.now() / 1000) - Number(ts));
    if (d < 60) return d + 's ago';
    if (d < 3600) return Math.floor(d / 60) + 'm ago';
    if (d < 86400) return Math.floor(d / 3600) + 'h ago';
    return Math.floor(d / 86400) + 'd ago';
  };

  Q.session = null;
  Q.ready = (async function () {
    try { Q.session = await Q.get('/api/me'); } catch (_) { Q.session = { user: null, config: {} }; }
    return Q.session;
  })();

  Q.requireSignIn = function (next) {
    if (Q.session && Q.session.user) return true;
    location.href = '/signin?next=' + encodeURIComponent(next || location.pathname + location.search);
    return false;
  };

  Q.toast = function (msg, isErr) {
    let wrap = document.querySelector('.toast-wrap');
    if (!wrap) {
      wrap = document.createElement('div');
      wrap.className = 'toast-wrap';
      document.body.appendChild(wrap);
    }
    const el = document.createElement('div');
    el.className = 'toast' + (isErr ? ' err' : '');
    el.textContent = msg;
    wrap.appendChild(el);
    setTimeout(function () { el.remove(); }, 4600);
  };
})();
