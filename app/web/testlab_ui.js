/* The fake Betterbird window (test edition only). It is a separate window so it can sit next to Email Sorter.
   It looks like a mail program and runs the REAL Betterbird add-on, unchanged, against a made-up mailbox (see testlab_worker.js).
   Nothing here talks to a mail server. "Sending" only puts a message in the fake Sent folder. */
const BB = { worker: null, st: null, acct: 0, folder: 0, rows: [], sel: null, filter: '', log: [], size: 1000, dock: true, wins: new Map(), rid: 1, rpcs: new Map(), cfg: null, z: 10, listSig: '' };
const tm = t => new Date(t).toLocaleTimeString();
const dt = ts => { const d = new Date(ts), n = new Date(); return d.toDateString() === n.toDateString() ? d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }) : d.toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' }); };
const fromName = s => String(s || '').replace(/<[^>]*>/g, '').replace(/"/g, '').trim() || String(s || '');

function addLog(line) { BB.log.push(line); if (BB.log.length > 400) BB.log.shift(); drawDock(); }
function rpc(msg) { return new Promise(ok => { const rid = BB.rid++; BB.rpcs.set(rid, ok); BB.worker.postMessage({ ...msg, rid }); }); }

/* ---------- starting and stopping the fake program ---------- */
async function bbStart(reset) {
  BB.cfg = BB.cfg || await api('testlab/config');
  if (!BB.cfg.auto_create) throw new Error('Turn on "Create a profile for new Betterbird accounts" in Email Sorter (Settings > Betterbird) first, so the fake accounts get profiles.');
  if (BB.worker) BB.worker.terminate();
  if (reset) BB.log = [];
  closeAllWrites();
  const w = new Worker('testlab_worker.js');
  w.onmessage = e => {
    const m = e.data;
    if (m.type === 'log') addLog(m.line);
    else if (m.type === 'state') { BB.st = m.state; drawAll(); }
    else if (m.type === 'rpc') { const f = BB.rpcs.get(m.id); BB.rpcs.delete(m.id); f && f(m.result); }
    else if (m.type === 'compose') onCompose(m);
  };
  w.onerror = e => addLog({ at: Date.now(), text: 'The fake Betterbird crashed: ' + (e.message || 'unknown error'), level: 'bad' });
  BB.worker = w; BB.st = null; BB.sel = null; BB.rows = []; BB.listSig = '';
  const stt = await api('state');
  w.postMessage({ cmd: 'start', token: BB.cfg.token, size: BB.size, reset: !!reset, version: stt.app_version });
  document.getElementById('bb-closed')?.remove();
  drawAll();
}
function bbClose() {
  if (BB.worker) BB.worker.terminate();
  BB.worker = null; BB.st = null; BB.rows = []; BB.sel = null; closeAllWrites();
  addLog({ at: Date.now(), text: 'fake Betterbird closed', level: '' });
  drawAll();
}
async function bbArrive(n, whileClosed) {
  if (whileClosed) {
    bbClose();
    await api('testlab/new', { body: { count: n, silent: true } });
    addLog({ at: Date.now(), text: `${n} new message(s) arrived while Betterbird was closed. Opening it again...`, level: '' });
    return bbStart(false);
  }
  const r = await api('testlab/new', { body: { count: n } });
  BB.worker.postMessage({ cmd: 'arrive', messages: r.messages });
}
const live = () => { if (!BB.worker) throw new Error('Open Betterbird first.'); return true; };

/* ---------- drawing ---------- */
/* redraw a part only when what it shows changed (keeps scroll position and the text you are typing) */
function once(id, sig, fn) {
  const b = document.getElementById(id), k = JSON.stringify(sig);
  if (b.dataset.sig === k) return;
  b.dataset.sig = k; const top = b.scrollTop; fn(b); b.scrollTop = top;
}
function drawAll() { drawTools(); drawFolders(); drawList(); drawPreview(); drawDock(); drawStatus(); drawClosed(); }

function drawClosed() {
  const old = document.getElementById('bb-closed');
  if (BB.worker) { old?.remove(); return; }
  if (old) return;
  document.body.append(h('div', { id: 'bb-closed' }, h('div', {}, 'Betterbird is closed.'),
    h('div', { class: 'row' }, h('button', { class: 'primary', onclick: guard(() => bbStart(false)) }, 'Open Betterbird (same mailbox)'), h('button', { onclick: guard(() => bbStart(true)) }, 'Open with a new made-up mailbox'))));
}

function drawTools() {
  once('bb-tools', [!!BB.worker, BB.st && BB.st.badge, BB.dock], drawToolsNow);
}
function drawToolsNow(box) {
  box.innerHTML = '';
  const b = (label, fn, o = {}) => h('button', { class: o.on ? 'on' : '', title: o.title || null, disabled: !BB.worker && !o.always, onclick: guard(async () => { await fn(); }) }, label);
  const badge = BB.st && BB.st.badge;
  box.append(
    b('⟳ Get Messages', async () => { live(); addLog({ at: Date.now(), text: 'Get Messages: there is no real mail server, so nothing new came in. Use the test panel to make mail arrive.', level: '' }); toast('No new mail on the fake server'); }),
    b('✎ Write', async () => { live(); BB.worker.postMessage({ cmd: 'write', kind: 'new', acct: BB.acct }); }),
    h('span', { class: 'sep' }),
    b('↩ Reply', async () => reply('reply')), b('↩↩ Reply All', async () => reply('reply')), b('➡ Forward', async () => reply('forward')),
    h('span', { style: 'flex:1' }),
    h('input', { type: 'search', placeholder: 'Filter these messages', 'aria-label': 'Filter these messages', value: BB.filter, oninput: e => { BB.filter = e.target.value; drawList(); } }),
    h('span', { class: 'sep' }),
    h('button', { class: 'addon', disabled: !BB.worker, title: 'The Email Sorter add-on button: sync now', onclick: guard(async () => { live(); BB.worker.postMessage({ cmd: 'syncNow' }); }) }, '⇄ Sync Sorter', badge ? h('span', { class: 'bd' }, badge) : null),
    b('🧪 Test panel', async () => { BB.dock = !BB.dock; drawDock(); }, { on: BB.dock, always: true, title: 'Controls to make mail arrive, close and reopen Betterbird and so on' }));
}
async function reply(kind) {
  live(); if (BB.sel == null) throw new Error('Pick a message first.');
  BB.worker.postMessage({ cmd: 'write', kind, id: BB.sel });
}

function drawFolders() {
  once('bb-folders', [!!BB.worker, BB.st && BB.st.counts, BB.acct, BB.folder], drawFoldersNow);
}
function drawFoldersNow(box) {
  box.innerHTML = '';
  if (!BB.st) { box.append(h('div', { class: 'acc' }, BB.worker ? 'Starting...' : '')); return; }
  BB.st.counts.forEach((a, ai) => {
    box.append(h('div', { class: 'acc' }, a.name, h('small', {}, a.email)));
    a.folders.forEach((f, fi) => box.append(h('div', { class: 'fo' + (BB.acct === ai && BB.folder === fi ? ' on' : '') + (f.unread ? ' un' : ''), role: 'button', tabindex: '0',
      onclick: () => { BB.acct = ai; BB.folder = fi; BB.sel = null; BB.listSig = ''; drawAll(); },
      onkeydown: e => { if (e.key === 'Enter') { BB.acct = ai; BB.folder = fi; BB.sel = null; BB.listSig = ''; drawAll(); } } },
      h('span', {}, f.name), f.unread ? h('span', { class: 'c' }, '(' + f.unread + ')') : null)));
  });
}

async function loadList() {
  if (!BB.worker || !BB.st) return;
  const sig = JSON.stringify([BB.acct, BB.folder, BB.st.counts[BB.acct]?.folders[BB.folder]?.n]);
  if (sig === BB.listSig) return;
  BB.listSig = sig;
  BB.rows = await rpc({ cmd: 'list', a: BB.acct, f: BB.folder, limit: 400 });
  drawList(true);
}
function drawList(fromLoad) {
  if (!fromLoad) loadList();
  once('bb-list', [!!BB.worker, BB.rows, BB.sel, BB.filter, BB.st && BB.st.counts[BB.acct]?.folders[BB.folder]?.n], drawListNow);
}
function drawListNow(box) {
  const q = BB.filter.trim().toLowerCase();
  const rows = BB.rows.filter(r => !q || (r.subject + ' ' + r.from).toLowerCase().includes(q));
  const f = BB.st?.counts[BB.acct]?.folders[BB.folder];
  box.innerHTML = '';
  if (!BB.worker) return;
  if (!rows.length) { box.append(h('div', { class: 'none' }, f && !f.n ? 'This folder is empty.' : 'No messages match.')); return; }
  const t = h('table', {}, h('tr', {}, h('th', {}, 'Subject'), h('th', { style: 'width:34%' }, 'Correspondent'), h('th', { style: 'width:112px' }, 'Date')));
  rows.forEach(r => t.append(h('tr', { class: 'mrow' + (r.read ? '' : ' un') + (BB.sel === r.id ? ' on' : ''), tabindex: '0', onclick: () => select(r), onkeydown: e => { if (e.key === 'Enter') select(r); } },
    h('td', { title: r.subject }, r.subject || '(no subject)'), h('td', { title: r.from }, fromName(r.from)), h('td', {}, dt(r.ts)))));
  box.append(t);
  if (f && f.n > BB.rows.length) box.append(h('div', { class: 'cap' }, `Showing the newest ${BB.rows.length} of ${f.n} messages.`));
}

async function select(r) {
  BB.sel = r.id; BB.cur = null;
  if (!r.read) { r.read = true; BB.worker.postMessage({ cmd: 'markRead', id: r.id }); }
  drawList(true); drawPreview();
  try { BB.cur = { r, p: await api('testlab/preview?i=' + r.i) }; } catch (e) { BB.cur = { r, err: e.message }; }
  if (BB.sel === r.id) drawPreview();
}
function drawPreview() {
  once('bb-preview', [!!BB.worker, BB.sel, BB.cur && BB.cur.r.id, !!(BB.cur && BB.cur.p), BB.cur && BB.cur.err], drawPreviewNow);
}
function drawPreviewNow(box) {
  box.innerHTML = '';
  if (!BB.worker) return;
  const c = BB.cur;
  if (BB.sel == null || !c || c.r.id !== BB.sel) { box.append(h('div', { class: 'empty' }, BB.sel == null ? 'Select a message to read it.' : 'Loading...')); return; }
  if (c.err) { box.append(h('div', { class: 'empty' }, c.err)); return; }
  const p = c.p;
  box.append(h('div', { class: 'mh' }, h('h2', {}, p.subject || '(no subject)'),
    h('div', { class: 'l' }, h('b', {}, 'From'), p.from), h('div', { class: 'l' }, h('b', {}, 'To'), p.to), h('div', { class: 'l' }, h('b', {}, 'Date'), p.date),
    h('div', { class: 'acts' }, h('button', { onclick: guard(() => reply('reply')) }, '↩ Reply'), h('button', { onclick: guard(() => reply('forward')) }, '➡ Forward'))),
    h('div', { class: 'body' }, p.text || '(no text)'));
}

function drawStatus() {
  const box = document.getElementById('bb-status'); box.innerHTML = '';
  const st = BB.st, s = st && st.status;
  const dotc = !st ? '' : s && /fail|error|not paired|cannot|could not|refused/i.test(s.text) ? 'bad' : s ? 'ok' : '';
  const unread = st ? st.counts.reduce((n, a) => n + a.folders.reduce((m, f) => m + f.unread, 0), 0) : 0;
  box.append(h('span', {}, h('span', { class: 'dot ' + dotc }), 'Email Sorter add-on: ' + (!BB.worker ? 'Betterbird is closed' : s ? s.text : 'starting...')), h('span', {}, st ? `Unread: ${fmt(unread)}    Total: ${fmt(st.total)}` : ''));
}

function drawDock() {
  const box = document.getElementById('bb-dock'); box.hidden = !BB.dock;
  if (!BB.dock) return;
  const st = BB.st;
  // keep the log's scroll position and any open dropdown: only rebuild the controls once, then update the text parts
  if (!box.dataset.built) {
    box.dataset.built = '1';
    const btn = (label, fn, cls) => h('button', { class: cls || '', onclick: guard(async () => { await fn(); }) }, label);
    box.append(
      h('div', { class: 'r' }, h('b', {}, 'Test panel'), h('span', { style: 'color:#666' }, 'These controls are not part of Betterbird. They make things happen so you can watch the add-on and Email Sorter react.')),
      h('div', { class: 'r' }, h('label', {}, 'Mailbox size '), h('select', { onchange: e => { BB.size = +e.target.value; } }, [200, 1000, 5000, 16000].map(n => h('option', { value: n, selected: n === BB.size }, fmt(n) + ' emails'))),
        btn('New made-up mailbox', () => bbStart(true), 'primary'), btn('Close Betterbird', async () => bbClose()), btn('Open again (same mailbox)', () => bbStart(false))),
      h('div', { class: 'r' },
        btn('Sync now', async () => { live(); BB.worker.postMessage({ cmd: 'syncNow' }); }), btn('Check pairing', async () => { live(); BB.worker.postMessage({ cmd: 'test' }); }),
        btn('1 new email arrives', async () => { live(); await bbArrive(1); }), btn('10 new emails arrive', async () => { live(); await bbArrive(10); }),
        btn('Close it, 10 arrive, open it again', async () => { live(); await bbArrive(10, true); })),
      h('div', { class: 'add small', id: 'bb-addon' }), h('div', { class: 'small', id: 'bb-sent' }),
      h('pre', { id: 'bb-log' }));
  }
  const add = document.getElementById('bb-addon');
  add.textContent = !BB.worker ? 'Betterbird is closed.' : !st ? 'Starting...' : `Add-on says: ${st.status ? st.status.text : 'nothing yet'}. Paired code present: ${st.hasToken ? 'yes' : 'no'}. Fully synced once: ${st.fullSync ? 'yes (new mail is now pushed as it arrives)' : 'not yet'}. Busy: ${st.syncing ? 'syncing' : 'idle'}. Betterbird events heard: ${st.diag ? st.diag.events : 0}.`;
  const sent = document.getElementById('bb-sent'); sent.innerHTML = '';
  if (st && st.sent.length) sent.append(h('b', {}, 'Fake Sent folder (nothing really left this computer): '), h('ul', { style: 'margin:2px 0 0;padding-left:18px' }, st.sent.slice(-6).map(x => h('li', {},
    `${tm(x.at)} from ${x.from || '?'} to ${x.to}${x.cc ? ' (cc ' + x.cc + ')' : ''}${x.bcc ? ' (bcc ' + x.bcc + ')' : ''}: ${x.subject}${(x.files || []).length ? ' [' + x.files.map(f => f.name + ', ' + f.size + ' bytes').join('; ') + ']' : ''} - "${x.text}"`))));
  const lg = document.getElementById('bb-log'), atEnd = lg.scrollTop + lg.clientHeight >= lg.scrollHeight - 30;
  lg.textContent = BB.log.slice(-120).map(l => `${tm(l.at)}  ${l.text}`).join('\n'); if (atEnd) lg.scrollTop = lg.scrollHeight;
}

/* ---------- Write windows (a compose window the add-on or you opened) ---------- */
function closeAllWrites() { BB.wins.forEach(w => w.el.remove()); BB.wins.clear(); }
function onCompose(m) {
  const t = m.tab;
  if (m.op === 'close') { const w = BB.wins.get(t.id); if (w) { w.el.remove(); BB.wins.delete(t.id); } if (m.sent) { toast('Message sent (fake). It is in the fake Sent folder.'); BB.listSig = ''; drawList(); } return; }
  if (m.op === 'theme' || m.op === 'size') {   // the add-on gives the window the app's colours and size
    const w = BB.wins.get(t.id); if (!w) return;
    if (m.op === 'size') { w.el.style.width = Math.min(m.rect.width, innerWidth - 80) + 'px'; w.el.style.height = Math.min(m.rect.height, innerHeight - 60) + 'px'; }
    else { w.el.style.background = m.theme.toolbar; w.el.style.color = m.theme.toolbar_text; w.el.querySelector('.tt').style.background = m.theme.frame; w.el.querySelectorAll('input').forEach(x => { x.style.background = m.theme.toolbar_field; x.style.color = m.theme.toolbar_field_text; }); }
    return;
  }
  let w = BB.wins.get(t.id);
  if (!w) w = openWrite(t);
  const set = (k, v) => { if (w.f[k].value !== v && document.activeElement !== w.f[k]) w.f[k].value = v; };
  set('to', t.to); set('cc', t.cc); set('bcc', t.bcc); set('subject', t.subject);
  w.title.textContent = 'Write: ' + (t.subject || '(no subject)');
  w.from.textContent = t.from;
  w.files.innerHTML = ''; (t.files || []).forEach(f => w.files.append(h('span', {}, '📎 ' + f.name + ' (' + (f.size > 1e6 ? (f.size / 1e6).toFixed(1) + ' MB' : Math.ceil(f.size / 1e3) + ' KB') + ')')));
  w.files.hidden = !(t.files || []).length;
  if (w.body !== t.body) { w.body = t.body; w.frame.srcdoc = t.body || ''; }
}
function openWrite(t) {
  const n = BB.wins.size, f = {};
  const fld = (k, label) => [h('label', { for: 'w' + t.id + k }, label), (f[k] = h('input', { type: 'text', id: 'w' + t.id + k }))];
  const title = h('span', {}), from = h('span', { style: 'font-weight:400;color:#555;margin-left:10px' });
  const files = h('div', { class: 'at', hidden: true });
  const frame = h('iframe', { sandbox: 'allow-same-origin', title: 'Message text' });
  frame.addEventListener('load', () => { try { frame.contentDocument.designMode = 'on'; } catch (e) { } });
  const el = h('div', { class: 'wwin', role: 'dialog', 'aria-label': 'Write window', style: `left:${60 + n * 28}px;top:${40 + n * 28}px;z-index:${++BB.z}` },
    h('div', { class: 'tt' }, h('span', {}, title, from), h('button', { 'aria-label': 'Close without sending', title: 'Close without sending', onclick: () => discard(t.id) }, '✕')),
    h('div', { class: 'fl' }, ...fld('to', 'To'), ...fld('cc', 'Cc'), ...fld('bcc', 'Bcc'), ...fld('subject', 'Subject')), files, frame,
    h('div', { class: 'ft' }, h('button', { onclick: () => discard(t.id) }, 'Discard'), h('button', { class: 'primary', onclick: guard(async () => {
      let body = null; try { body = frame.contentDocument.documentElement.outerHTML; } catch (e) { }
      BB.worker.postMessage({ cmd: 'composeSend', tab: t.id, to: f.to.value, cc: f.cc.value, bcc: f.bcc.value, subject: f.subject.value, body });
    }) }, 'Send')));
  // drag by the title bar
  const bar = el.querySelector('.tt');
  bar.addEventListener('pointerdown', e => {
    if (e.target.closest('button')) return;
    el.style.zIndex = ++BB.z;
    const dx = e.clientX - el.offsetLeft, dy = e.clientY - el.offsetTop;
    const move = ev => { el.style.left = Math.max(0, Math.min(innerWidth - 80, ev.clientX - dx)) + 'px'; el.style.top = Math.max(0, Math.min(innerHeight - 40, ev.clientY - dy)) + 'px'; };
    const up = () => { removeEventListener('pointermove', move); removeEventListener('pointerup', up); };
    addEventListener('pointermove', move); addEventListener('pointerup', up);
  });
  el.addEventListener('pointerdown', () => { el.style.zIndex = ++BB.z; });
  document.getElementById('bb-windows').append(el);
  const w = { el, f, title, from, files, frame, body: null };
  BB.wins.set(t.id, w);
  return w;
}
function discard(id) { BB.worker && BB.worker.postMessage({ cmd: 'composeDiscard', tab: id }); const w = BB.wins.get(id); if (w) { w.el.remove(); BB.wins.delete(id); } }

/* ---------- start ---------- */
(async function main() {
  await gate();   // signs this window in with the one-time link the app gave it
  const stt = await api('state');
  if (stt.app?.edition !== 'test') { document.body.append(h('div', { class: 'empty', style: 'padding:40px' }, 'The fake Betterbird is only in the test edition.')); return; }
  const go = async () => { try { await bbStart(false); } catch (e) { toast(e.message, true); drawAll(); } };
  if (navigator.locks) {
    // only one fake Betterbird at a time (like the real one): a second window just tells you so
    navigator.locks.request('fake-betterbird', { ifAvailable: true }, async lock => {
      if (!lock) { document.body.innerHTML = ''; document.body.append(h('div', { style: 'padding:40px;font-size:15px' }, 'The fake Betterbird is already open in another window. Close this one.')); return; }
      await go(); await new Promise(() => { });
    });
  } else await go();
  drawAll();
})();
