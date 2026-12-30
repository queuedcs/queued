/* Dependency-free canvas charts for real Queued match data. */
(function () {
  'use strict';
  const Q = (window.Q = window.Q || {});

  function css(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || '#6cb4ff';
  }

  Q.drawEloChart = function (canvas, history, currentElo) {
    if (!canvas) return;
    const dpr = window.devicePixelRatio || 1;
    const w = canvas.clientWidth || 400, h = canvas.clientHeight || 170;
    canvas.width = w * dpr; canvas.height = h * dpr;
    const c = canvas.getContext('2d');
    c.scale(dpr, dpr);
    c.clearRect(0, 0, w, h);
    const accent = css('--accent'), line = css('--line'), muted = css('--muted');
    const startElo = Number((Q.session && Q.session.config && Q.session.config.eloRules && Q.session.config.eloRules.start) || 3500);
    const values = history.slice().reverse().map(function (p) { return Number(p.elo) || startElo; });
    if (currentElo != null) values.push(Number(currentElo) || startElo);
    const pad = 26;
    const min = values.length ? Math.min.apply(null, values) - 40 : startElo - 40;
    const max = values.length ? Math.max.apply(null, values) + 40 : startElo + 40;
    // Grid
    c.strokeStyle = line; c.lineWidth = 1;
    for (let i = 0; i <= 3; i++) {
      const y = pad + (h - pad * 2) * i / 3;
      c.beginPath(); c.moveTo(pad, y); c.lineTo(w - 8, y); c.stroke();
    }
    c.fillStyle = muted; c.font = '11px ui-monospace, Consolas, monospace';
    c.fillText(String(Math.round(max)), 4, pad + 4);
    c.fillText(String(Math.round(min)), 4, h - pad + 4);
    if (values.length < 2) {
      c.fillStyle = muted; c.font = '13px system-ui, sans-serif';
      c.fillText('No ELO history', pad + 8, h / 2);
      return;
    }
    const x0 = pad, x1 = w - 10, y0 = pad, y1 = h - pad;
    function pt(i) {
      return [x0 + (x1 - x0) * i / (values.length - 1), y1 - (y1 - y0) * (values[i] - min) / (max - min || 1)];
    }
    // Area
    c.beginPath(); c.moveTo(pt(0)[0], y1);
    values.forEach(function (_, i) { const p = pt(i); c.lineTo(p[0], p[1]); });
    c.lineTo(pt(values.length - 1)[0], y1); c.closePath();
    const grad = c.createLinearGradient(0, y0, 0, y1);
    grad.addColorStop(0, 'rgba(108,180,255,.28)'); grad.addColorStop(1, 'rgba(108,180,255,0)');
    c.fillStyle = grad; c.fill();
    // Line
    c.beginPath();
    values.forEach(function (_, i) { const p = pt(i); if (i === 0) c.moveTo(p[0], p[1]); else c.lineTo(p[0], p[1]); });
    c.strokeStyle = accent; c.lineWidth = 2.5; c.stroke();
    const last = pt(values.length - 1);
    c.beginPath(); c.arc(last[0], last[1], 4, 0, Math.PI * 2);
    c.fillStyle = accent; c.fill();
  };

  Q.drawRadar = function (canvas, stats) {
    if (!canvas) return;
    const dpr = window.devicePixelRatio || 1;
    const w = canvas.clientWidth || 260, h = canvas.clientHeight || 170;
    canvas.width = w * dpr; canvas.height = h * dpr;
    const c = canvas.getContext('2d'); c.scale(dpr, dpr); c.clearRect(0, 0, w, h);
    const accent = css('--accent'), line = css('--line'), muted = css('--muted');
    const axes = [
      ['K/D', Math.min(Number(stats.kd || 0) / 2, 1)],
      ['ADR', Math.min(Number(stats.adr || 0) / 120, 1)],
      ['HS%', Math.min(Number(stats.hs_pct || 0) / 70, 1)],
    ];
    if (stats.kastKnown !== false) axes.push(['KAST', Math.min(Number(stats.kast || 0) / 100, 1)]);
    axes.push(['WIN%', Math.min(Number(stats.winrate || 0) / 100, 1)]);
    const cx = w / 2, cy = h / 2 + 4, r = Math.min(w, h) / 2 - 30;
    c.strokeStyle = line; c.lineWidth = 1;
    for (let ring = 1; ring <= 3; ring++) {
      c.beginPath();
      axes.forEach(function (_, i) {
        const a = -Math.PI / 2 + i * Math.PI * 2 / axes.length;
        const x = cx + Math.cos(a) * r * ring / 3, y = cy + Math.sin(a) * r * ring / 3;
        if (i === 0) c.moveTo(x, y); else c.lineTo(x, y);
      });
      c.closePath(); c.stroke();
    }
    c.fillStyle = muted; c.font = '10px system-ui, sans-serif'; c.textAlign = 'center';
    axes.forEach(function (ax, i) {
      const a = -Math.PI / 2 + i * Math.PI * 2 / axes.length;
      c.fillText(ax[0], cx + Math.cos(a) * (r + 17), cy + Math.sin(a) * (r + 14) + 3);
    });
    c.beginPath();
    axes.forEach(function (ax, i) {
      const a = -Math.PI / 2 + i * Math.PI * 2 / axes.length;
      const x = cx + Math.cos(a) * r * ax[1], y = cy + Math.sin(a) * r * ax[1];
      if (i === 0) c.moveTo(x, y); else c.lineTo(x, y);
    });
    c.closePath();
    c.fillStyle = 'rgba(108,180,255,.22)'; c.fill();
    c.strokeStyle = accent; c.lineWidth = 2; c.stroke();
    c.textAlign = 'left';
  };

  Q.drawCompareRadar = function (canvas, a, b) {
    if (!canvas) return;
    const dpr = window.devicePixelRatio || 1;
    const w = canvas.clientWidth || 420, h = canvas.clientHeight || 260;
    canvas.width = w * dpr; canvas.height = h * dpr;
    const c = canvas.getContext('2d'); c.scale(dpr, dpr); c.clearRect(0, 0, w, h);
    const line = css('--line'), muted = css('--muted');
    const colA = css('--accent'), colB = css('--cyan');
    const axes = [
      ['K/D', function (s) { return Math.min(Number(s.kd || 0) / 2, 1); }],
      ['ADR', function (s) { return Math.min(Number(s.adr || 0) / 120, 1); }],
      ['HS%', function (s) { return Math.min(Number(s.hs_pct || 0) / 70, 1); }],
    ];
    if (a && b && a.kastKnown !== false && b.kastKnown !== false) {
      axes.push(['KAST', function (s) { return Math.min(Number(s.kast || 0) / 100, 1); }]);
    }
    axes.push(['WIN%', function (s) { return Math.min(Number(s.winrate || 0) / 100, 1); }]);
    const cx = w / 2, cy = h / 2 + 4, r = Math.min(w, h) / 2 - 40;
    c.strokeStyle = line; c.lineWidth = 1;
    for (let ring = 1; ring <= 3; ring++) {
      c.beginPath();
      axes.forEach(function (_, i) {
        const ang = -Math.PI / 2 + i * Math.PI * 2 / axes.length;
        const x = cx + Math.cos(ang) * r * ring / 3, y = cy + Math.sin(ang) * r * ring / 3;
        if (i === 0) c.moveTo(x, y); else c.lineTo(x, y);
      });
      c.closePath(); c.stroke();
    }
    c.fillStyle = muted; c.font = '11px system-ui, sans-serif'; c.textAlign = 'center';
    axes.forEach(function (ax, i) {
      const ang = -Math.PI / 2 + i * Math.PI * 2 / axes.length;
      c.fillText(ax[0], cx + Math.cos(ang) * (r + 20), cy + Math.sin(ang) * (r + 16) + 3);
    });
    function poly(stats, col, fill) {
      c.beginPath();
      axes.forEach(function (ax, i) {
        const ang = -Math.PI / 2 + i * Math.PI * 2 / axes.length;
        const v = ax[1](stats || {});
        const x = cx + Math.cos(ang) * r * v, y = cy + Math.sin(ang) * r * v;
        if (i === 0) c.moveTo(x, y); else c.lineTo(x, y);
      });
      c.closePath(); c.fillStyle = fill; c.fill(); c.strokeStyle = col; c.lineWidth = 2; c.stroke();
    }
    poly(b, colB, 'rgba(79,214,255,.16)');
    poly(a, colA, 'rgba(108,180,255,.20)');
    c.textAlign = 'left';
  };
})();
