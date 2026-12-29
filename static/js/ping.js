/* Queued browser latency test to DatHost locations (WebSocket datPing/datPong). */
(function () {
  'use strict';
  const Q = (window.Q = window.Q || {});

  function median(values) {
    if (!values || !values.length) return null;
    const list = values.slice().sort(function (a, b) { return a - b; });
    const mid = Math.floor(list.length / 2);
    if (list.length % 2) return Math.round(list[mid]);
    return Math.round((list[mid - 1] + list[mid]) / 2);
  }

  function pingOne(loc, samples, timeoutMs) {
    return new Promise(function (resolve) {
      const id = loc && (loc.id || loc.location);
      const dns = loc && (loc.dns || String(id || '').replace(/_/g, '-') + '.dathost.net');
      if (!id || !dns || typeof WebSocket === 'undefined') { resolve(null); return; }
      let ws = null;
      let done = false;
      let sent = 0;
      let started = 0;
      let timer = null;
      const rtts = [];
      const need = Math.max(1, samples || 5);
      function finish() {
        if (done) return;
        done = true;
        if (timer) clearTimeout(timer);
        try { if (ws) ws.close(); } catch (_) {}
        const ms = median(rtts);
        resolve(ms == null ? null : { location: id, dns: dns, city: (loc && loc.city) || id, pingMs: ms, region: (loc && loc.region) || '' });
      }
      function arm(ms) {
        if (timer) clearTimeout(timer);
        timer = setTimeout(finish, ms);
      }
      function send() {
        if (done) return;
        started = Date.now();
        try { ws.send(JSON.stringify({ cmd: 'datPing' })); } catch (_) { finish(); }
      }
      try {
        ws = new WebSocket('wss://' + dns + '/console-server/');
      } catch (_) {
        resolve(null);
        return;
      }
      arm(timeoutMs || 6000);
      ws.onopen = function () {
        arm(timeoutMs || 6000);
        send();
      };
      ws.onmessage = function (ev) {
        if (done) return;
        let msg;
        try { msg = JSON.parse(ev.data); } catch (_) { return; }
        if (!msg || msg.cmd !== 'datPong') return;
        rtts.push(Math.max(1, Date.now() - started));
        sent += 1;
        if (sent >= need) { finish(); return; }
        arm(timeoutMs || 6000);
        send();
      };
      ws.onerror = function () { finish(); };
      ws.onclose = function () { finish(); };
    });
  }

  Q.pingDathostLocations = function (locations, opts) {
    const samples = (opts && opts.samples) || 5;
    const timeoutMs = (opts && opts.timeoutMs) || 6000;
    const list = Array.isArray(locations) ? locations : [];
    return Promise.all(list.map(function (loc) { return pingOne(loc, samples, timeoutMs); }))
      .then(function (rows) {
        return rows.filter(Boolean).sort(function (a, b) { return a.pingMs - b.pingMs; });
      });
  };
})();
