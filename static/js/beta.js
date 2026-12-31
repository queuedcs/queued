/* Founders' Beta page: access status, beta-code unlock, and queue-night RSVP. */
(function () {
  'use strict';
  const Q = window.Q;
  const WINDOW_LABELS = {
    'jan16-eu': 'Sat Jan 16 - EU (19:00 UTC)',
    'jan16-na': 'Sat Jan 16 - NA (8:00 PM ET)',
    'jan17-asia': 'Sun Jan 17 - Asia (13:00 UTC)',
    'jan23-next': 'Next queue night - Sat Jan 23',
  };
  const VALID_REGIONS = ['NA', 'EU', 'ASIA'];
  const VALID_WINDOWS = Object.keys(WINDOW_LABELS);

  function $(id) { return document.getElementById(id); }
  function oneLine(value, limit) {
    return String(value || '').replace(/[\u0000-\u001f\u007f]+/g, ' ').replace(/\s+/g, ' ').trim().slice(0, limit);
  }

  function setMsg(el, text, isError) {
    if (!el) return;
    el.textContent = text || '';
    el.classList.toggle('is-error', !!isError);
  }

  function signInHtml(copy) {
    return '<div class="beta-access-copy">' +
      '<div class="eyebrow">Beta access</div>' +
      '<h2>Sign in with Steam to unlock queueing</h2>' +
      '<p class="tiny muted">' + Q.esc(copy || 'Sign in with Steam, then enter your beta code on this page or in the Play page access gate. Sign-in only shares your public SteamID64, name and avatar - never your Steam password.') + '</p>' +
      '<div class="beta-cta-row">' + Q.steamButton('Sign in with Steam', '/beta') + '<a class="btn btn-ghost" href="/how-it-works">How Queued works</a></div>' +
      '</div>';
  }

  function renderAccess() {
    const box = $('beta-access-panel');
    if (!box) return;
    const user = Q.session && Q.session.user;
    if (!user) {
      box.innerHTML = signInHtml();
      return;
    }
    const name = Q.esc(Q.nameOf(user) || 'Player');
    if (user.canMatchmake) {
      box.innerHTML = '<div class="beta-access-active">' +
        '<div class="eyebrow">Queue access active</div>' +
        '<h2>You&rsquo;re cleared to queue, ' + name + '.</h2>' +
        '<p class="tiny muted">Before your window: open Play, finish the Before Play microphone + headset check, confirm your region, then hit Queue up at the event time. If you already have Steam + CS2 ready, you&rsquo;re set.</p>' +
        '<div class="beta-cta-row"><a class="btn btn-primary" href="/lobby">Open Play</a><a class="btn btn-ghost" href="/leaderboard">View leaderboard</a></div>' +
        '</div>';
      return;
    }
    box.innerHTML = '<div class="beta-access-copy">' +
      '<div class="eyebrow">Unlock queue access</div>' +
      '<h2>Enter your beta code, ' + name + '.</h2>' +
      '<p class="tiny muted">Your Steam account is signed in. Paste the limited-use beta code you received from the Queued Discord or the founder to unlock queueing on this account.</p>' +
      '<div class="beta-code-row">' +
        '<input id="beta-code-input" type="text" maxlength="40" placeholder="BETA-XXXXXX" aria-label="Beta access code" autocomplete="off" autocapitalize="characters" spellcheck="false">' +
        '<button class="btn btn-primary" id="beta-code-submit" type="button">Unlock queueing</button>' +
      '</div>' +
      '<div class="tiny beta-code-msg" id="beta-code-msg" role="status" aria-live="polite"></div>' +
      '</div>';
    bindAccess();
  }

  function bindAccess() {
    const input = $('beta-code-input');
    const btn = $('beta-code-submit');
    const msg = $('beta-code-msg');
    if (!input || !btn) return;
    async function submit() {
      if (btn.disabled) return;
      const code = input.value.trim();
      if (!code) { setMsg(msg, 'Enter your beta access code first.', true); input.focus(); return; }
      const label = btn.textContent;
      btn.disabled = true;
      btn.textContent = 'Checking...';
      setMsg(msg, '', false);
      try {
        const d = await Q.post('/api/referral', { code: code });
        Q.session.user = d.user;
        Q.toast('Queue access unlocked - queue up once to activate your own access code');
        renderAccess();
      } catch (e) {
        setMsg(msg, e.message || 'Could not unlock queue access.', true);
        Q.toast(e.message || 'Could not unlock queue access.', true);
        btn.disabled = false;
        btn.textContent = label;
      }
    }
    btn.addEventListener('click', submit);
    input.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { e.preventDefault(); submit(); }
    });
    try { input.focus(); } catch (_) {}
  }

  function initRsvpForm() {
    const form = $('beta-rsvp-form');
    if (!form) return;
    const msg = $('beta-rsvp-msg');
    const submit = $('beta-rsvp-submit');
    const success = $('beta-rsvp-success');
    const successText = $('beta-rsvp-success-text');
    const again = $('beta-rsvp-again');
    const user = Q.session && Q.session.user;
    const nameEl = $('beta-name');

    const params = new URLSearchParams(location.search);
    const qRegion = String(params.get('region') || '').trim().toUpperCase();
    const qWindow = String(params.get('window') || '').trim().toLowerCase();
    if (VALID_REGIONS.indexOf(qRegion) >= 0) $('beta-region').value = qRegion;
    if (VALID_WINDOWS.indexOf(qWindow) >= 0) $('beta-window').value = qWindow;
    if (user && nameEl && !nameEl.value) nameEl.value = Q.nameOf(user) || '';
    if (user) {
      const contact = $('beta-contact');
      if (contact && !contact.placeholder) contact.placeholder = 'Discord name (optional if signed in)';
    }

    form.addEventListener('submit', async function (e) {
      e.preventDefault();
      if (submit.disabled) return;
      if (!form.reportValidity()) return;
      const gear = $('beta-gear');
      const payload = {
        steam_name: oneLine($('beta-name').value, 64),
        contact: oneLine($('beta-contact').value, 160),
        region: $('beta-region').value,
        window: $('beta-window').value,
        timezone: oneLine($('beta-timezone').value, 60),
        source: oneLine($('beta-source').value, 80),
        note: oneLine($('beta-note').value, 500),
        has_gear: !!(gear && gear.checked),
        website: $('beta-website') ? $('beta-website').value : '',
      };
      if (!payload.steam_name) { setMsg(msg, 'Enter your Steam display name.', true); return; }
      if (!payload.contact && !(Q.session && Q.session.user)) {
        setMsg(msg, 'Add a Discord username or Steam profile link so we can send your beta code.', true);
        return;
      }
      if (VALID_REGIONS.indexOf(payload.region) < 0) { setMsg(msg, 'Choose your region.', true); return; }
      if (VALID_WINDOWS.indexOf(payload.window) < 0) { setMsg(msg, 'Choose which queue night you can attend.', true); return; }
      if (!payload.has_gear) { setMsg(msg, 'Confirm you have CS2 and a working mic + headset.', true); return; }
      const label = submit.textContent;
      submit.disabled = true;
      submit.textContent = 'Saving your spot...';
      setMsg(msg, '', false);
      try {
        await Q.post('/api/beta/rsvp', payload);
        const winLabel = WINDOW_LABELS[payload.window] || 'your queue night';
        if (successText) {
          successText.textContent = 'Saved for ' + winLabel + '. We will confirm your window and send your limited-use beta code before the queue night. Join the Queued Discord so you do not miss it.';
        }
        form.hidden = true;
        if (success) success.hidden = false;
        try { success.scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch (_) {}
      } catch (err) {
        setMsg(msg, err.message || 'Could not save your RSVP. Try again in a moment.', true);
      } finally {
        submit.disabled = false;
        submit.textContent = label;
      }
    });

    if (again) {
      again.addEventListener('click', function () {
        form.reset();
        if (Q.session && Q.session.user && nameEl) nameEl.value = Q.nameOf(Q.session.user) || '';
        if (success) success.hidden = true;
        form.hidden = false;
        setMsg(msg, '', false);
        const first = $('beta-name');
        if (first) first.focus();
      });
    }
  }

  function renderMatchCount() {
    const el = $('beta-hero-status');
    if (!el) return;
    const counts = Q.session && Q.session.config && Q.session.config.counts;
    const matches = counts ? Number(counts.matches) : NaN;
    if (!Number.isFinite(matches)) return;
    el.textContent = matches === 0
      ? '0 matches played so far - help us start the ladder for real.'
      : matches + ' real match' + (matches === 1 ? '' : 'es') + ' played so far - help us fill the next queue night.';
  }

  Q.ready.then(function () {
    renderMatchCount();
    renderAccess();
    initRsvpForm();
  });
})();
