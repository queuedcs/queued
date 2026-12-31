/* Support tickets with optional real photo/screenshot attachments. */
(function () {
  'use strict';
  const Q = window.Q;
  const TYPES = { 'image/png': 'image/png', 'image/jpeg': 'image/jpeg', 'image/webp': 'image/webp', 'image/gif': 'image/gif' };
  let attachments = [];

  function fileToBase64(file) {
    return new Promise(function (resolve, reject) {
      const r = new FileReader();
      r.onload = function () {
        resolve(String(r.result || '').split(',')[1] || '');
      };
      r.onerror = function () { reject(new Error('Could not read ' + file.name)); };
      r.readAsDataURL(file);
    });
  }

  function renderPreviews() {
    const nameEl = document.getElementById('ticket-file-name');
    if (nameEl) nameEl.textContent = attachments.length
      ? attachments.length + (attachments.length === 1 ? ' image selected' : ' images selected')
      : 'No file chosen';
    document.getElementById('attach-previews').innerHTML = attachments.map(function (a, i) {
      return '<div style="position:relative"><img src="' + a.url + '" alt="Attachment ' + (i + 1) + '">' +
        '<button type="button" class="icon-btn" data-rm="' + i + '" style="position:absolute;top:2px;right:2px;padding:2px 6px;font-size:11px">✕</button></div>';
    }).join('');
    document.querySelectorAll('[data-rm]').forEach(function (b) {
      b.addEventListener('click', function () {
        const idx = Number(b.dataset.rm);
        URL.revokeObjectURL(attachments[idx].url);
        attachments.splice(idx, 1);
        renderPreviews();
      });
    });
  }

  function statusLabel(status) {
    return String(status || 'open').replace(/_/g, ' ');
  }

  async function loadTickets() {
    const d = await Q.get('/api/tickets');
    const list = d.tickets || [];
    document.getElementById('ticket-count').textContent = String(list.length);
    document.getElementById('ticket-list').innerHTML = list.length
      ? list.map(function (t) {
          const imgs = (t.attachments || []).map(function (a) {
            return '<img src="/api/attachments/' + encodeURIComponent(a.id) + '" alt="Ticket attachment" loading="lazy">';
          }).join('');
          const replies = (t.replies || []).map(function (r) {
            const mine = Q.session.user && r.steamid64 === Q.session.user.steamid64 && !r.isStaff;
            return '<div class="ticket-reply' + (r.isStaff ? ' staff' : '') + '">' +
              '<div class="who"><strong>' + Q.esc(r.isStaff ? 'Queued Support' : (mine ? 'You' : r.author)) + '</strong>' +
              ' <span class="tiny muted">' + Q.timeAgo(r.created_at) + '</span></div>' +
              '<div class="bubble">' + Q.esc(r.body) + '</div></div>';
          }).join('');
          return '<div class="rip-source ticket-card" data-ticket="' + Q.esc(t.id) + '">' +
            '<div style="display:flex;justify-content:space-between;gap:8px;align-items:flex-start">' +
            '<strong>' + Q.esc(t.subject) + '</strong><span class="pill pill-muted ticket-status">' + Q.esc(statusLabel(t.status)) + '</span></div>' +
            '<p class="tiny" style="margin:8px 0 0">' + Q.esc(t.body) + '</p>' +
            (imgs ? '<div class="ticket-imgs">' + imgs + '</div>' : '') +
            '<div class="ticket-thread">' + (replies || '') + '</div>' +
            '<form class="ticket-reply-form" data-ticket="' + Q.esc(t.id) + '">' +
              '<div class="field" style="margin:6px 0 0"><label>Reply to support</label>' +
              '<textarea name="body" rows="2" maxlength="4000" required placeholder="Write a reply..."></textarea></div>' +
              '<button class="btn btn-sm btn-primary" type="submit">Send reply</button></form>' +
            '<div class="tiny muted" style="margin-top:6px">' + Q.timeAgo(t.updated_at || t.created_at) + ' · #' + Q.esc(t.id) + '</div></div>';
        }).join('')
      : '<div class="empty"><strong>No tickets</strong>You have not submitted any support tickets.</div>';
    document.querySelectorAll('.ticket-reply-form').forEach(function (form) {
      form.addEventListener('submit', async function (e) {
        e.preventDefault();
        const body = String(form.querySelector('textarea').value || '').trim();
        if (!body) { Q.toast('Write a reply first', true); return; }
        const btn = form.querySelector('button');
        if (btn) btn.disabled = true;
        try {
          await Q.post('/api/tickets/' + encodeURIComponent(form.dataset.ticket) + '/reply', { body: body });
          Q.toast('Reply sent');
          await loadTickets();
        } catch (err) {
          Q.toast(err.message, true);
          if (btn) btn.disabled = false;
        }
      });
    });
  }

  async function init() {
    await Q.ready;
    if (!Q.session.user) {
      document.getElementById('support-auth').innerHTML =
        '<div class="empty"><strong>Sign in with Steam to open a ticket</strong>' +
        '<div style="margin-top:16px">' + Q.steamButton('Sign in through Steam', '/support') + '</div></div>';
      return;
    }
    document.getElementById('support-body').hidden = false;
    document.getElementById('ticket-file-btn').addEventListener('click', function () {
      document.getElementById('ticket-files').click();
    });
    document.getElementById('ticket-files').addEventListener('change', function (e) {
      const files = Array.from(e.target.files || []);
      for (const f of files) {
        if (attachments.length >= 3) break;
        if (!TYPES[f.type]) { Q.toast('Only PNG, JPEG, WebP and GIF images are accepted', true); continue; }
        if (f.size > 3 * 1024 * 1024) { Q.toast(f.name + ' is larger than 3 MB', true); continue; }
        attachments.push({ file: f, mime: TYPES[f.type], url: URL.createObjectURL(f) });
      }
      e.target.value = '';
      renderPreviews();
    });
    document.getElementById('ticket-form').addEventListener('submit', async function (e) {
      e.preventDefault();
      const f = new FormData(e.target);
      try {
        const payload = {
          subject: String(f.get('subject') || ''),
          body: String(f.get('body') || ''),
          attachments: [],
        };
        for (const a of attachments) {
          payload.attachments.push({ mime: a.mime, data: await fileToBase64(a.file) });
        }
        await Q.post('/api/tickets', payload);
        attachments.forEach(function (a) { URL.revokeObjectURL(a.url); });
        attachments = [];
        renderPreviews();
        e.target.reset();
        Q.toast('Ticket saved');
        loadTickets();
      } catch (err) { Q.toast(err.message, true); }
    });
    loadTickets();
  }
  init();
})();
