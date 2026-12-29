/* Queued shared shell: navigation, persistent Steam identity, theme toggle, modal. */
(function () {
  'use strict';
  const Q = window.Q;

  function applyTheme(t, persist) {
    const v = t === 'light' ? 'light' : t === 'black' ? 'black' : 'dark';
    document.documentElement.setAttribute('data-theme', v);
    try { localStorage.setItem('q-theme', v); } catch (_) {}
    if (persist && Q.session && Q.session.user) {
      Q.post('/api/profile', { theme: v }).then(function (d) {
        if (d && d.user) Q.session.user = d.user;
      }).catch(function () {});
    }
  }
  Q.applyTheme = applyTheme;

  Q.steamButton = function (label, next, large, direct) {
    const target = next || '/lobby';
    // Sign in through Steam; queue access is unlocked separately with an access code.
    const href = direct
      ? '/api/auth/steam/login?next=' + encodeURIComponent(target)
      : '/signin?next=' + encodeURIComponent(target);
    return '<a class="btn btn-steam' + (large ? ' btn-lg' : '') + '" href="' + href + '">' +
      '<img src="/assets/steam.svg" alt="" width="22" height="22">' +
      '<span>' + Q.esc(label || 'Sign in through Steam') + '</span></a>';
  };

  Q.isWebAppWindow = function () {
    try { return new URLSearchParams(location.search).get('webapp') === '1'; } catch (_) { return false; }
  };

  // Same-origin popup window: identical session, cookies, sign-in and access-code gate.
  Q.openWebApp = function () {
    if (Q.isWebAppWindow()) {
      try { window.focus(); } catch (_) {}
      return null;
    }
    const w = 1280;
    const h = 860;
    const left = Math.max(0, Math.round(((window.screen && screen.availWidth) || w) / 2 - w / 2));
    const top = Math.max(0, Math.round(((window.screen && screen.availHeight) || h) / 2 - h / 2));
    const features = 'popup=yes,width=' + w + ',height=' + h + ',left=' + left + ',top=' + top + ',resizable=yes,scrollbars=yes';
    let win = null;
    try { win = window.open('/lobby?webapp=1', 'queued-webapp', features); } catch (_) {}
    if (win) {
      try { win.focus(); } catch (_) {}
      return win;
    }
    Q.toast('Pop-up blocked — allow pop-ups for Queued, then try Open web app again.', true);
    return null;
  };

  Q.nameOf = function (u) {
    if (!u) return 'Player';
    return u.display_name || 'Player';
  };

  Q.accessBox = function (u) {
    u = u || {};
    if (u.canVouch && u.accessCode) {
      return '<div class="invite-box access-box">' +
        '<span class="tiny muted">YOUR ACCESS CODE</span>' +
        '<span class="code-box">' + Q.esc(u.accessCode) + '</span>' +
        '<button class="btn btn-sm" type="button" data-copy-code="' + Q.esc(u.accessCode) + '">Copy code</button>' +
        '<span class="tiny muted">Share this with people you trust. They enter it on Play to unlock queueing, and you are recorded as their voucher.</span></div>';
    }
    if (u.canMatchmake) {
      return '<div class="invite-box access-box">' +
        '<span class="tiny muted">ACCESS CODE LOCKED</span>' +
        '<span class="pill pill-muted">Queue up once</span>' +
        '<span class="tiny muted">Your queue access is active. Queue up once on the Play page to activate your own access code.</span></div>';
    }
    return '<div class="invite-box access-box">' +
      '<span class="tiny muted">QUEUE ACCESS LOCKED</span>' +
      '<span class="pill pill-muted">Access code needed</span>' +
      '<span class="tiny muted">Enter an access code from a verified player\'s profile on the Play page to unlock queueing.</span></div>';
  };

  Q.avatarOf = function (u, size) {
    const s = size || 22;
    return u && u.avatar
      ? '<img src="' + Q.esc(u.avatar) + '" alt="" style="width:' + s + 'px;height:' + s + 'px;border-radius:4px;object-fit:cover">'
      : '';
  };

  Q.voiceMicIcon = function () {
    return '<span class="voice-mic" aria-hidden="true"><svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor"><rect x="8.5" y="2" width="7" height="12" rx="3.5"/><path d="M5.5 11.5a1 1 0 0 1 2 0 4.5 4.5 0 0 0 9 0 1 1 0 0 1 2 0 6.5 6.5 0 0 1-5.5 6.4V20h2.8a1 1 0 1 1 0 2H8.2a1 1 0 1 1 0-2H11v-2.1a6.5 6.5 0 0 1-5.5-6.4Z"/></svg></span>';
  };

  Q.voiceAvatar = function (innerHtml, sid, extraClass) {
    return '<span class="voice-avatar' + (extraClass ? ' ' + extraClass : '') + '" data-voice-sid="' + Q.esc(sid || '') + '">' +
      innerHtml + Q.voiceMicIcon() + '</span>';
  };

  Q.creatorBadge = function () {
    return '<span class="pill creator-chip" title="Queued creator">Creator</span>';
  };

  Q.staffBadge = function (title) {
    const full = title || 'Staff';
    const short = full.split(/\s+/).map(function (w) { return w[0] || ''; }).join('').toUpperCase().slice(0, 4) || 'Staff';
    return '<span class="pill staff-chip" title="' + Q.esc(full) + '" aria-label="' + Q.esc(full) + '">' +
      Q.esc(short) + '</span>';
  };

  Q.founderFriendBadge = function () {
    return '<span class="pill ff-chip" title="Friend of the founder">Founder\'s Friend</span>';
  };

  Q.tierChip = function (u) {
    if (!u || !u.tier) return '';
    const t = u.tier;
    const label = t.creator ? 'Creator Plus' : (t.name + ' Plus');
    return '<span class="tier-chip tier-' + Q.esc(t.tone || 'silver') + '" title="Queued Plus ' + Q.esc(t.name || '') + ' · ' + Q.esc(t.months || 0) + ' cumulative paid month(s)">◆ ' + Q.esc(label) + '</span>';
  };

  Q.seasonBanner = function (el, opts) {
    if (!el) return;
    const s = ((Q.session && Q.session.config) || {}).season || {};
    if (!s.startsLabel && !s.startsAt) { el.innerHTML = ''; return; }
    // Month-level season labels ("January 2027") — queueing is controlled only by the owner trigger.
    const startLabel = s.startsLabel || 'January 2027';
    const endLabel = s.endsLabel || 'March 2027';
    const label = s.state === 'upcoming' ? 'Starts' : s.state === 'active' ? 'Ends' : 'Status';
    const value = s.state === 'upcoming' ? startLabel : s.state === 'active' ? endLabel : 'Season ended';
    const dates = s.state === 'upcoming' ? ('Season starts ' + startLabel) : (startLabel + ' – ' + endLabel);
    const hype = (opts && opts.hype) || (s.state === 'upcoming' ? 'Get ready to play'
      : s.state === 'active' ? 'The climb is live' : 'Season complete');
    el.innerHTML = '<div class="season-banner ' + Q.esc(s.state || '') + '">' +
      '<div class="season-copy"><div class="season-kicker">' + Q.esc(s.name || 'Season One') + '</div>' +
      '<div class="season-hype">' + Q.esc(hype) + '</div>' +
      '<div class="season-dates">' + Q.esc(dates) + '</div></div>' +
      '<div class="season-clock"><div class="season-clock-label">' + label + '</div>' +
      '<div class="season-count">' + Q.esc(value) + '</div></div></div>';
  };

  Q.badgeIcon = function (shape) {
    return ({ diamond: '◆', circle: '●', hex: '⬢', shield: '🛡' })[shape] || '◆';
  };

  Q.badgesHtml = function (badges) {
    if (!badges || !badges.length) return '<span class="tiny muted">No badges earned yet. Badges unlock from real matches, ELO, invites and paid tenure.</span>';
    return badges.map(function (b) {
      return '<span class="ach-badge tone-' + Q.esc(b.tier || 'silver') + '" title="' + Q.esc(b.desc || '') + '"><span class="bicon">' + Q.badgeIcon(b.shape) + '</span>' + Q.esc(b.name) + '</span>';
    }).join('');
  };

  Q.copy = function (text, okMsg) {
    if (navigator.clipboard) {
      navigator.clipboard.writeText(text).then(function () { Q.toast(okMsg || 'Copied'); },
        function () { Q.toast(text); });
    } else {
      Q.toast(text);
    }
  };

  Q.refreshSession = async function () {
    try { Q.session = await Q.get('/api/me'); } catch (_) {}
    return Q.session;
  };

  // Custom scrollbars stay hidden and only appear while the page or a panel is
  // being scrolled (plus a gentle wake-up when the pointer reaches the right edge).
  function initScrollFeel() {
    const HIDE_MS = 900;
    const root = document.documentElement;
    const timers = new WeakMap();
    function reveal(el) {
      if (!el || el.nodeType !== 1 || !el.classList) return;
      if (!el.classList.contains('q-scrolling')) el.classList.add('q-scrolling');
      const prev = timers.get(el);
      if (prev) clearTimeout(prev);
      timers.set(el, setTimeout(function () {
        timers.delete(el);
        el.classList.remove('q-scrolling');
      }, HIDE_MS));
    }
    window.addEventListener('scroll', function () { reveal(root); }, { passive: true });
    document.addEventListener('scroll', function (e) {
      const t = e.target;
      if (t && t.nodeType === 1) reveal(t);
      else reveal(root);
    }, true);
    document.addEventListener('pointermove', function (e) {
      if (e.pointerType === 'touch') return;
      if (e.clientX >= window.innerWidth - 14) reveal(root);
    }, { passive: true });
  }

  async function initShell() {
    initScrollFeel();
    if (Q.isWebAppWindow()) document.body.classList.add('webapp-window');
    if (!document.querySelector('link[rel="icon"]')) {
      [['32x32', '/assets/icon-32.png'], ['16x16', '/assets/icon-16.png']].forEach(function (pair) {
        const icon = document.createElement('link');
        icon.rel = 'icon';
        icon.type = 'image/png';
        icon.sizes = pair[0];
        icon.href = pair[1];
        document.head.appendChild(icon);
      });
    }
    if (!document.querySelector('link[rel="apple-touch-icon"]')) {
      const apple = document.createElement('link');
      apple.rel = 'apple-touch-icon';
      apple.sizes = '180x180';
      apple.href = '/assets/icon-180.png';
      document.head.appendChild(apple);
    }
    if (!document.querySelector('meta[name="theme-color"]')) {
      const tc = document.createElement('meta');
      tc.name = 'theme-color';
      tc.content = '#101722';
      document.head.appendChild(tc);
    }
    const saved = (function () { try { return localStorage.getItem('q-theme'); } catch (_) { return null; } })();
    applyTheme(saved || 'dark');
    await Q.ready;
    const user = Q.session.user;
    if (user && user.theme) applyTheme(user.theme);

    const path = location.pathname;
    const pending = Q.session.pending || {};
    const attention = (pending.friendRequests || 0) + (pending.lobbyInvites || 0) + (pending.unreadMessages || 0);
    const items = [
      ['/', 'Home'],
      ['/lobby', 'Play'],
      ['/leaderboard', 'Rankings'],
      ['/compare', 'Compare'],
      ['/friends', 'Friends'],
      ['/forum', 'Forum'],
      ['/support', 'Support'],
      ['/shop', 'Shop'],
    ];
    const links = items.map(function (it) {
      const active = it[0] === '/' ? path === '/' : path.indexOf(it[0]) === 0;
      return '<a href="' + it[0] + '"' + (active ? ' class="active"' : '') + '>' + Q.esc(it[1]) + '</a>';
    }).join('');

    const upgrade = user && user.hasPlus
      ? '<span class="pill" title="Queued Plus is active on this account">◆ Upgraded</span>'
      : '<a class="btn btn-sm btn-upgrade" href="/upgrade">Upgrade</a>';
    const navExtra = upgrade;
    const account = user
      ? '<div class="account-menu">' +
          '<button class="pill account-chip' + (user.isCreator ? ' creator-pfp' : '') + '" id="q-account-btn" aria-label="Account menu">' +
            Q.avatarOf(user, 24) +
            '<span>' + Q.esc(Q.nameOf(user)) + '</span>' +
            (user.isCreator ? ' ★' : '') + (user.isStaff ? ' ✦' : '') +
            (user.isFounderFriend && !user.isCreator ? ' ❖' : '') +
          '</button>' +
          '<div class="account-dropdown" id="q-account-dropdown" hidden>' +
            '<a href="/u/' + encodeURIComponent(user.vanity || user.steamid64) + '">Your profile</a>' +
            '<a href="/account">Account &amp; access code</a>' +
            '<a href="/friends">Friends &amp; messages' + (attention ? ' <span class="badge-dot" id="q-friends-badge" title="New request or message">!</span>' : '') + '</a>' +
            '<a href="/shop">Profile cosmetics</a>' +
            '<button type="button" id="q-logout">Sign out</button>' +
          '</div>' +
        '</div>' +
        '<button class="icon-btn" id="q-theme-btn" title="Toggle theme" aria-label="Toggle theme">◐</button>' +
        navExtra
      : Q.steamButton('Steam sign in', path + location.search) +
        '<button class="icon-btn" id="q-theme-btn" title="Toggle theme" aria-label="Toggle theme">◐</button>' +
        navExtra;

    const header = document.createElement('header');
    header.className = 'site-header';
    header.innerHTML = '<div class="wrap nav">' +
      '<a class="brand" href="/"><span class="brand-mark">Q</span><span>Queued</span></a>' +
      '<button class="icon-btn nav-toggle" id="q-nav-toggle" aria-label="Menu">☰</button>' +
      '<nav class="nav-links" id="q-nav-links">' + links + '</nav>' +
      '<div class="nav-actions">' + account + '</div>' +
      '</div>';
    document.body.insertBefore(header, document.body.firstChild);

    const footer = document.createElement('footer');
    footer.className = 'site-footer';
    footer.innerHTML = '<div class="wrap footer-row">' +
      '<div><strong style="color:var(--text);letter-spacing:.1em">QUEUED</strong> · Invite-only solo queue ranking platform. Verified Steam identities, real matches, real stats.</div>' +
      '<div class="footer-links"><a href="/">Home</a><a href="/how-it-works">How it works</a><a href="/lobby">Play</a><a href="/leaderboard">Rankings</a><a href="/compare">Compare</a><a href="/friends">Friends</a><a href="/forum">Forum</a><a href="/account">Account</a><a href="/support">Support</a><a href="/shop">Shop</a></div>' +
      '</div>';
    document.body.appendChild(footer);

    const toastWrap = document.createElement('div');
    toastWrap.className = 'toast-wrap';
    document.body.appendChild(toastWrap);

    const tbtn = document.getElementById('q-theme-btn');
    if (tbtn) tbtn.addEventListener('click', function () {
      const cur = document.documentElement.getAttribute('data-theme');
      applyTheme(cur === 'dark' ? 'light' : cur === 'light' ? 'black' : 'dark', true);
    });
    const nt = document.getElementById('q-nav-toggle');
    const navLinks = document.getElementById('q-nav-links');
    const closeNav = function () { if (navLinks) navLinks.classList.remove('open'); };
    if (nt) nt.addEventListener('click', function (e) {
      e.stopPropagation();
      navLinks.classList.toggle('open');
    });
    if (navLinks) navLinks.addEventListener('click', function (e) {
      if (e.target.closest('a')) closeNav();
    });
    document.addEventListener('click', function (e) {
      if (!e.target.closest || (!e.target.closest('.nav-links') && !e.target.closest('#q-nav-toggle'))) closeNav();
    });
    window.addEventListener('pageshow', closeNav);
    window.addEventListener('resize', closeNav);
    const qlo = document.getElementById('q-logout');
    if (qlo) qlo.addEventListener('click', async function () {
      try { await Q.post('/api/auth/logout', {}); } catch (_) {}
      location.href = '/';
    });
    const abtn = document.getElementById('q-account-btn');
    const adrop = document.getElementById('q-account-dropdown');
    if (abtn && adrop) {
      const closeMenu = function () { adrop.hidden = true; };
      abtn.addEventListener('click', function (e) {
        e.stopPropagation();
        adrop.hidden = !adrop.hidden;
      });
      adrop.addEventListener('click', function (e) {
        if (e.target.closest('a,button')) closeMenu();
      });
      document.addEventListener('click', function (e) {
        if (!e.target.closest || !e.target.closest('.account-menu')) closeMenu();
      });
      document.addEventListener('keydown', function (e) { if (e.key === 'Escape') closeMenu(); });
      window.addEventListener('pageshow', closeMenu);
      window.addEventListener('resize', closeMenu);
      document.getElementById('q-nav-links').addEventListener('click', function (e) {
        if (e.target.closest('a')) closeMenu();
      });
    }

    Q.openModal = function (title, contentHtml, onClose) {
      const bd = document.createElement('div');
      bd.className = 'modal-backdrop';
      bd.innerHTML = '<div class="modal"><div class="modal-head"><h3>' + Q.esc(title) +
        '</h3><button class="icon-btn" aria-label="Close">✕</button></div><div class="modal-body">' + contentHtml + '</div></div>';
      document.body.appendChild(bd);
      const close = function () { if (onClose) onClose(); bd.remove(); };
      bd.querySelector('.icon-btn').addEventListener('click', close);
      bd.addEventListener('click', function (e) { if (e.target === bd) close(); });
      return { el: bd, close: close };
    };

    document.addEventListener('click', function (e) {
      const cp = e.target.closest && e.target.closest('[data-copy-code]');
      if (cp) Q.copy(cp.dataset.copyCode, 'Access code copied');
    });

    // Mandatory safety notice before any Steam sign-in redirect.
    document.addEventListener('click', function (e) {
      const a = e.target.closest && e.target.closest('a[href*="/api/auth/steam/login"]');
      if (!a || a.closest('.modal')) return;
      e.preventDefault();
      const href = a.getAttribute('href');
      const go = href + (href.indexOf('?') >= 0 ? '&' : '?') + 'ack=1';
      const m = Q.openModal('Before you sign in with Steam',
        '<p><strong>Queued never asks for your Steam password.</strong></p>' +
        '<p>You sign in on Steam\'s own page at steamcommunity.com, then come right back here.</p>' +
        '<ul class="tiny" style="color:var(--text-2);padding-left:18px;line-height:1.8">' +
          '<li>We only receive your public SteamID64, name and avatar.</li>' +
          '<li>Never enter your Steam password on any site that is not Steam.</li>' +
          '<li>Nothing happens until you continue.</li>' +
        '</ul>' +
        '<div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:14px">' +
          '<a class="btn btn-steam" href="' + Q.esc(go) + '">' +
            '<img src="/assets/steam.svg" alt="" width="22" height="22"><span>Continue to Steam</span></a>' +
          '<button class="btn btn-ghost" id="steam-gate-cancel">Cancel</button>' +
        '</div>');
      m.el.querySelector('#steam-gate-cancel').addEventListener('click', m.close);
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initShell);
  } else {
    initShell();
  }
})();
