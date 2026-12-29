/* Friends: friend requests, live presence, direct messages. */
(function () {
  'use strict';
  const Q = window.Q;
  let data = { accepted: [], incoming: [], outgoing: [], lobbyInvites: [] };
  let chatWith = null;

  function $(id) { return document.getElementById(id); }

  function renderFriends() {
    $('friend-count').textContent = data.accepted.length + (data.accepted.length === 1 ? ' friend' : ' friends');
    if ($('friend-panel-count')) $('friend-panel-count').textContent = data.accepted.length;

    const list = $('friend-list');
    const search = (($('friend-search') || {}).value || '').trim().toLowerCase();
    const sorted = data.accepted.slice().sort(function (a, b) {
      const ao = a.state !== 'Offline' ? 1 : 0;
      const bo = b.state !== 'Offline' ? 1 : 0;
      return (bo - ao) || ((b.elo || 0) - (a.elo || 0)) || Q.nameOf(a).localeCompare(Q.nameOf(b));
    });
    const shown = sorted.filter(function (f) {
      if (!search) return true;
      return (Q.nameOf(f) || '').toLowerCase().indexOf(search) >= 0 ||
        (f.rank || '').toLowerCase().indexOf(search) >= 0 ||
        String(f.steamid64).indexOf(search) >= 0;
    });
    list.innerHTML = data.accepted.length ? (shown.length ? shown.map(function (f) {
      const online = f.state !== 'Offline';
      return '<div class="friend-row" data-player-id="' + Q.esc(f.steamid64 || '') + '" data-player-name="' + Q.esc(Q.nameOf(f)) + '">' + Q.avatarOf(f, 36) +
        '<div class="friend-main"><strong>' + Q.esc(Q.nameOf(f)) + '</strong> ' +
        (f.unread ? '<span class="badge-dot" title="Unread messages">!</span> ' : '') +
        (f.staffTitle ? Q.staffBadge(f.staffTitle) + ' ' : '') +
        (f.isFounderFriend && !f.isCreator ? '<span class="pill ff-chip">Founder\'s Friend</span> ' : '') +
        '<span class="tiny ' + (online ? 'state-online' : 'muted') + '"><span class="live-dot' + (online ? ' on' : '') + '"></span>' + Q.esc(f.state) + '</span>' +
        '<div class="tiny muted">' + Q.esc(f.rank) + ' · ' + Q.fmt(f.elo) + ' ELO · ' + Q.esc(f.region) + '</div></div>' +
        '<div class="friend-actions">' +
          '<button class="btn btn-sm" data-chat="' + Q.esc(f.steamid64) + '">Message</button>' +
          '<a class="btn btn-sm btn-ghost" href="/compare?a=' + encodeURIComponent(Q.session.user.vanity || Q.session.user.steamid64) + '&b=' + encodeURIComponent(f.vanity || f.steamid64) + '">Compare</a>' +
          '<a class="btn btn-sm btn-ghost" href="/u/' + encodeURIComponent(f.vanity || f.steamid64) + '">Profile</a>' +
          '<button class="btn btn-sm btn-ghost" data-remove="' + Q.esc(f.steamid64) + '">Remove</button>' +
        '</div></div>';
    }).join('') : '<div class="empty"><strong>No friends match that search</strong>Try a different name, rank or SteamID64.</div>')
      : '<div class="empty"><strong>No friends yet</strong>Add someone by vanity URL, QID or SteamID64.</div>';

    list.querySelectorAll('[data-chat]').forEach(function (b) {
      b.addEventListener('click', function () { openChat(b.dataset.chat); });
    });
    list.querySelectorAll('[data-remove]').forEach(function (b) {
      b.addEventListener('click', async function () {
        try {
          await Q.post('/api/friends', { action: 'remove', steamid64: b.dataset.remove });
          Q.toast('Friend removed');
          await load();
        } catch (e) { Q.toast(e.message, true); }
      });
    });

    const reqs = $('request-list');
    const all = data.incoming.map(function (f) { return Object.assign({ dir: 'in' }, f); })
      .concat(data.outgoing.map(function (f) { return Object.assign({ dir: 'out' }, f); }));
    reqs.innerHTML = all.length ? all.map(function (f) {
      return '<div class="friend-row" data-player-id="' + Q.esc(f.steamid64 || '') + '" data-player-name="' + Q.esc(Q.nameOf(f)) + '">' + Q.avatarOf(f, 32) +
        '<div class="friend-main"><strong>' + Q.esc(Q.nameOf(f)) + '</strong>' +
        '<div class="tiny muted">' + (f.dir === 'in' ? 'Wants to be friends' : 'Request sent') + ' · ' + Q.timeAgo(f.requestedAt) + '</div></div>' +
        '<div class="friend-actions">' +
          (f.dir === 'in'
            ? '<button class="btn btn-sm btn-primary" data-accept="' + Q.esc(f.steamid64) + '">Accept</button>' +
              '<button class="btn btn-sm btn-ghost" data-decline="' + Q.esc(f.steamid64) + '">Decline</button>'
            : '<button class="btn btn-sm btn-ghost" data-cancel="' + Q.esc(f.steamid64) + '">Cancel</button>') +
        '</div></div>';
    }).join('') : '<div class="empty"><strong>No pending requests</strong></div>';

    reqs.querySelectorAll('[data-accept]').forEach(function (b) {
      b.addEventListener('click', async function () {
        await Q.post('/api/friends', { action: 'accept', steamid64: b.dataset.accept });
        Q.toast('Friend added');
        await load();
      });
    });
    reqs.querySelectorAll('[data-decline], [data-cancel]').forEach(function (b) {
      b.addEventListener('click', async function () {
        await Q.post('/api/friends', {
          action: b.dataset.decline ? 'decline' : 'remove', steamid64: b.dataset.decline || b.dataset.cancel
        });
        await load();
      });
    });
  }

  async function openChat(sid) {
    chatWith = sid;
    await loadChat();
  }

  async function loadChat() {
    const area = $('chat-area');
    const prevInput = document.getElementById('chat-input');
    const draft = prevInput ? prevInput.value : '';
    const wasFocused = !!prevInput && document.activeElement === prevInput;
    const prevLog = document.getElementById('chat-log');
    const prevScroll = prevLog ? prevLog.scrollTop : 0;
    const atBottom = !prevLog || (prevLog.scrollHeight - prevLog.scrollTop - prevLog.clientHeight < 24);
    if (!chatWith) {
      $('chat-title').textContent = 'Direct messages';
      $('chat-title').removeAttribute('data-player-id');
      $('chat-title').removeAttribute('data-player-name');
      area.innerHTML = '<div class="empty"><strong>Pick a friend</strong>Click Message on a friend to start a conversation.</div>';
      return;
    }
    try {
      const d = await Q.get('/api/messages?with=' + encodeURIComponent(chatWith));
      $('chat-title').textContent = 'With ' + Q.nameOf(d.with);
      $('chat-title').setAttribute('data-player-id', (d.with && d.with.steamid64) || chatWith);
      $('chat-title').setAttribute('data-player-name', Q.nameOf(d.with));
      area.innerHTML =
        '<div class="chat-box" id="chat-log">' +
          (d.messages.length ? d.messages.map(function (m) {
            const mine = m.from_sid === Q.session.user.steamid64;
            return '<div class="chat-msg' + (mine ? ' mine' : '') + '">' +
              '<div class="who">' + Q.esc(mine ? 'You' : Q.nameOf(d.with)) + ' · ' + Q.timeAgo(m.created_at) + '</div>' +
              '<div class="bubble">' + Q.esc(m.body) + '</div></div>';
          }).join('') : '<div class="tiny muted">No messages yet. Say hello.</div>') +
        '</div>' +
        '<form id="chat-form" style="display:flex;gap:8px;align-items:end">' +
          '<div class="field" style="flex:1;margin:0"><label>Message</label><input id="chat-input" maxlength="2000" required placeholder="Write a message…"></div>' +
          '<button class="btn btn-primary" type="submit">Send</button>' +
        '</form>';
      const log = $('chat-log');
      log.scrollTop = atBottom ? log.scrollHeight : prevScroll;
      Q.post('/api/messages/read', { with: chatWith }).catch(function () {});
      const fr = data.accepted.find(function (x) { return x.steamid64 === chatWith; });
      if (fr && fr.unread) { fr.unread = 0; renderFriends(); }
      const badge = document.getElementById('q-friends-badge');
      if (badge && Q.session && Q.session.pending) {
        Q.session.pending.unreadMessages = 0;
        const pd = Q.session.pending;
        if (!pd.friendRequests && !pd.lobbyInvites) badge.remove();
      }
      const inp = $('chat-input');
      if (inp && draft) inp.value = draft;
      if (inp && wasFocused) inp.focus();
      $('chat-form').addEventListener('submit', async function (e) {
        e.preventDefault();
        const inp = $('chat-input');
        const body = inp.value.trim();
        if (!body) return;
        try {
          await Q.post('/api/messages', { to: chatWith, body: body });
          inp.value = '';
          await loadChat();
        } catch (err) { Q.toast(err.message, true); }
      });
    } catch (e) {
      area.innerHTML = '<div class="empty"><strong>Could not load conversation</strong>' + Q.esc(e.message) + '</div>';
    }
  }

  async function load() {
    try {
      data = await Q.get('/api/friends');
      renderFriends();
      loadChat();
    } catch (e) { Q.toast(e.message, true); }
  }

  async function init() {
    await Q.ready;
    if (!Q.session.user) {
      $('auth-box').innerHTML = '<div class="empty"><strong>Sign in with Steam to see your friends</strong>' +
        '<div style="margin-top:16px">' + Q.steamButton('Sign in through Steam', '/friends') + '</div></div>';
      return;
    }
    $('friends-body').hidden = false;
    $('friends-access').innerHTML = Q.accessBox(Q.session.user);
    $('add-form').addEventListener('submit', async function (e) {
      e.preventDefault();
      const ident = $('add-ident').value.trim();
      try {
        const d = await Q.post('/api/friends', { action: 'add', ident: ident });
        $('add-ident').value = '';
        Q.toast(d.status === 'accepted' ? 'You are now friends' : 'Friend request sent');
        await load();
      } catch (err) { Q.toast(err.message, true); }
    });
    $('friend-search').addEventListener('input', renderFriends);
    window.addEventListener('q-relationship-change', function (e) {
      if (e.detail && e.detail.blocked) {
        if (chatWith && chatWith === e.detail.steamid64) chatWith = null;
        load();
      }
    });
    await load();
    setInterval(function () { if (document.visibilityState === 'visible') load(); }, 12000);
  }
  init();
})();
