/* Core: helpers, API, tabs, job polling, modal, theme, markdown. */
/* The fake Betterbird window (testlab.html) shares this file for its helpers. It is not the app's own window: no zoom, no "window is open" heartbeat. */
const NO_ALIVE = location.pathname === '/testlab.html';
const $ = (s, r = document) => r.querySelector(s);
const view = () => $('#view');
const S = { tab: 'profiles', st: null, themes: {}, mail: { filter: { folder: 'inbox' }, sel: null, threads: true }, ui: {}, draftCount: 0 };
const profs = () => S.st?.settings.profiles || [];
const ACCOUNTS = { map: f => profs().map(p => p.id).map(f), forEach: f => profs().map(p => p.id).forEach(f), reduce: (f, i) => profs().map(p => p.id).reduce(f, i), get length() { return profs().length; } };
const pname = id => (profs().find(p => p.id === id) || {}).name || id;
const NICE = new Proxy({}, { get: (_, id) => pname(id) });
const curProfile = () => S.st?.settings.profile || '';
/* one address of that mailbox (a sub account), or '' for all of it. It stays selected until another mailbox or address is chosen. */
const curAlias = () => S.st?.scope?.alias || '';
const pids = () => profs().map(p => p.id);
const firstProfile = () => curProfile() || profs()[0]?.id || '';

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'html') el.innerHTML = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'value') el.value = v;
    else if (k === 'checked' || k === 'disabled' || k === 'selected') el[k] = !!v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat(9)) if (kid != null && kid !== false) el.append(kid.nodeType ? kid : document.createTextNode(kid));
  return el;
}
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const fmt = n => (n ?? 0).toLocaleString();
const when = ts => { if (!ts) return ''; const d = new Date(ts * 1000), n = new Date();
  return d.toDateString() === n.toDateString() ? d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
    : d.getFullYear() === n.getFullYear() ? d.toLocaleDateString([], { month: 'short', day: 'numeric' }) : d.toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' }); };
const appendAll = (parent, ...kids) => { kids.flat(9).forEach(k => { if (k != null && k !== false) parent.append(k.nodeType ? k : document.createTextNode(k)); }); return parent; };
const debounce = (fn, ms = 250) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

async function api(path, opts = {}) {
  const o = { method: opts.method || 'GET', headers: { 'X-Requested-With': 'sorter' } };
  if (opts.body !== undefined) { o.body = JSON.stringify(opts.body); o.headers['Content-Type'] = 'application/json'; if (!opts.method) o.method = 'POST'; }
  const r = await fetch('/api/' + path, o);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    // locked or signed out: go back to the PIN screen (once)
    if ((r.status === 423 || (r.status === 401 && !path.startsWith('auth/'))) && !api.reloading) { api.reloading = true; location.reload(); }
    throw new Error(data.error || r.statusText);
  }
  return data;
}
function toast(msg, err) { const t = $('#toast'); t.textContent = msg; t.className = 'show' + (err ? ' err' : ''); clearTimeout(toast.t); toast.t = setTimeout(() => t.className = '', err ? 5000 : 2600); }
const guard = fn => async (...a) => { try { return await fn(...a); } catch (e) { toast(e.message, true); } };
/* Opening mail: the newest click wins. At most two messages load at once; while they do, only the last one clicked waits, and the ones
   clicked past are never asked for. An answer that comes after a newer click is dropped, so the reader never shows another message than the one selected. */
function newestOnly() {
  let latest = 0, busy = 0, next = null;
  const run = async job => {
    busy++;
    try { const r = await job.load(); if (job.n === latest) job.show(r); }
    catch (e) { if (job.n === latest) toast(e.message, true); }
    finally { busy--; if (next) { const j = next; next = null; run(j); } }
  };
  return (load, show) => { const job = { n: ++latest, load, show }; if (busy < 2) run(job); else next = job; };
}

function chipHue(s) { let x = 0; for (const c of String(s)) x = (x * 31 + c.charCodeAt(0)) % 360; return x; }
const chip = (cat, sub) => h('span', { class: 'chip', style: `--h:${chipHue(cat)}` }, sub && sub !== 'General' ? `${cat} / ${sub}` : cat);
const lvName = { 3: 'critical', 2: 'high', 1: 'medium' };
const lvPill = l => h('span', { class: 'lv lv' + l }, lvName[l] || '');

/* ---------- modal ---------- */
/* opts.stack: open on top of the window that is already open (which stays alive underneath) instead of replacing it.
   opts.guardClose: asked when the person closes it with the X, Escape or a click outside; return false to keep it open.
   opts.sticky: a click outside does not close it. opts.onclose: called once, however it was closed. */
function modal(title, body, buttons, wide, opts = {}) {
  const root = $('#modal-root');
  let layer = null, closed = false;
  const close = () => { if (closed) return; closed = true; document.removeEventListener('keydown', onKey); layer?.remove(); opts.onclose?.(); };
  const userClose = () => { if (opts.guardClose && opts.guardClose() === false) return; close(); };
  const onKey = e => { if (e.key === 'Escape' && layer && layer === root.lastElementChild) userClose(); };
  document.addEventListener('keydown', onKey);
  const foot = h('footer', {}, (buttons || []).map(b => h('button', { class: b.cls || '', onclick: guard(async e => {
    const btn = e.currentTarget; btn.disabled = true;      // a second press while it is working must not do it twice
    try { if (await b.run?.(close) !== false && !b.keep) close(); } finally { btn.disabled = false; }
  }) }, b.label)));
  const box = h('div', { class: 'modal' + (wide ? ' wide' : ''), role: 'dialog', 'aria-label': title },
    h('header', {}, h('h2', {}, title), h('button', { class: 'ghost', onclick: userClose, 'aria-label': 'Close' }, '✕')), h('div', { class: 'body' }, body), foot);
  layer = h('div', { class: 'back', onmousedown: e => { if (e.target === layer && !opts.sticky) userClose(); } }, box);
  if (!opts.stack) root.innerHTML = '';
  root.append(layer);
  return { close, box };
}

/* ---------- folder picker ---------- */
function pickFolder(start, onPick, hint) {
  let cur = start || '';
  const list = h('div', { class: 'dirs' }), path = h('input', { type: 'text' }), info = h('div', { class: 'small muted' });
  async function go(p) {
    const r = await guard(() => api('fs?path=' + encodeURIComponent(p || '')))();
    if (!r) return; cur = r.path; path.value = cur;
    info.textContent = `${r.eml} .eml file(s), ${r.mbox} .mbox file(s) in this folder`;
    list.innerHTML = ''; list.append(h('div', { onclick: () => go(r.parent) }, '↑  ..'));
    r.dirs.forEach(d => list.append(h('div', { onclick: () => go(cur.replace(/[\\/]$/, '') + (cur.includes('\\') ? '\\' : '/') + d) }, '📁 ' + d)));
  }
  path.addEventListener('keydown', e => { if (e.key === 'Enter') go(path.value); });
  modal('Choose a folder', h('div', { class: 'col' }, hint && h('div', { class: 'muted' }, hint), path, info,
    h('div', { style: 'height:300px;overflow:auto;border:1px solid var(--rule);border-radius:6px;padding:4px' }, list)),
    [{ label: 'Cancel' }, { label: 'Use this folder', cls: 'primary', run: () => onPick(cur) }]);
  go(cur);
}

/* ---------- theme ---------- */
function applyTheme(id) {
  const t = S.themes[id] || S.themes.harbor || Object.values(S.themes)[0];
  if (!t) return;
  for (const [k, v] of Object.entries(t.vars)) document.documentElement.style.setProperty('--' + k, v);
  document.documentElement.dataset.mode = t.mode || 'light';
  document.body.dataset.mode = t.mode || 'light';
}

/* ---------- markdown (just enough for the reports) ---------- */
function md(src) {
  const out = []; const lines = src.split('\n'); let i = 0;
  const inline = t => esc(t).replace(/`([^`]+)`/g, '<code>$1</code>').replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>').replace(/_([^_]+)_/g, '<i>$1</i>');
  while (i < lines.length) {
    const l = lines[i];
    if (l.startsWith('```')) { const code = []; i++; while (i < lines.length && !lines[i].startsWith('```')) code.push(lines[i++]); i++;
      out.push(`<pre><button class="small copy">Copy</button><code>${esc(code.join('\n'))}</code></pre>`); continue; }
    const hm = /^(#{1,3}) (.*)/.exec(l);
    if (hm) { out.push(`<h${hm[1].length}>${inline(hm[2])}</h${hm[1].length}>`); i++; continue; }
    if (l.startsWith('|')) { const rows = []; while (i < lines.length && lines[i].startsWith('|')) rows.push(lines[i++]);
      const cells = r => r.replace(/^\||\|$/g, '').split('|').map(c => c.trim());
      const head = cells(rows[0]), body = rows.slice(2).map(cells);
      out.push('<table><tr>' + head.map(c => `<th>${inline(c)}</th>`).join('') + '</tr>' + body.map(r => '<tr>' + r.map(c => `<td>${inline(c)}</td>`).join('') + '</tr>').join('') + '</table>'); continue; }
    if (/^- /.test(l)) { const items = []; while (i < lines.length && /^- /.test(lines[i])) items.push(lines[i++].slice(2)); out.push('<ul>' + items.map(x => `<li>${inline(x)}</li>`).join('') + '</ul>'); continue; }
    if (l.trim()) out.push(`<p>${inline(l)}</p>`); i++;
  }
  return out.join('\n');
}

/* ---------- tabs and polling ---------- */
const VIEWS = {};
/* ---------- the top bar: folders and tools as tabs; what is shown, tucked under "More", on the Advanced page or hidden is set in Settings > Menu ---------- */
const FOLDER_NAV = [['Inbox', { folder: 'inbox' }], ['Archive', { folder: 'archive' }], ['Sent', { folder: 'sent' }], ['Drafts', { drafts: '1' }], ['Spam', { folder: 'spam' }], ['Trash', { folder: 'trash' }], ['All mail', { all: '1' }]];
/* One entry per menu item. group = where a thin divider goes; tab = opens that page; filter = opens Mail with that filter; menu = opens a list under the item.
   def = where it is unless the user chose otherwise; old = where it was before the Advanced tab existed (see menuPlace). */
const NAV = [
  { id: 'inbox', label: 'Inbox', group: 'mail', filter: FOLDER_NAV[0][1], def: 'bar' },
  { id: 'archive', label: 'Archive', group: 'mail', filter: FOLDER_NAV[1][1], def: 'more' },
  { id: 'sent', label: 'Sent', group: 'mail', filter: FOLDER_NAV[2][1], def: 'bar' },
  { id: 'drafts', label: 'Drafts', group: 'mail', filter: FOLDER_NAV[3][1], def: 'bar' },
  { id: 'spam', label: 'Spam', group: 'mail', filter: FOLDER_NAV[4][1], def: 'more' },
  { id: 'trash', label: 'Trash', group: 'mail', filter: FOLDER_NAV[5][1], def: 'more' },
  { id: 'all', label: 'All mail', group: 'mail', filter: FOLDER_NAV[6][1], def: 'more' },
  { id: 'urgent', label: 'Urgent', group: 'smart', tab: 'risk', def: 'side', side: 1, help: 'Mail that may need action: scams, security alerts, bills' },
  { id: 'unsorted', label: 'Not sorted', group: 'smart', filter: { unsorted: '1' }, def: 'advanced', old: 'more', help: 'Mail that no rule matched yet' },
  { id: 'linked', label: 'Linked to another profile', group: 'smart', filter: { linked: '1' }, def: 'advanced', old: 'more', help: 'Mail that has to do with two of your profiles' },
  { id: 'categories', label: 'Categories', group: 'smart', menu: 'cat', def: 'side', side: 1, help: 'The sorting categories, in the side bar. Pick which ones show under Settings > Menu' },
  { id: 'addresses', label: 'Addresses', group: 'smart', menu: 'addr', def: 'advanced', old: 'more', help: 'The main address and its aliases. Only shown when the selected profile has more than one address' },
  { id: 'calendar', label: 'Calendar', group: 'tools', tab: 'calendar', def: 'bar', help: 'Your events and reminders' },
  { id: 'profiles', label: 'Import and profiles', group: 'tools', tab: 'profiles', def: 'advanced', old: 'more', help: 'Add a mailbox, choose its export folder, import and sort' },
  { id: 'rules', label: 'Rules', group: 'tools', tab: 'rules', def: 'advanced', old: 'bar', help: 'Your sorting rules, the built-in ones, and a tester' },
  { id: 'reports', label: 'Reports', group: 'tools', tab: 'reports', def: 'advanced', old: 'bar', help: 'Filters to paste into Proton or Gmail, and summaries of your mail' },
  { id: 'links', label: 'Links', group: 'tools', tab: 'links', def: 'advanced', old: 'more', help: 'How your mailboxes are connected with each other' },
  { id: 'tools', label: 'Tools', group: 'tools', tab: 'tools', def: 'advanced', old: 'bar', help: 'Daily digest, bulk clean, backup and restore, self-check' },
];
/* the Advanced tab itself: a page that lists the items placed there. It is not in NAV because it cannot be moved; it goes away when nothing is in it. */
const ADVANCED = { id: 'advanced', label: 'Advanced', group: 'advanced', tab: 'advanced', help: 'Rules, reports, import and the other deeper features' };
const filterKey = f => JSON.stringify(Object.entries(f || {}).filter(([k, v]) => v && k !== 'q').sort(([a], [b]) => (a < b ? -1 : 1)));
async function pickAccount(pid, alias = '') { await api('settings', { body: { profile: pid, alias } }); await refresh(false); }
function openMail(f) { S.mail.filter = f; S.mail.sel = null; return go('mail'); }

/* Where an item is: 'bar', 'more', 'advanced' or 'off' ('side' or 'off' for Urgent and Categories). The saved choice, else the built-in one.
   Menus saved since the Advanced tab exists carry layout 2. One without it that the user had arranged keeps the old built-in places for
   whatever it does not name, so an update never moves anything in it; one that was never changed gets the new standard menu. */
function menuPlace(menu, it, all) {
  const saved = menu?.placement || {}, was = x => x.old || x.def;
  const arranged = menu?.layout !== 2 && (!!menu?.order?.length || all.some(x => saved[x.id] && saved[x.id] !== was(x)));
  const v = menu?.layout === 2 || arranged ? saved[it.id] : null;
  if (it.side) return v === 'off' ? 'off' : 'side';
  return ['bar', 'more', 'advanced', 'off'].includes(v) ? v : arranged ? was(it) : it.def;
}
function navPlace(it) { return menuPlace(S.st?.settings.menu, it, NAV); }
/* Where it is drawn right now: nothing works before the first import, so until there is mail that page is in the bar, not on the Advanced page. */
function navShown(it) { const p = navPlace(it); return it.id === 'profiles' && p === 'advanced' && !sumAcc('total') ? 'bar' : p; }
const catHidden = (c, s) => (S.st?.settings.menu?.hidden_cats || []).includes(s == null ? c : c + ' > ' + s);
function navAll() {
  const order = S.st?.settings.menu?.order || [], rank = id => { const i = order.indexOf(id); return i < 0 ? 1e6 + NAV.findIndex(x => x.id === id) : i; };
  return NAV.slice().sort((a, b) => rank(a.id) - rank(b.id));
}
function navAvailable(it, d) { return it.id !== 'addresses' || !!(curProfile() && d.aliases && d.aliases.length > 1); }

/* a small floating list under a button (More, Categories, Addresses). One at a time; closes on a click elsewhere, Escape, or choosing something. */
const POP = { el: null, anchor: null };
function closePop() {
  if (!POP.el) return;
  POP.el.remove(); document.removeEventListener('mousedown', POP.down, true); document.removeEventListener('keydown', POP.key, true); window.removeEventListener('resize', closePop);
  POP.anchor?.setAttribute('aria-expanded', 'false'); POP.el = POP.anchor = null;
}
function popover(anchor, build, wide) {
  if (POP.anchor === anchor) { closePop(); return; }
  closePop();
  const el = h('div', { class: 'pop' + (wide ? ' wide' : ''), role: 'menu' });
  build(el, closePop);
  document.body.append(el);
  const r = anchor.getBoundingClientRect();
  el.style.top = Math.round(r.bottom + 4) + 'px';
  el.style.maxHeight = Math.max(160, innerHeight - r.bottom - 16) + 'px';
  el.style.left = Math.max(8, Math.min(r.left, innerWidth - el.offsetWidth - 8)) + 'px';
  anchor.setAttribute('aria-expanded', 'true');
  POP.el = el; POP.anchor = anchor;
  POP.down = e => { if (!el.contains(e.target) && !anchor.contains(e.target)) closePop(); };
  POP.key = e => { if (e.key === 'Escape') { e.stopPropagation(); closePop(); anchor.focus(); } };
  document.addEventListener('mousedown', POP.down, true); document.addEventListener('keydown', POP.key, true); window.addEventListener('resize', closePop);
  el.querySelector('button')?.focus({ preventScroll: true });
}
function navData() {
  const a = curProfile();
  return a ? { ...S.st.accounts[a], ...(S.st.scope || {}) } : { total: sumAcc('total'), risk_open: sumAcc('risk_open'), unsorted: sumAcc('unsorted'), categories: mergedCategories(), aliases: [] };
}
/* the lists under Categories and Addresses (categories start closed; a click on the arrow opens its sub-categories) */
function fillCategories(el, close) {
  const d = navData(), open = S.ui.catOpen ||= {};
  const draw = () => {
    el.querySelectorAll('.cat-block').forEach(x => x.remove());
    if (!(d.categories || []).length) el.append(h('div', { class: 'pop-empty cat-block' }, 'No categories yet. Import and sort some mail first.'));
    (d.categories || []).forEach(c => el.append(h('div', { class: 'cat-block' },
      h('div', { class: 'pop-row' },
        h('button', { class: 'pop-caret', 'aria-label': (open[c.category] ? 'Close ' : 'Open ') + c.category, 'aria-expanded': String(!!open[c.category]), onclick: e => { e.stopPropagation(); open[c.category] = !open[c.category]; draw(); } }, open[c.category] ? '▾' : '▸'),
        h('button', { class: 'pop-item grow' + (S.tab === 'mail' && S.mail.filter.category === c.category && !S.mail.filter.sub ? ' on' : ''), onclick: () => { close(); openMail({ category: c.category }); } }, h('span', {}, c.category), h('span', { class: 'n' }, fmt(c.count)))),
      open[c.category] ? c.subs.map(x => h('button', { class: 'pop-item pop-sub' + (S.tab === 'mail' && S.mail.filter.category === c.category && S.mail.filter.sub === x.sub ? ' on' : ''), onclick: () => { close(); openMail({ category: c.category, sub: x.sub }); } }, h('span', {}, x.sub), h('span', { class: 'n' }, fmt(x.count)))) : null)));
  };
  draw();
}
function fillAddresses(el, close) {
  const d = navData();
  (d.aliases || []).forEach(x => el.append(h('button', { class: 'pop-item' + (curAlias() === x.address ? ' on' : ''), onclick: guard(async () => { close(); await pickAccount(curProfile(), x.address); openMail({ all: '1' }); refreshDrafts(); }) },
    h('span', {}, (x.address === d.alias_primary ? '' : '↳ ') + x.address), h('span', { class: 'n' }, fmt(x.count)))));
}

/* the side bar: Urgent and the sorting categories (categories start closed; the arrow opens the sub-categories). Settings > Menu hides any of it. */
function drawSideBar(d, items, fk) {
  const side = $('#side'); if (!side) return;
  const want = items.filter(i => navPlace(i) === 'side');
  side.hidden = !want.length;
  const open = S.ui.catOpen ||= {}, keep = side.scrollTop;
  const on = (c, s) => S.tab === 'mail' && S.mail.filter.category === c && (s == null ? !S.mail.filter.sub : S.mail.filter.sub === s);
  side.innerHTML = '';
  want.forEach(it => {
    if (it.id === 'urgent') {
      side.append(h('button', { class: 'side-item side-urgent' + (S.tab === 'risk' ? ' on' : ''), type: 'button', title: it.help, 'aria-current': S.tab === 'risk' ? 'page' : null, onclick: () => go('risk') },
        h('span', { class: 'lbl' }, 'Urgent'), d.risk_open ? h('span', { class: 'badge' }, d.risk_open > 999 ? '999+' : d.risk_open) : null));
      return;
    }
    side.append(h('div', { class: 'side-title' }, h('span', {}, 'Categories'),
      h('button', { class: 'side-edit', type: 'button', title: 'Choose which categories show here', onclick: () => go('settings', { sub: 'menu' }) }, 'Choose…')));
    const cats = (d.categories || []).filter(c => !catHidden(c.category));
    if (!cats.length) side.append(h('div', { class: 'side-empty' }, (d.categories || []).length ? 'All categories are hidden. Choose which to show under Settings > Menu.' : 'No categories yet. Import and sort some mail first.'));
    cats.forEach(c => {
      const subs = (c.subs || []).filter(x => !catHidden(c.category, x.sub));
      side.append(h('div', { class: 'side-row' },
        subs.length ? h('button', { class: 'side-caret', type: 'button', 'aria-label': (open[c.category] ? 'Close ' : 'Open ') + c.category, 'aria-expanded': String(!!open[c.category]), onclick: () => { open[c.category] = !open[c.category]; drawNav(true); } }, open[c.category] ? '▾' : '▸') : h('span', { class: 'side-caret' }),
        h('button', { class: 'side-item grow' + (on(c.category) ? ' on' : ''), type: 'button', onclick: () => openMail({ category: c.category }) }, h('span', { class: 'lbl' }, c.category), h('span', { class: 'n' }, fmt(c.count)))));
      if (open[c.category]) subs.forEach(x => side.append(h('button', { class: 'side-item side-sub' + (on(c.category, x.sub) ? ' on' : ''), type: 'button', onclick: () => openMail({ category: c.category, sub: x.sub }) }, h('span', { class: 'lbl' }, x.sub), h('span', { class: 'n' }, fmt(x.count)))));
    });
  });
  side.scrollTop = keep;
}

function drawNav(force) {
  const box = $('#nav'); if (!box || !S.st) return;
  const a = curProfile(), d = navData(), fk = filterKey(S.mail.filter);
  const items = navAll().filter(it => navAvailable(it, d) && navShown(it) !== 'off');
  const testEd = S.st.app?.edition === 'test';
  const sig = JSON.stringify([S.tab, fk, a, profs().map(p => [p.id, p.name]), d.total, d.risk_open, d.unsorted, S.draftCount, items.map(i => [i.id, navShown(i)]), testEd, box.clientWidth,
    Object.fromEntries(Object.entries(S.st.accounts).map(([k, v]) => [k, v.aliases?.length])), S.mail.filter.category || '', S.mail.filter.sub || '', curAlias(),
    (d.categories || []).map(c => [c.category, c.count, (c.subs || []).length]), S.st.settings.menu?.hidden_cats || [], S.ui.catOpen || {}]);
  if (!force && box.dataset.sig === sig) return;
  if (POP.el && !force) return;   // a list is open: redraw after it closes (the next refresh), do not pull it away from under the mouse
  box.dataset.sig = sig; closePop();

  drawSideBar(d, items, fk);

  // profile picker (a mailbox's aliases are listed under it)
  const NB = '\u00a0\u00a0\u00a0', opts = [h('option', { value: '' }, 'All profiles')];
  profs().forEach(p => {
    opts.push(h('option', { value: p.id, selected: p.id === a && !curAlias() }, p.name));
    const dd = S.st.accounts[p.id] || {};
    const sel = p.id === a ? curAlias() : '';
    (dd.aliases || []).filter(x => x.address !== dd.alias_primary || x.address === sel).filter((x, i) => i < 12 || x.address === sel).forEach(x => opts.push(h('option', { value: p.id + '\u0001' + x.address, selected: x.address === sel }, `${NB}↳ ${x.address} (${fmt(x.count)})`)));
  });
  const picker = h('select', { class: 'nav-picker', 'aria-label': 'Profile', title: 'Which mailbox to show. Aliases are listed under the mailbox they deliver to.',
    onchange: guard(async e => { const [pid, al] = e.target.value.split('\u0001'); await pickAccount(pid, al || ''); S.mail.sel = null; if (al) S.mail.filter = { all: '1' }; await go(al ? 'mail' : S.tab); refreshDrafts(); }) }, opts);

  const adv = items.filter(i => navShown(i) === 'advanced');
  const isOn = it => it === ADVANCED ? S.tab === 'advanced' || adv.some(isOn) : it.tab ? S.tab === it.tab : it.filter ? S.tab === 'mail' && filterKey(it.filter) === fk : it.menu === 'cat' ? S.tab === 'mail' && !!S.mail.filter.category : false;
  const extra = it => it.id === 'drafts' && S.draftCount ? h('span', { class: 'n' }, S.draftCount) : it.id === 'urgent' && d.risk_open ? h('span', { class: 'badge' }, d.risk_open > 999 ? '999+' : d.risk_open)
    : it.id === 'unsorted' && d.unsorted ? h('span', { class: 'n' }, fmt(d.unsorted)) : it.id === 'all' ? h('span', { class: 'n' }, fmt(d.total)) : null;
  const menuFill = it => it.menu === 'cat' ? fillCategories : fillAddresses;
  const mk = it => h('button', { class: 'nav-btn' + (isOn(it) ? ' on' : ''), type: 'button', title: it.help || null, 'data-id': it.id, 'aria-current': isOn(it) ? 'page' : null, 'aria-haspopup': it.menu ? 'menu' : null, 'aria-expanded': it.menu ? 'false' : null,
    onclick: e => { if (it.menu) popover(e.currentTarget, menuFill(it)); else { closePop(); it.tab ? go(it.tab) : openMail(it.filter); } } },
    it.label, extra(it), it.menu ? h('span', { class: 'car' }, '▾') : null);

  const bar = items.filter(i => navShown(i) === 'bar'), moreIds = items.filter(i => navShown(i) === 'more');
  const wrap = h('div', { class: 'nav-items' });
  let prev = null;
  bar.forEach(it => { const b = mk(it); if (prev && prev.group !== it.group) b.classList.add('gstart'); prev = it; wrap.append(b); });
  const moreBtn = h('button', { class: 'nav-btn nav-more', type: 'button', 'aria-haspopup': 'menu', 'aria-expanded': 'false', title: 'More', hidden: !moreIds.length },
    h('span', { class: 'lbl' }, 'More'), h('span', { class: 'car' }, '▾'));
  wrap.append(moreBtn);
  const advBtn = adv.length ? mk(ADVANCED) : null;
  if (advBtn) { advBtn.classList.add('nav-adv', 'gstart'); wrap.append(advBtn); }
  const settingsBtn = h('button', { class: 'nav-btn nav-settings' + (S.tab === 'settings' ? ' on' : ''), type: 'button', onclick: () => { closePop(); go('settings'); } }, '⚙', h('span', { class: 'txt' }, 'Settings'));
  box.innerHTML = '';
  box.append(picker, h('button', { class: 'primary nav-compose', type: 'button', onclick: () => { closePop(); guard(writeNew)(); } }, '✎', h('span', { class: 'txt' }, 'New message')), wrap, settingsBtn);

  // not enough room: the last items of the bar move under More by themselves, Advanced after all of them
  const spill = [];
  const barEls = () => [...wrap.querySelectorAll('.nav-btn:not(.nav-more):not(.nav-adv)')];
  while (wrap.scrollWidth > wrap.clientWidth + 1 && barEls().length) {
    const last = barEls().pop(), id = last.dataset.id; spill.unshift(items.find(i => i.id === id)); last.remove(); moreBtn.hidden = false;
  }
  const advInMore = !!advBtn && wrap.scrollWidth > wrap.clientWidth + 1;
  if (advInMore) { advBtn.remove(); moreBtn.hidden = false; }
  const inMore = spill.concat(moreIds, advInMore ? [ADVANCED] : []), narrowSide = matchMedia('(max-width:760px)').matches && items.some(i => navPlace(i) === 'side');
  moreBtn.hidden = !inMore.length && !narrowSide;
  moreBtn.classList.toggle('on', inMore.some(isOn));
  moreBtn.onclick = e => popover(e.currentTarget, (el, close) => {
    (matchMedia('(max-width:760px)').matches ? items.filter(i => navPlace(i) === 'side').concat(inMore) : inMore).forEach(it => {
      if (it.menu) {
        const open = S.ui['more:' + it.id], row = h('div', { class: 'more-sec' });
        const head = h('button', { class: 'pop-item', 'aria-expanded': String(!!open), onclick: () => { S.ui['more:' + it.id] = !open; row.replaceWith(rebuild()); } }, h('span', {}, it.label), h('span', { class: 'car' }, open ? '▾' : '▸'));
        const rebuild = () => { const r = h('div', { class: 'more-sec' }); r.append(head); if (S.ui['more:' + it.id]) { const inner = h('div', { class: 'more-inner' }); menuFill(it)(inner, close); r.append(inner); } return r; };
        el.append(rebuild());
      } else el.append(h('button', { class: 'pop-item' + (isOn(it) ? ' on' : ''), onclick: () => { close(); it.tab ? go(it.tab) : openMail(it.filter); } }, h('span', {}, it.label), extra(it)));
    });
    if (testEd) el.append(h('div', { class: 'pop-sep' }), h('button', { class: 'pop-item', onclick: () => { close(); openFakeBetterbird(); } }, h('span', {}, 'Fake Betterbird window (test)')));
  });
}
/* The Advanced page: every item placed there, with a line on what it is for. */
VIEWS.advanced = function () {
  const v = view(), d = navData(), items = navAll().filter(it => navAvailable(it, d) && navShown(it) === 'advanced');
  if (!S.st.settings.menu?.order?.length) items.sort((a, b) => !!b.tab - !!a.tab);   // the pages first, then the mail lists, unless the user chose an order
  v.innerHTML = '';
  v.append(h('div', { class: 'page' }, h('h2', {}, 'Advanced'),
    h('p', { class: 'lead' }, 'The deeper features. If you use one a lot, Settings > Menu can put it in the bar.'),
    items.length ? h('div', { class: 'adv-grid' }, items.map(it => h('button', { class: 'card adv-item', type: 'button', 'aria-haspopup': it.menu ? 'menu' : null, 'aria-expanded': it.menu ? 'false' : null,
      onclick: e => { if (it.menu) popover(e.currentTarget, fillAddresses); else it.tab ? go(it.tab) : openMail(it.filter); } },
      h('span', { class: 'adv-name' }, h('b', {}, it.label), it.id === 'unsorted' && d.unsorted ? h('span', { class: 'n' }, fmt(d.unsorted)) : null), h('span', { class: 'small muted' }, it.help))))
      : h('div', { class: 'empty' }, 'Nothing is placed here. Settings > Menu decides what is.'),
    h('div', { class: 'row', style: 'margin-top:14px' }, h('button', { class: 'small', onclick: () => go('settings', { sub: 'menu' }) }, 'Change the menu…'))));
};
/* Test edition only: the fake Betterbird opens in its own window so it can sit next to this one. */
/* The add-on file goes straight into your Downloads folder and is shown there (a download link does not work in the app's own window). */
async function saveAddon() {
  const r = await api('betterbird/addon/save', { body: {} });
  toast(`Saved ${r.path}. In Betterbird: Tools > Add-ons and Themes > gear > Install Add-on From File, then restart Betterbird.`);
}
async function openFakeBetterbird() {
  const r = await guard(() => api('testlab/window', { body: {} }))();
  if (r) toast(r.opened === 'window' ? 'The fake Betterbird opened in its own window.' : 'The fake Betterbird opened in a browser tab.');
}
let navT = 0;
window.addEventListener('resize', () => { clearTimeout(navT); navT = setTimeout(() => drawNav(true), 120); });
const drawSide = drawNav, drawTabs = drawNav, drawSwitcher = () => drawNav(true);
async function refreshDrafts() {
  try { S.draftCount = (await api('drafts?' + new URLSearchParams({ account: curProfile(), alias: curAlias() }))).drafts.length; } catch (e) { return; }
  drawSide();
}
async function go(tab, opts) {
  closePop(); S.tab = tab; Object.assign(S.ui, opts || {}); history.replaceState(null, '', '#' + tab); drawNav();
  const v = view(); v.className = ['mail', 'risk'].includes(tab) ? 'flush' : ''; v.innerHTML = '';
  await guard(() => VIEWS[tab]())();
}
async function refresh(redraw = true) {
  S.st = await api('state'); $('#lock').hidden = !S.st.security?.pin; drawSide();
  const j = Object.entries(S.st.jobs).find(([k, v]) => v.status === 'running' || v.status === 'stopping');
  const line = $('#jobline');
  const sub = S.st.running ? S.st.jobs[S.st.running] : null;
  line.className = S.st.running ? 'live' : '';
  const n = (S.st.running_all || []).length;
  line.textContent = n > 1 ? `${n} jobs running (${S.st.running_all.join(', ')})` : S.st.running ? `${S.st.running}: ${sub?.message || ''}` : '';
  drawBanner(); drawReminders(); applyScale();
  if (redraw && VIEWS[S.tab + ':live']) VIEWS[S.tab + ':live']();
}
/* The add-on in Betterbird cannot send mail for this app: why, in words, and what to do. */
const verNum = v => String(v || '').split('.').map(x => parseInt(x, 10) || 0);
const verLess = (a, b) => { const x = verNum(a), y = verNum(b); for (let i = 0; i < 4; i++) if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) < (y[i] || 0); return false; };
function addonProblem(bb) {
  const have = bb.addon || '', need = bb.addon_needed || '1.15.0', mine = bb.addon_bundled || need;
  if (have && !verLess(have, need)) return `Betterbird is running add-on ${have}, which this app (version ${S.st.app_version}) does not recognise. Update the app (Settings > Update), or install the add-on that comes with this app (${mine}).`;
  return `Betterbird is running add-on ${have || 'an older version'}; sending needs ${need} or newer. Install the add-on that comes with this app (${mine}), then restart Betterbird.`;
}
/* The link with the add-on, in words: [label, what to do]. */
const LINK_TEXT = {
  linked: ['Linked', 'The add-on in Betterbird is connected.'],
  no_code: ['Not linked', 'The add-on in Betterbird runs but is not linked with this app, so nothing syncs. In Betterbird press the Sync Sorter button, then Link with Email Sorter.'],
  wrong_code: ['Not linked', 'The add-on in Betterbird has another pairing code than this app, so nothing syncs. In Betterbird press the Sync Sorter button, then Link with Email Sorter.'],
  old: ['Not linked', 'The add-on in Betterbird is too old for this app. Save the add-on below, install it in Betterbird and restart Betterbird.'],
  none: ['Not linked', 'Nothing heard from the add-on. Is Betterbird open, and is the add-on installed and switched on there? In Betterbird, press the Sync Sorter button: it says what is wrong.'],
};
function drawLink() {   // Settings > Betterbird, always up to date while it is open
  const box = $('#linkstate'); if (!box) return;
  const [label, text] = LINK_TEXT[S.st.betterbird.link] || LINK_TEXT.none, ok = S.st.betterbird.link === 'linked';
  if (box.dataset.is === label + text) return;
  box.dataset.is = label + text; box.className = 'alert ' + (ok ? 'lv0' : 'lv2'); box.innerHTML = ''; box.append(h('b', { style: 'white-space:nowrap' }, (ok ? '✓ ' : '') + label + '. '), text);
}
const noHttps = bb => `The add-on in Betterbird is an older one that does not use HTTPS, so no mail syncs or is sent. Install the one that comes with this app (${bb.addon_bundled}), then restart Betterbird. Your pairing code stays the same.`;
/* Banner: shown while Betterbird is not running (new mail cannot arrive then). The button opens it, hidden or as set in Settings > App. */
function drawBanner() {
  const b = $('#banner'), a = S.st.app?.betterbird;
  const name = a ? a.name.charAt(0).toUpperCase() + a.name.slice(1) : 'Betterbird';
  const bb = S.st.betterbird || {};
  drawLink();
  if (bb.link_ask) {   // Link with Email Sorter was pressed in the add-on. Drawn once per question, so the buttons do not move under the mouse
    const q = bb.link_ask; if (b.dataset.ask === q.id && !b.hidden) return;
    const say = yes => guard(async () => { delete b.dataset.ask; await api('betterbird/link', { body: { id: q.id, yes } }).finally(() => refresh(false)); toast(yes ? 'Linked. Betterbird connects in a moment.' : 'Not linked.'); });
    b.hidden = false; b.innerHTML = ''; b.dataset.ask = q.id;
    b.append(h('span', {}, h('b', {}, `Link ${name}? `), 'Say yes only if you just pressed Link there and it shows this number: ', h('b', { class: 'mono', style: 'font-size:18px;letter-spacing:2px' }, q.digits.replace(/(...)/, '$1 '))),
      h('span', { class: 'spacer' }), h('button', { class: 'primary', onclick: say(true) }, 'Yes, link'), h('button', { class: 'ghost', onclick: say(false) }, 'No'));
    return;
  }
  delete b.dataset.ask;
  if (['no_code', 'wrong_code'].includes(bb.link) && !S.ui.linkOk) {   // the add-on is there but cannot get in
    b.hidden = false; b.innerHTML = '';
    b.append(h('span', {}, LINK_TEXT[bb.link][1]), h('span', { class: 'spacer' }), h('button', { class: 'ghost', onclick: () => { S.ui.linkOk = true; drawBanner(); } }, 'Not now'));
    return;
  }
  if (bb.no_https && !S.ui.oldAddonOk) {   // an add-on from before HTTPS is turned away: nothing syncs until the new one is installed
    b.hidden = false; b.innerHTML = '';
    b.append(h('span', {}, noHttps(bb)), h('span', { class: 'spacer' }),
      h('button', { class: 'primary', onclick: guard(saveAddon) }, 'Save the add-on to Downloads'),
      h('button', { class: 'ghost', onclick: () => { S.ui.oldAddonOk = true; drawBanner(); } }, 'Not now'));
    return;
  }
  if (bb.connected && !bb.send_ready && !S.ui.oldAddonOk) {   // an older add-on is never handed anything to send
    b.hidden = false; b.innerHTML = '';
    b.append(h('span', {}, addonProblem(bb) + ' Syncing still works.'), h('span', { class: 'spacer' }),
      h('button', { class: 'primary', onclick: guard(saveAddon) }, 'Save the add-on to Downloads'),
      h('button', { class: 'ghost', onclick: () => { S.ui.oldAddonOk = true; drawBanner(); } }, 'Not now'));
    return;
  }
  if (!a || a.running !== false || !a.banner) { b.hidden = true; b.innerHTML = ''; return; }
  b.hidden = false; b.innerHTML = '';
  const fake = S.st.app?.edition === 'test' && !a.found;   // test edition on a computer with no Betterbird: open the fake one
  b.append(h('span', {}, `${fake ? 'The fake Betterbird' : name} is not open, so new mail cannot sync.`), h('span', { class: 'spacer' }),
    fake ? h('button', { class: 'primary', onclick: guard(openFakeBetterbird) }, 'Open the fake Betterbird')
      : h('button', { class: 'primary', onclick: guard(async () => { const r = await api('betterbird/open', { body: {} }); toast(r.message || 'Opening'); }) }, a.hide_mode === 'normal' ? `Open ${name}` : `Open ${name} (hidden)`),
    h('button', { class: 'ghost', title: 'Hide this banner. You can turn it back on in Settings > App.', onclick: guard(async () => { await saveSettings({ betterbird: { banner: false } }, 'Banner off. Settings > App turns it back on.'); }) }, 'Hide banner'));
}
/* Frameless own window (see appwindow.py): the buttons in the title bar call into it. Double-click the bar to maximize. */
function nativeReady() {
  if (!window.pywebview?.api) return;
  document.body.classList.add('native'); $('#winctl').hidden = false;
  $('#wmin').onclick = () => pywebview.api.minimize();
  $('#wmax').onclick = async () => { const m = await pywebview.api.toggle_maximize(); document.body.classList.toggle('maxed', !!m); };
  for (const edge of ['n', 's', 'e', 'w', 'ne', 'nw', 'se', 'sw']) {
    if (document.querySelector('.rz-' + edge)) continue;
    const d = h('div', { class: 'rz rz-' + edge }); d.addEventListener('mousedown', e => { e.preventDefault(); pywebview.api.start_resize(edge); }); document.body.append(d);
  }
  $('#wclose').onclick = () => pywebview.api.close();
  $('#top').addEventListener('dblclick', e => { if (e.target.closest('button,select,input,nav')) return; $('#wmax').click(); });
}
addEventListener('pywebviewready', nativeReady); nativeReady();
/* Interface size. Auto follows the window width (smaller window or screen: a little smaller; big monitor: larger); Settings > App can fix it.
   Windows' own display scaling (125%, 150%...) is already applied by the browser; this works on top of it. */
function applyScale() {
  if (NO_ALIVE) return;   // the fake Betterbird window is not the app's window: no zoom, no heartbeat
  const pref = +(S.st?.settings?.window?.ui_scale || 0);
  let z = pref ? pref / 100 : Math.min(1.3, Math.max(0.85, 1 + (innerWidth - 1500) / 2500));
  if (!pref && innerHeight < 720) z = Math.min(z, Math.max(0.8, innerHeight / 760));
  const cur = document.documentElement.style.zoom;
  if (String(+z.toFixed(3)) !== cur) document.documentElement.style.zoom = +z.toFixed(3);
}
addEventListener('resize', applyScale); applyScale();
/* Tells the app this window is still open. When the window closes the app stops (Settings > App can turn that off). */
const alive = () => fetch('/api/app/alive', { cache: 'no-store' }).catch(() => {});
if (!NO_ALIVE) {
  alive(); setInterval(alive, 5000);
  addEventListener('pagehide', () => { try { fetch('/api/app/alive?closing=1', { keepalive: true }); } catch (e) {} });
}
/* The browser shows sandboxed mail in a process of its own, and ends that process with the last such frame. One empty frame that always stays
   keeps it running; without it every opened message starts a new process, which is slow on Windows. The sandbox is the same as the reader's. */
if (!NO_ALIVE) { const f = h('iframe', { id: 'framekeeper', hidden: true, sandbox: 'allow-popups allow-popups-to-escape-sandbox', 'aria-hidden': 'true', tabindex: '-1' }); f.srcdoc = '<!doctype html>'; document.body.append(f); }
let lastRunning = null;
async function poll() {
  try {
    const was = lastRunning; await refresh();
    lastRunning = S.st.running;
    if (was && !lastRunning) { toast('Finished'); if (VIEWS[S.tab + ':done']) VIEWS[S.tab + ':done'](); else if (S.tab === 'profiles') VIEWS.profiles(); }
  } catch (e) { $('#jobline').textContent = 'Lost contact with the app'; }
  setTimeout(poll, S.st?.running ? 900 : 4000);
}
/* The app tells this window when data changed (mail arrived, a sync or job finished, something was edited), so numbers and lists
   redraw at once without a page reload. One request is held open (api/events) and answered the moment something changes. */
let evGen = null, evTimer = null;
const REDRAW_TABS = ['advanced', 'profiles', 'reports', 'links'];
async function onDataChanged() {
  await refresh(false); refreshDrafts();
  if ($('#modal-root').childElementCount) return;                      // never redraw under an open dialog
  const f = VIEWS[S.tab + ':update'];
  if (f) return guard(f)();
  const typing = document.activeElement && /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName) && view().contains(document.activeElement);
  if (REDRAW_TABS.includes(S.tab) && !typing && !view().querySelector('.reader iframe')) {
    const top = view().scrollTop; await guard(() => VIEWS[S.tab]())(); view().scrollTop = top;
  }
}
async function eventLoop() {
  while (true) {
    try {
      const r = await api('events' + (evGen === null ? '' : '?since=' + evGen));
      const was = evGen; evGen = r.gen;
      if (was !== null && r.changed) { clearTimeout(evTimer); evTimer = setTimeout(() => onDataChanged().catch(() => {}), 600); }
    } catch (e) { await new Promise(res => setTimeout(res, 4000)); }
  }
}
/* ---------- sign-in: launch link, PIN, first-run PIN offer ---------- */
function gateScreen(...kids) {
  const g = $('#gate') || document.body.appendChild(h('div', { id: 'gate' }));
  g.innerHTML = ''; g.append(h('div', { class: 'gatebox' }, h('div', { class: 'brand' }, h('img', { class: 'mark', src: 'icon.svg', alt: '' }), 'Email Sorter'), ...kids));
  return g;
}
const gateClose = () => $('#gate')?.remove();
const noCache = { 'X-Requested-With': 'sorter', 'Content-Type': 'application/json' };
async function gateCall(path, body) {
  const r = await fetch('/api/' + path, { method: 'POST', headers: noCache, body: JSON.stringify(body || {}) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || r.statusText);
  return d;
}
function pinScreen(st) {
  return new Promise(resolve => {
    const pin = h('input', { type: 'password', autocomplete: 'current-password', placeholder: 'PIN', autofocus: true }), msg = h('div', { class: 'small err' });
    const go = async () => {
      msg.textContent = '';
      try { await gateCall('auth/unlock', { pin: pin.value }); gateClose(); resolve(); }
      catch (e) { msg.textContent = e.message; pin.value = ''; pin.focus(); }
    };
    pin.addEventListener('keydown', e => { if (e.key === 'Enter') go(); });
    gateScreen(h('p', { class: 'muted' }, st.locked ? 'The app is locked. Enter your PIN to open your mail.' : 'Enter your PIN to open your mail.'), st.lost && h('p', { class: 'err' }, st.lost), pin, msg,
      h('button', { class: 'primary', onclick: go }, 'Unlock'));
    pin.focus();
  });
}
function setupScreen() {
  return new Promise(resolve => {
    const a = h('input', { type: 'password', autocomplete: 'new-password', placeholder: 'New PIN (6+ characters)' }), b = h('input', { type: 'password', autocomplete: 'new-password', placeholder: 'Repeat the PIN' });
    const msg = h('div', { class: 'small err' }), go = h('button', { class: 'primary' }, 'Set PIN and encrypt my data');
    go.onclick = async () => {
      msg.textContent = '';
      if (a.value !== b.value) { msg.textContent = 'The two PINs differ.'; return; }
      go.disabled = true; go.textContent = 'Encrypting… (can take a minute for a big mailbox)';
      try { await gateCall('auth/setup', { pin: a.value }); gateClose(); resolve(); }
      catch (e) { msg.textContent = e.message; go.disabled = false; go.textContent = 'Set PIN and encrypt my data'; }
    };
    gateScreen(h('h2', {}, 'Protect your mail with a PIN?'),
      h('p', { class: 'muted' }, 'Your database, settings, rules, reports and Betterbird mail are encrypted on disk (AES-256), and the app asks for the PIN to open. Your export folders are never touched.'),
      h('p', { class: 'small muted' }, 'A longer passphrase is much stronger than a short number: someone who copies the files can try PINs offline, only the length stops them. There is no recovery: if you forget the PIN you have to delete the data folder and import again.'),
      a, b, msg, go, h('button', { class: 'ghost', onclick: async () => { await gateCall('auth/skip'); gateClose(); resolve(); } }, 'Not now (you can turn it on in Settings > Security)'));
  });
}
async function gate() {
  const k = new URLSearchParams(location.search).get('k');
  if (k) {
    await fetch('/api/auth/launch', { method: 'POST', headers: { ...noCache, 'X-Launch-Key': k }, body: '{}' }).catch(() => {});
    history.replaceState(null, '', location.pathname + location.hash);
  }
  let st = await (await fetch('/api/auth/status')).json();
  if (!st.authed) {
    if (st.pin) await pinScreen(st);
    else { gateScreen(h('h2', {}, 'Open the app from its own link'), h('p', { class: 'muted' }, 'Use the address printed in the window that started Email Sorter (it ends in ?k=…). It changes every time the app starts, so other programs on this computer cannot open your mail.')); return new Promise(() => {}); }
    st = await (await fetch('/api/auth/status')).json();
  }
  if (st.security?.offer) await setupScreen();
}

async function boot() {
  await gate();
  $('#lock').onclick = guard(async () => { await api('auth/lock', { body: {} }); location.reload(); });
  $('#quit').onclick = () => modal('Quit Email Sorter?', 'The app stops. Your data and settings are saved, and your export folders were not changed.',
    [{ label: 'Cancel' }, { label: 'Quit', cls: 'primary', run: async () => { await api('quit', { body: {} }).catch(() => {}); document.body.innerHTML = '<div class="empty">Email Sorter has stopped. You can close this tab.</div>'; } }]);
  try {
    S.themes = await api('themes'); await refresh(false); applyTheme(S.st.settings.theme);
    $('#lock').hidden = !S.st.security?.pin;
    $('#gsearchform').onsubmit = e => { e.preventDefault(); const q = $('#gsearch').value.trim(); openMail(q ? { q, all: '1' } : { folder: 'inbox' }); };
    refreshDrafts();
    // mail first: it opens on the inbox once there is mail, and on the import page for a brand new install
    const start = location.hash.slice(1); await go(VIEWS[start] ? start : profs().length && sumAcc('total') > 0 ? 'mail' : 'profiles'); poll(); eventLoop();
  } catch (e) { view().append(h('div', { class: 'empty' }, 'Could not start: ' + e.message)); }
}

/* shared: category <input> with suggestions */
function catInputs(cur = {}, account) {
  const cats = (S.st.accounts[account] ? S.st.accounts[account].categories : mergedCategories());
  const dl = h('datalist', { id: 'cats' + Math.random().toString(36).slice(2, 6) }, cats.map(c => h('option', { value: c.category })));
  const cat = h('input', { type: 'text', list: dl.id, value: cur.category || '', placeholder: 'Category' });
  const sub = h('input', { type: 'text', value: cur.sub || '', placeholder: 'Subcategory (optional)' });
  const names = ['Finance', 'Bills', 'Shopping', 'Travel', 'Work', 'Social', 'Newsletters', 'Health', 'Government', 'Education', 'Dev', 'Media & Entertainment', 'Personal'];
  names.filter(n => !cats.some(c => c.category === n)).forEach(n => dl.append(h('option', { value: n })));
  return { el: h('div', { class: 'row', style: 'flex-wrap:nowrap' }, dl, cat, sub), cat, sub };
}

/* categories merged over all profiles (for the "All profiles" view) */
function mergedCategories(only) {
  const tree = {};
  Object.entries(S.st.accounts).filter(([id]) => !only || id === only).forEach(([, a]) => a.categories.forEach(c => {
    const t = tree[c.category] ||= { category: c.category, count: 0, subs: {} };
    t.count += c.count; c.subs.forEach(x => t.subs[x.sub] = (t.subs[x.sub] || 0) + x.count);
  }));
  return Object.values(tree).map(t => ({ category: t.category, count: t.count, subs: Object.entries(t.subs).map(([sub, count]) => ({ sub, count })).sort((a, b) => b.count - a.count) })).sort((a, b) => b.count - a.count);
}
const sumAcc = (key, only) => Object.entries(S.st.accounts).filter(([id]) => !only || id === only).reduce((n, [, a]) => n + (a[key] || 0), 0);
