/* The small window with a sign-in code or link. Everything in a card comes from an email, so it is only ever set as text. */
const $ = s => document.querySelector(s);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const native = () => window.pywebview?.api;
let drawn = null, fails = 0, over = false, seenAny = false;

async function call(path, body) {
  const r = await fetch('/api/' + path, body ? { method: 'POST', headers: { 'X-Requested-With': 'sorter', 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {});
  if (!r.ok) throw Object.assign(new Error(r.statusText), { status: r.status });
  return r.json();
}
function shut() { if (over) return; over = true; if (native()) native().close(); else window.close(); }
async function dismiss(id) { try { await call('signin/dismiss', id ? { id } : {}); } catch (e) { /* the app is gone or locked */ } if (id) await look(); else shut(); }

async function copy(card, btn) {
  let ok = false;
  try { ok = native() ? await native().copy(card.copy) : (await navigator.clipboard.writeText(card.copy), true); } catch (e) { /* said below */ }
  btn.textContent = ok ? 'Copied' : 'Select it and press Ctrl+C';
  setTimeout(() => { btn.textContent = 'Copy'; }, 2500);
}
function linkPart(card) {
  const box = el('div', 'link'), goes = el('div', 'goes');
  goes.append('The link goes to ', el('b', '', card.site));
  const a = el('a', 'btn' + (card.danger ? '' : ' primary'), card.kind === 'signin' ? 'Open the sign-in link' : 'Open the confirmation link');
  a.href = card.url; a.target = '_blank'; a.rel = 'noopener noreferrer';
  if (card.danger) {   // two clicks for one that looks fake
    let sure = false;
    a.textContent = 'Open it anyway…';
    a.onclick = e => { if (!sure) { e.preventDefault(); sure = true; a.textContent = `Yes, open ${card.site}`; fit(); } };
  }
  box.append(goes);
  if (card.note) box.append(el('div', 'muted', card.note));
  box.append(a);
  return box;
}
function draw(cards) {
  $('#cards').replaceChildren(...cards.map(c => {
    const card = el('section', 'card'), from = el('div', 'from');
    from.append(el('b', '', c.name || c.addr), ...(c.name ? [el('span', 'addr', c.addr)] : []));
    card.append(from, el('div', 'muted', c.subject), el('div', 'muted when'));
    card.querySelector('.when').dataset.at = c.at; card.querySelector('.when').dataset.to = c.to;
    if (c.warn.length) {
      const w = el('div', 'warn' + (c.danger ? ' danger' : ''));
      w.append(el('b', '', c.danger ? 'This may be a fake' : 'Check this first'), ...c.warn.map(t => el('div', '', t)));
      card.append(w);
    }
    if (c.code) {
      const row = el('div', 'code'), out = el('output', c.code.length > 9 ? 'long' : '', c.code), b = el('button', 'primary', 'Copy');
      b.onclick = () => copy(c, b);
      row.append(out, b); card.append(row);
    }
    if (c.url) card.append(linkPart(c));
    if (cards.length > 1) { const b = el('button', '', 'Dismiss'); b.style.marginTop = '8px'; b.onclick = () => dismiss(c.id); card.append(b); }
    return card;
  }));
}
function fit() { if (drawn && native()) native().fit(Math.ceil($('#all').getBoundingClientRect().height)); }
const ago = s => s < 60 ? 'just now' : s < 120 ? '1 minute ago' : `${Math.floor(s / 60)} minutes ago`;

async function look() {
  if (over) return;
  let r;
  try { r = await call('signin/cards'); fails = 0; }
  catch (e) { if (e.status === 401 || e.status === 423 || ++fails > 3) shut(); return; }   // locked, or the app has stopped
  if (!r.cards.length) { if (seenAny || ++fails > 3) shut(); return; }
  seenAny = true;
  const sig = JSON.stringify(r.cards), isNew = sig !== drawn;
  if (isNew) {
    for (const [k, v] of Object.entries(r.theme)) document.documentElement.style.setProperty('--' + k, v);
    document.documentElement.style.colorScheme = r.mode;
    draw(r.cards); drawn = sig;
  }
  document.querySelectorAll('.when').forEach(e => { e.textContent = `Arrived ${ago(r.now - e.dataset.at)}` + (e.dataset.to ? `, for ${e.dataset.to}` : ''); });
  if (isNew) fit();
}
async function start() {
  const k = new URLSearchParams(location.search).get('k');
  if (k) {
    await fetch('/api/auth/launch', { method: 'POST', headers: { 'X-Requested-With': 'sorter', 'Content-Type': 'application/json', 'X-Launch-Key': k }, body: '{}' }).catch(() => {});
    history.replaceState(null, '', location.pathname);
  }
  $('#close').onclick = () => dismiss();
  addEventListener('keydown', e => { if (e.key === 'Escape') dismiss(); });
  addEventListener('pywebviewready', fit);
  await look();
  setInterval(look, 1000);
}
start();
