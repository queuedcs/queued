/* The access key rides in the URL fragment, which never reaches the server or logs. */
(function () {
  'use strict';
  const raw = location.hash.replace(/^#/, '');
  if (!raw) return;
  let key = raw;
  try { key = decodeURIComponent(raw); } catch (_) {}
  history.replaceState(null, '', location.pathname);
  const f = document.createElement('form');
  f.method = 'post';
  f.action = '/enter';
  const i = document.createElement('input');
  i.type = 'hidden';
  i.name = 'key';
  i.value = key;
  f.appendChild(i);
  document.body.appendChild(f);
  f.submit();
})();
