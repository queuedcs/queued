/* Community forum: real signed-in users posting their own threads & replies. */
(function () {
  'use strict';
  const Q = window.Q;
  const CATS = {
    general: 'General',
    'site-feedback': 'Site feedback',
    strategy: 'Strategy',
    'bug-reports': 'Bug reports',
  };
  let threads = [], categories = [];

  function $(id) { return document.getElementById(id); }

  function openThread(tid) {
    location.hash = 't/' + encodeURIComponent(tid);
    renderThread(tid);
  }

  function renderList() {
    $('forum-list').hidden = false;
    $('forum-thread').hidden = true;
    $('new-thread-btn').hidden = !Q.session.user;
    const box = $('forum-list');
    box.innerHTML = '<div class="panel"><div class="panel-head"><h3>Discussions</h3>' +
      '<span class="tiny muted">' + threads.length + ' threads</span></div>' +
      (threads.length ? threads.map(function (t) {
        const author = t.author || {};
        return '<div class="thread-row" data-player-id="' + Q.esc(author.steamid64 || '') + '" data-player-name="' + Q.esc(author.display_name || '') + '">' + Q.avatarOf(author, 36) +
          '<div class="thread-main"><a href="#t/' + encodeURIComponent(t.id) + '" class="thread-item">' + Q.esc(t.title) + '</a>' +
          '<div class="tiny muted"><span class="thread-tag">' + Q.esc(CATS[t.category] || t.category) + '</span> · ' +
          Q.esc(author.display_name || 'Player') +
          (author.isCreator ? ' <span class="pill creator-chip">Creator</span>' : '') +
          ' · ' + Q.timeAgo(t.created_at) + '</div></div>' +
          '<div class="tiny muted">' + t.replies + ' replies' + (t.pinned ? ' · Pinned' : '') + '</div>' +
          '</div>';
      }).join('') : '<div class="empty"><strong>No discussions yet</strong>Zero threads have been posted. Start the first one.</div>') +
      '</div>';
    box.querySelectorAll('.thread-item').forEach(function (a) {
      a.addEventListener('click', function (e) {
        e.preventDefault();
        openThread(a.getAttribute('href').split('/').pop());
      });
    });
  }

  function renderThread(tid) {
    const t = threads.find(function (x) { return x.id === tid; });
    if (!t) { renderList(); return; }
    $('forum-list').hidden = true;
    $('forum-thread').hidden = false;
    const author = t.author || {};
    const box = $('forum-thread');
    box.innerHTML = '<div style="margin-bottom:12px"><button class="btn btn-sm btn-ghost" id="back-forum">← All discussions</button></div>' +
      '<div class="panel"><div class="panel-head"><h3>' + Q.esc(t.title) + '</h3>' +
      '<span class="thread-tag">' + Q.esc(CATS[t.category] || t.category) + '</span></div>' +
      '<div class="tiny muted" style="margin-bottom:14px" data-player-id="' + Q.esc(author.steamid64 || '') + '" data-player-name="' + Q.esc(author.display_name || '') + '">' + Q.avatarOf(author, 24) + ' ' +
      Q.esc(author.display_name || 'Player') +
      (author.isCreator ? ' <span class="pill creator-chip">Creator</span>' : '') + ' · ' + Q.timeAgo(t.created_at) + '</div>' +
      '<div class="post-body">' + Q.esc(t.body) + '</div></div>' +
      '<div class="panel" style="margin-top:14px"><div class="panel-head"><h3>Replies</h3><span class="tiny muted" id="reply-count">…</span></div>' +
      '<div id="reply-list"></div>' +
      (Q.session.user && !t.locked
        ? '<form id="reply-form" style="margin-top:16px"><div class="field"><label>Add a reply</label>' +
          '<textarea id="reply-body" rows="3" maxlength="3000" required placeholder="Share your thoughts…"></textarea></div>' +
          '<button class="btn btn-primary btn-sm" type="submit">Post reply</button></form>'
        : (!Q.session.user ? '<div class="tiny muted" style="margin-top:12px">Sign in with Steam to reply.</div>' : '')) +
      '</div>';
    $('back-forum').addEventListener('click', function () {
      location.hash = '';
      renderList();
    });
    if ($('reply-form')) {
      $('reply-form').addEventListener('submit', async function (e) {
        e.preventDefault();
        const body = $('reply-body').value.trim();
        try {
          await Q.post('/api/forum/' + encodeURIComponent(tid) + '/reply', { body: body });
          $('reply-body').value = '';
          await loadPosts(tid);
          Q.toast('Reply posted');
        } catch (err) { Q.toast(err.message, true); }
      });
    }
    loadPosts(tid);
  }

  async function loadPosts(tid) {
    try {
      const d = await Q.get('/api/forum/' + encodeURIComponent(tid) + '/posts');
      const posts = d.posts || [];
      $('reply-count').textContent = posts.length + (posts.length === 1 ? ' reply' : ' replies');
      $('reply-list').innerHTML = posts.length ? posts.map(function (p) {
        const a = p.author || {};
        return '<div class="post-row" data-player-id="' + Q.esc(a.steamid64 || '') + '" data-player-name="' + Q.esc(a.display_name || '') + '">' + Q.avatarOf(a, 36) +
          '<div style="flex:1"><div class="tiny muted"><strong style="color:var(--text)">' + Q.esc(a.display_name || 'Player') + '</strong> ' +

          (a.isCreator ? ' <span class="pill creator-chip">Creator</span>' : '') + ' · ' + Q.timeAgo(p.created_at) + '</div>' +
          '<div class="post-body">' + Q.esc(p.body) + '</div></div></div>';
      }).join('') : '<div class="empty"><strong>No replies yet</strong></div>';
    } catch (e) { Q.toast(e.message, true); }
  }

  function showNewThread() {
    const modal = Q.openModal('New discussion',
      '<form id="new-thread-form">' +
      '<div class="field"><label>Category</label><select id="nt-cat">' +
      (categories || Object.keys(CATS)).map(function (c) {
        return '<option value="' + Q.esc(c) + '">' + Q.esc(CATS[c] || c) + '</option>';
      }).join('') + '</select></div>' +
      '<div class="field"><label>Title</label><input id="nt-title" maxlength="120" required placeholder="What do you want to discuss?"></div>' +
      '<div class="field"><label>Post</label><textarea id="nt-body" rows="5" maxlength="5000" required placeholder="Write your post…"></textarea></div>' +
      '<button class="btn btn-primary" type="submit">Post discussion</button></form>');
    modal.el.querySelector('#new-thread-form').addEventListener('submit', async function (e) {
      e.preventDefault();
      try {
        const d = await Q.post('/api/forum', {
          category: modal.el.querySelector('#nt-cat').value,
          title: modal.el.querySelector('#nt-title').value.trim(),
          body: modal.el.querySelector('#nt-body').value.trim(),
        });
        modal.close();
        Q.toast('Discussion posted');
        await load();
        openThread(d.id);
      } catch (err) { Q.toast(err.message, true); }
    });
  }

  async function load() {
    const d = await Q.get('/api/forum');
    threads = d.threads || [];
    categories = d.categories || Object.keys(CATS);
    const hash = location.hash.replace(/^#/, '');
    if (hash.indexOf('t/') === 0) renderThread(decodeURIComponent(hash.slice(2)));
    else renderList();
  }

  Q.ready.then(async function () {
    if (!Q.session.user) {
      $('forum-auth').innerHTML = '<div class="empty"><strong>Sign in with Steam to post</strong>' +
        '<p>Read discussions freely, or sign in to start a thread and reply.</p>' +
        '<div style="margin-top:16px">' + Q.steamButton('Sign in through Steam', '/forum') + '</div></div>';
    }
    $('new-thread-btn').addEventListener('click', function () {
      if (!Q.requireSignIn('/forum')) return;
      showNewThread();
    });
    window.addEventListener('hashchange', load);
    await load();
  });
})();
