/* Players page: player database directory + two-slot autofill comparison. */
(function () {
  'use strict';
  const Q = window.Q;
  const SLOTS = ['a', 'b'];
  const state = {
    players: [],
    slots: { a: null, b: null },
    suggestIndex: { a: 0, b: 0 },
    runSeq: 0,
    profileCache: {},
    bound: false,
  };

  function $(id) { return document.getElementById(id); }

  function playerMeta(p) {
    const bits = [];
    if (p.qidLabel) bits.push('<span class="player-meta-qid">' + Q.esc(p.qidLabel) + '</span>');
    if (p.vanity) bits.push('<span class="player-meta-vanity">@' + Q.esc(p.vanity) + '</span>');
    if (p.elo != null) bits.push('<span class="player-meta-elo">' + Q.fmt(p.elo) + ' <b>ELO</b></span>');
    return bits.join('<span class="player-meta-dot" aria-hidden="true">·</span>');
  }

  function avatar(p, size) {
    const s = size || 30;
    const initial = Q.esc((Q.nameOf(p) || '?').slice(0, 1).toUpperCase());
    return '<span class="ps-avatar" style="width:' + s + 'px;height:' + s + 'px">' +
      (p && p.avatar ? '<img src="' + Q.esc(p.avatar) + '" alt="">' : initial) + '</span>';
  }

  function profileUrl(p) {
    return '/u/' + encodeURIComponent(p.vanity || p.steamid64);
  }

  function card(p) {
    if (!p) return '<div class="empty"><strong>Profile not found</strong></div>';
    const s = p.stats || {};
    return '<div class="panel" data-player-id="' + Q.esc(p.steamid64 || '') + '" data-player-name="' + Q.esc(Q.nameOf(p)) + '">' +
      '<div class="panel-head"><h3 class="compare-card-name">' + Q.avatarOf(p, 28) + ' ' + Q.esc(Q.nameOf(p)) +
      Q.rankLevel(p, 'rank-level-sm') +
      (p.isCreator ? ' <span class="pill creator-chip">Creator</span>' : '') +
      '</h3>' + Q.rankBadge(p) + '</div>' +
      '<div class="stat-grid">' +
      '<div class="stat"><div class="k">ELO</div><div class="v">' + Q.fmt(p.elo) + '</div></div>' +
      '<div class="stat"><div class="k">Matches</div><div class="v">' + Q.fmt(s.matches) + '</div></div>' +
      '<div class="stat"><div class="k">Win rate</div><div class="v">' + (s.matches ? s.winrate + '%' : 'n/a') + '</div></div>' +
      '<div class="stat"><div class="k">K/D</div><div class="v">' + (s.matches ? s.kd : 'n/a') + '</div></div>' +
      '<div class="stat"><div class="k">ADR</div><div class="v">' + (s.matches ? s.adr : 'n/a') + '</div></div>' +
      '<div class="stat"><div class="k">HS %</div><div class="v">' + (s.matches ? s.hs_pct + '%' : 'n/a') + '</div></div>' +
      '<div class="stat"><div class="k">KAST</div><div class="v">' + (s.matches ? (s.kastKnown ? s.kast + '%' : '—') : 'n/a') + '</div></div>' +
      '<div class="stat"><div class="k">Rating</div><div class="v">' + (s.matches ? (s.ratingKnown ? s.rating : '—') : 'n/a') + '</div></div>' +
      '</div><div style="margin-top:14px"><a class="btn btn-sm btn-ghost" href="' + profileUrl(p) + '">Open full profile →</a></div></div>';
  }

  function matchesQuery(p, raw) {
    const q = String(raw || '').trim().toLowerCase();
    if (!q) return true;
    const hay = [
      p.display_name, p.vanity, p.vanity ? '@' + p.vanity : '', p.qidLabel, p.steamid64,
    ].filter(Boolean).join(' ').toLowerCase();
    return hay.indexOf(q) >= 0;
  }

  function slotLabel(slot) {
    return slot === 'a' ? 'Player 1' : 'Player 2';
  }

  function slotIdent(p) {
    return p ? (p.vanity || p.steamid64) : '';
  }

  function syncUrl() {
    const qs = [];
    if (state.slots.a) qs.push('a=' + encodeURIComponent(slotIdent(state.slots.a)));
    if (state.slots.b) qs.push('b=' + encodeURIComponent(slotIdent(state.slots.b)));
    history.replaceState(null, '', '/compare' + (qs.length ? '?' + qs.join('&') : ''));
  }

  function hideSuggest(slot) {
    const box = $('suggest-' + slot);
    const input = $(slot);
    if (box) { box.hidden = true; box.innerHTML = ''; }
    if (input) input.setAttribute('aria-expanded', 'false');
    state.suggestIndex[slot] = 0;
  }

  function hideAllSuggests() {
    SLOTS.forEach(hideSuggest);
  }

  function paintSuggestActive(slot) {
    const box = $('suggest-' + slot);
    if (!box) return;
    const items = Array.prototype.slice.call(box.querySelectorAll('.player-suggest-item'));
    const idx = Math.max(0, Math.min(items.length - 1, state.suggestIndex[slot] || 0));
    items.forEach(function (el, i) { el.classList.toggle('active', i === idx); });
  }

  function renderSuggest(slot) {
    const input = $(slot);
    const box = $('suggest-' + slot);
    if (!input || !box) return;
    const other = slot === 'a' ? 'b' : 'a';
    const otherSid = state.slots[other] ? state.slots[other].steamid64 : '';
    const q = input.value;
    const list = state.players.filter(function (p) {
      if (otherSid && p.steamid64 === otherSid) return false;
      return matchesQuery(p, q);
    });
    if (!list.length) {
      hideSuggest(slot);
      return;
    }
    state.suggestIndex[slot] = 0;
    box.innerHTML = list.map(function (p, i) {
      return '<button type="button" class="player-suggest-item' + (i === 0 ? ' active' : '') + '" role="option" data-pick-sid="' + Q.esc(p.steamid64) + '">' +
        avatar(p, 28) +
        '<span class="ps-main"><strong class="name-with-level">' + Q.esc(Q.nameOf(p)) + Q.rankLevel(p, 'rank-level-xs') + '</strong>' +
        '<span class="player-meta">' + playerMeta(p) + '</span></span></button>';
    }).join('');
    box.hidden = false;
    input.setAttribute('aria-expanded', 'true');
  }

  function renderSlots() {
    let count = 0;
    SLOTS.forEach(function (slot) {
      const slotEl = document.querySelector('.compare-slot[data-slot="' + slot + '"]');
      if (!slotEl) return;
      const pickedEl = slotEl.querySelector('[data-picked="' + slot + '"]');
      const pickerEl = slotEl.querySelector('[data-picker="' + slot + '"]');
      const removeBtn = slotEl.querySelector('[data-remove="' + slot + '"]');
      const input = $(slot);
      const p = state.slots[slot];
      slotEl.classList.toggle('filled', !!p);
      if (p) {
        slotEl.setAttribute('data-player-id', p.steamid64 || '');
        slotEl.setAttribute('data-player-name', Q.nameOf(p));
        count += 1;
        if (pickedEl) {
          pickedEl.innerHTML = avatar(p, 42) +
            '<div class="compare-picked-main"><strong class="name-with-level">' + Q.esc(Q.nameOf(p)) + Q.rankLevel(p, 'rank-level-xs') + '</strong>' +
            '<span class="player-meta">' + playerMeta(p) + '</span></div>' +
            '<button type="button" class="btn btn-sm btn-ghost compare-swap-btn" data-swap-slot="' + (slot === 'a' ? 'b' : 'a') + '" title="Move to ' + slotLabel(slot === 'a' ? 'b' : 'a') + '" aria-label="Move ' + Q.esc(Q.nameOf(p)) + ' to ' + slotLabel(slot === 'a' ? 'b' : 'a') + '">' +
            (slot === 'a' ? '→ 2' : '← 1') + '</button>';
          pickedEl.hidden = false;
        }
        if (pickerEl) pickerEl.hidden = true;
        if (removeBtn) removeBtn.hidden = false;
        hideSuggest(slot);
        if (input) input.value = '';
      } else {
        slotEl.removeAttribute('data-player-id');
        slotEl.removeAttribute('data-player-name');
        if (pickedEl) { pickedEl.hidden = true; pickedEl.innerHTML = ''; }
        if (pickerEl) pickerEl.hidden = false;
        if (removeBtn) removeBtn.hidden = true;
      }
    });
    const status = $('compare-slot-status');
    if (status) status.textContent = count + ' / 2 selected';
    const clear = $('clear-compare');
    if (clear) clear.hidden = count === 0;
  }

  function renderDirectory() {
    const box = $('player-directory');
    if (!box) return;
    const search = ($('player-search') || {}).value || '';
    const list = state.players.filter(function (p) { return matchesQuery(p, search); });
    const total = state.players.length;
    const empty = $('player-directory-empty');
    if (!list.length) {
      box.innerHTML = '';
      if (empty) {
        if (!total) {
          empty.innerHTML = '<strong>No accounts yet</strong>No real Queued accounts have signed in yet.';
        } else {
          empty.innerHTML = '<strong>No players match</strong>Try a different name, vanity, QID or SteamID64.';
        }
        empty.hidden = false;
      }
      return;
    }
    if (empty) empty.hidden = true;
    const aSid = state.slots.a ? state.slots.a.steamid64 : '';
    const bSid = state.slots.b ? state.slots.b.steamid64 : '';
    box.innerHTML = list.map(function (p) {
      const inA = p.steamid64 === aSid;
      const inB = p.steamid64 === bSid;
      return '<div class="player-row' + (inA || inB ? ' in-slot' : '') + '" data-player-id="' + Q.esc(p.steamid64) + '" data-player-name="' + Q.esc(Q.nameOf(p)) + '">' +
        avatar(p, 38) +
        '<div class="player-row-main"><strong class="name-with-level"><a href="' + profileUrl(p) + '">' + Q.esc(Q.nameOf(p)) + '</a>' + Q.rankLevel(p, 'rank-level-xs') + '</strong>' +
        '<span class="player-meta">' + playerMeta(p) + '</span></div>' +
        '<div class="player-row-actions">' +
          '<button type="button" class="btn btn-sm btn-ghost slot-pick' + (inA ? ' active' : '') + '" data-slot-pick="a" aria-pressed="' + (inA ? 'true' : 'false') + '" title="' + (inA ? 'Remove from Player 1 slot' : 'Add to Player 1 slot') + '" aria-label="Player 1 slot: ' + Q.esc(Q.nameOf(p)) + '">1</button>' +
          '<button type="button" class="btn btn-sm btn-ghost slot-pick' + (inB ? ' active' : '') + '" data-slot-pick="b" aria-pressed="' + (inB ? 'true' : 'false') + '" title="' + (inB ? 'Remove from Player 2 slot' : 'Add to Player 2 slot') + '" aria-label="Player 2 slot: ' + Q.esc(Q.nameOf(p)) + '">2</button>' +
        '</div></div>';
    }).join('');
  }

  async function loadProfile(p) {
    if (!p) return null;
    if (state.profileCache[p.steamid64]) return state.profileCache[p.steamid64];
    try {
      const d = await Q.get('/api/profile/' + encodeURIComponent(p.steamid64));
      state.profileCache[p.steamid64] = d.profile;
      return d.profile;
    } catch (_) {
      return null;
    }
  }

  function renderEmptyResult() {
    const box = $('result');
    if (!box) return;
    const n = (state.slots.a ? 1 : 0) + (state.slots.b ? 1 : 0);
    if (n === 1) {
      box.innerHTML = '<div class="empty"><strong>Add one more player to compare</strong>Pick another account for the empty slot to compare stats side by side.</div>';
    } else {
      box.innerHTML = '<div class="empty"><strong>Pick two players to compare</strong>Search a slot above or add players from the database list.</div>';
    }
  }

  function updateCompare() {
    const a = state.slots.a, b = state.slots.b;
    const box = $('result');
    if (!box) return;
    if (!a || !b) {
      state.runSeq += 1;
      renderEmptyResult();
      return;
    }
    const seq = ++state.runSeq;
    box.innerHTML = '<div class="panel"><div class="tiny muted">Loading comparison…</div></div>';
    Promise.all([loadProfile(a), loadProfile(b)]).then(function (out) {
      if (seq !== state.runSeq) return;
      if (!out[0] || !out[1]) {
        box.innerHTML = '<div class="empty"><strong>Could not load one of these profiles</strong>Pick another player from the list.</div>';
        return;
      }
      box.innerHTML = '<div class="compare-grid">' + card(out[0]) + card(out[1]) + '</div>' +
        '<div class="panel" style="margin-top:18px"><div class="panel-head"><h3>Stat overlay</h3>' +
        '<span class="tiny muted"><span style="color:var(--accent)">■ Player 1</span> &nbsp; <span style="color:var(--gold)">■ Player 2</span></span></div>' +
        '<div class="chart-box"><canvas id="compare-canvas" style="height:260px"></canvas></div></div>';
      Q.drawCompareRadar($('compare-canvas'), out[0].stats, out[1].stats);
    }).catch(function () {
      if (seq !== state.runSeq) return;
      box.innerHTML = '<div class="empty"><strong>Could not load comparison</strong>Try again in a moment.</div>';
    });
  }

  function refresh() {
    renderSlots();
    renderDirectory();
    syncUrl();
    updateCompare();
  }

  function pickPlayer(slot, p) {
    if (!p) return;
    const other = slot === 'a' ? 'b' : 'a';
    if (state.slots[other] && state.slots[other].steamid64 === p.steamid64) {
      state.slots[other] = null;
    }
    state.slots[slot] = p;
    hideAllSuggests();
    refresh();
    const nextInput = $(other);
    if (!state.slots[other] && nextInput) {
      try { nextInput.focus(); } catch (_) {}
    }
  }

  function removeSlot(slot) {
    state.slots[slot] = null;
    hideSuggest(slot);
    refresh();
    const input = $(slot);
    if (input) { try { input.focus(); } catch (_) {} }
  }

  function clearSlots() {
    state.slots.a = null;
    state.slots.b = null;
    hideAllSuggests();
    refresh();
  }

  function findPlayerById(sid) {
    return state.players.find(function (p) { return p.steamid64 === sid; }) || null;
  }

  function bindEvents() {
    if (state.bound) return;
    state.bound = true;

    const search = $('player-search');
    if (search) search.addEventListener('input', renderDirectory);

    const dir = $('player-directory');
    if (dir) dir.addEventListener('click', function (e) {
      const btn = e.target.closest && e.target.closest('[data-slot-pick]');
      if (!btn) return;
      const row = btn.closest('.player-row');
      const p = row ? findPlayerById(row.getAttribute('data-player-id')) : null;
      if (!p) return;
      const slot = btn.getAttribute('data-slot-pick');
      if (state.slots[slot] && state.slots[slot].steamid64 === p.steamid64) {
        removeSlot(slot);
      } else {
        pickPlayer(slot, p);
      }
    });

    SLOTS.forEach(function (slot) {
      const input = $(slot);
      const box = $('suggest-' + slot);
      if (input) {
        input.addEventListener('focus', function () { renderSuggest(slot); });
        input.addEventListener('input', function () { renderSuggest(slot); });
        input.addEventListener('keydown', function (e) {
          const items = box && !box.hidden ? Array.prototype.slice.call(box.querySelectorAll('.player-suggest-item')) : [];
          if (e.key === 'ArrowDown') {
            if (!items.length) { renderSuggest(slot); return; }
            e.preventDefault();
            state.suggestIndex[slot] = Math.min(items.length - 1, (state.suggestIndex[slot] || 0) + 1);
            paintSuggestActive(slot);
          } else if (e.key === 'ArrowUp') {
            if (!items.length) return;
            e.preventDefault();
            state.suggestIndex[slot] = Math.max(0, (state.suggestIndex[slot] || 0) - 1);
            paintSuggestActive(slot);
          } else if (e.key === 'Enter') {
            if (items.length) {
              e.preventDefault();
              const active = items[Math.max(0, state.suggestIndex[slot] || 0)] || items[0];
              pickPlayer(slot, findPlayerById(active.getAttribute('data-pick-sid')));
            }
          } else if (e.key === 'Escape') {
            hideSuggest(slot);
          }
        });
      }
      if (box) {
        box.addEventListener('mousedown', function (e) { e.preventDefault(); });
        box.addEventListener('click', function (e) {
          const item = e.target.closest && e.target.closest('[data-pick-sid]');
          if (!item) return;
          pickPlayer(slot, findPlayerById(item.getAttribute('data-pick-sid')));
        });
      }
    });

    document.querySelectorAll('.compare-remove').forEach(function (btn) {
      btn.addEventListener('click', function () { removeSlot(btn.getAttribute('data-remove')); });
    });
    const clear = $('clear-compare');
    if (clear) clear.addEventListener('click', clearSlots);

    // Picked-card swap / remove controls are re-rendered; delegate on slots wrapper.
    const slotsWrap = $('compare-slots');
    if (slotsWrap) slotsWrap.addEventListener('click', function (e) {
      const swap = e.target.closest && e.target.closest('[data-swap-slot]');
      if (!swap) return;
      const picked = swap.closest('.compare-slot-picked');
      const slotEl = swap.closest('.compare-slot');
      if (!slotEl) return;
      const from = slotEl.getAttribute('data-slot');
      const to = swap.getAttribute('data-swap-slot');
      const p = state.slots[from];
      if (!p) return;
      const otherP = state.slots[to];
      state.slots[from] = otherP || null;
      state.slots[to] = p;
      hideAllSuggests();
      refresh();
    });

    document.addEventListener('click', function (e) {
      if (!e.target.closest || (!e.target.closest('.compare-slot') && !e.target.closest('#player-directory'))) {
        hideAllSuggests();
      } else if (!e.target.closest('.compare-slot-picker') && !e.target.closest('.player-suggest')) {
        hideAllSuggests();
      }
    });
  }

  async function init() {
    await Q.ready;
    if (!Q.requireSignIn('/compare')) return;
    bindEvents();
    try {
      const d = await Q.get('/api/players');
      state.players = d.players || [];
    } catch (e) {
      state.players = [];
      Q.toast(e.message || 'Could not load the player database', true);
    }
    const params = new URLSearchParams(location.search);
    const findPlayer = function (ident) {
      const q = String(ident || '').trim().toLowerCase();
      if (!q) return null;
      return state.players.find(function (p) {
        return String(p.steamid64).toLowerCase() === q ||
          String(p.vanity || '').toLowerCase() === q ||
          String(p.qidLabel || '').toLowerCase() === q ||
          String(p.display_name || '').toLowerCase() === q;
      }) || null;
    };
    const qa = params.get('a') || '';
    const qb = params.get('b') || '';
    if (qa) state.slots.a = findPlayer(qa);
    if (qb) state.slots.b = findPlayer(qb);
    if (!qa && !qb) {
      state.slots.a = state.players.find(function (p) {
        return p.steamid64 === (Q.session.user && Q.session.user.steamid64);
      }) || null;
    }
    if (qa && !state.slots.a) { const ia = $('a'); if (ia) ia.value = qa; }
    if (qb && !state.slots.b) { const ib = $('b'); if (ib) ib.value = qb; }
    refresh();
  }

  init();
})();
