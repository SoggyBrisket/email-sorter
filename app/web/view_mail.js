/* Mail tab: a small email client that works with the filters, plus the "make a rule" dialog. */
const PAGE = 60;

/* After you move one email by hand: offer a rule for the rest of that sender, and say how many emails it would touch.
   Nothing is saved until you press Make rule and confirm in the next window. */
async function suggestRule(m, chosen, onSaved) {
  const addr = (m.from_addr || '').toLowerCase(), k = m.group_key || addr;
  if (!k) return;
  const match = k.includes('@') ? { from_contains: [addr] } : { domain_is: [k] };
  let p; try { p = await api('rules/preview', { body: { rule: { match, category: chosen.category, subcategory: chosen.sub || 'General' }, account: m.account } }); } catch (e) { return; }
  const others = Math.max(0, p.matches - 1);
  if (!others) return;
  modal('Do the same for similar emails?', h('div', { class: 'col' },
    h('div', {}, `A rule for `, h('b', {}, k), ` would file `, h('b', {}, String(others)), ` other email(s) under `, h('b', {}, chosen.sub && chosen.sub !== 'General' ? chosen.category + ' / ' + chosen.sub : chosen.category), `.`),
    h('div', { class: 'small muted' }, `${p.would_change} of all matches would change category. Nothing changes until you save the rule in the next window.`),
    p.samples.length ? h('ul', {}, p.samples.slice(0, 4).map(x => h('li', {}, `${x.from} - ${x.subject || '(no subject)'}`))) : null),
    [{ label: 'No thanks' }, { label: 'Make rule…', cls: 'primary', run: () => { setTimeout(() => ruleModal({ account: m.account, email: m, prefillCat: chosen, title: 'Make a rule from this move', onSaved }), 0); } }]);
}

/* ---------- rule dialog (used from Mail, Rules, Gmail labels) ---------- */
const COND_ROWS = [
  ['domain_is', 'Sender domain', 'example.com', 'Also matches subdomains like mail.example.com'],
  ['from_contains', 'Sender address contains', 'name@example.com', ''],
  ['subject_contains', 'Subject contains', 'invoice | receipt', 'Separate several with |'],
  ['list_id_contains', 'Mailing list ID contains', 'news.example.com', ''],
  ['labels_any', 'Has label (Gmail)', 'Receipts', 'Separate several with |'],
  ['body_contains', 'Preview text contains', 'unsubscribe', 'First ~800 characters of the body'],
];
function ruleModal({ account, rule, email, prefill, prefillCat, title, onSaved }) {
  const base = rule || {};
  const match0 = { ...(base.match || {}), ...(prefill || {}) };
  if (email && !rule) {
    const addr = (email.from_addr || '').toLowerCase();
    const k = email.group_key || addr;
    if (k.includes('@')) match0.from_contains = [addr]; else match0.domain_is = [k];
  }
  const rows = COND_ROWS.map(([key, label, ph, tip]) => {
    const v = match0[key]; const val = Array.isArray(v) ? v.join(' | ') : (v || '');
    const on = h('input', { type: 'checkbox', checked: !!val });
    const inp = h('input', { type: 'text', value: val, placeholder: ph, title: tip });
    inp.addEventListener('input', () => { on.checked = !!inp.value.trim(); changed(); });
    on.addEventListener('change', changed);
    return { key, on, inp, el: h('div', { class: 'cond' }, on, h('span', {}, label), inp) };
  });
  const adv = h('textarea', { rows: 6, style: 'display:none' }); let advDirty = false;
  adv.addEventListener('input', () => { advDirty = true; changed(); });
  const cats = catInputs({ category: base.category, sub: base.subcategory }, account);
  if (email && !rule) { cats.cat.value = email.category && email.source !== 'ai' ? email.category : ''; cats.sub.value = email.category ? email.subcategory : ''; }
  if (prefillCat && !rule) { cats.cat.value = prefillCat.category; cats.sub.value = prefillCat.sub || ''; }
  const name = h('input', { type: 'text', value: base.name || '', placeholder: 'Name (optional)' });
  const scope = h('select', {}, account ? h('option', { value: 'one' }, `${NICE[account]} only`) : null, h('option', { value: 'both' }, 'All profiles'));
  if ((rule && !(rule.accounts || []).length) || !account) scope.value = 'both';
  const prev = h('div', { class: 'preview muted' }, 'Add a condition to see how many emails it would catch.');
  const err = h('div', { class: 'small', style: 'color:var(--bad)' });

  function build() {
    let match = {};
    if (advDirty) { try { match = JSON.parse(adv.value); err.textContent = ''; } catch (e) { err.textContent = 'Advanced JSON: ' + e.message; return null; } }
    else rows.forEach(r => { const t = r.inp.value.trim(); if (r.on.checked && t) match[r.key] = t.includes('|') || ['subject_contains', 'labels_any'].includes(r.key) ? t.split('|').map(x => x.trim()).filter(Boolean) : [t]; });
    if (!advDirty) adv.value = JSON.stringify(match, null, 2);
    const auto = Object.values(match).flat()[0];
    const out = { name: name.value.trim() || (auto ? `${auto} → ${cats.cat.value.trim() || '?'}` : undefined), category: cats.cat.value.trim(), subcategory: cats.sub.value.trim() || 'General', match };
    if (base.exclude) out.exclude = base.exclude;
    if (scope.value === 'one' && account) out.accounts = [account];
    return out;
  }
  const refreshPreview = debounce(async () => {
    const r = build(); if (!r || !Object.keys(r.match).length) { prev.className = 'preview muted'; prev.textContent = 'Add a condition to see how many emails it would catch.'; return; }
    try {
      const p = await api('rules/preview', { body: { rule: { ...r, category: r.category || 'x' }, account: scope.value === 'one' ? account : 'both' } });
      prev.className = 'preview';
      prev.innerHTML = `<b>${fmt(p.matches)}</b> emails match` + (p.matches ? `, <b>${fmt(p.would_change)}</b> would be re-sorted (your manual choices are never changed).` : '. Nothing in your mail matches yet.');
      if (p.samples.length) prev.append(h('ul', {}, p.samples.slice(0, 5).map(s => h('li', {}, `${s.from} - ${s.subject || '(no subject)'}`, s.category ? h('span', { class: 'muted' }, `  (now ${s.category})`) : ''))));
    } catch (e) { prev.className = 'preview'; prev.textContent = e.message; }
  }, 350);
  function changed() { build(); refreshPreview(); }
  [name, cats.cat, cats.sub, scope].forEach(el => el.addEventListener('input', changed));

  const body = h('div', { class: 'col' },
    h('div', { class: 'muted small' }, 'A rule matches when all ticked conditions are true. Your rules run before the built-in ones.'),
    rows.map(r => r.el), h('div', { class: 'grid2' }, h('label', { class: 'field' }, h('span', {}, 'Move to category'), cats.el), h('label', { class: 'field' }, h('span', {}, 'Apply to'), scope)),
    name, h('details', {}, h('summary', { class: 'small muted', style: 'cursor:pointer' }, 'Advanced: edit the match as JSON'), adv), err, prev);
  const save = async close => {
    const r = build(); if (!r) return false;
    const res = rule ? await api('rules/' + encodeURIComponent(rule.id), { method: 'PUT', body: { rule: r, account, apply: true } })
      : await api('rules', { body: { rule: r, account, apply: true } });
    await refresh(false);
    toast(res.applied ? `Saved. ${fmt(res.changed)} emails re-sorted.` : (res.message || 'Saved.'));
    onSaved?.(res);
  };
  modal(title || (rule ? 'Edit rule' : 'New rule'), body, [{ label: 'Cancel' }, { label: 'Save and apply', cls: 'primary', run: save }], true);
  build(); refreshPreview();
}

/* ---------- reply / forward: Betterbird opens or sends it; this app never has your mail password ---------- */
async function postReply(payload, opts = {}) {
  const r = await api(opts.endpoint || 'reply', { body: payload });
  toast(payload.send ? 'Sending through Betterbird…' : 'Sent to Betterbird…');
  const line = h('div', { class: 'small muted' }), box = h('div', { class: 'timeline', style: 'position:fixed;right:14px;bottom:14px;z-index:90;max-width:340px;background:var(--panel,#fff);color:var(--ink,#111);border:1px solid var(--rule,#ccc);border-radius:8px;padding:10px 12px;box-shadow:0 4px 18px #0003' },
    h('div', { class: 'row' }, h('b', {}, payload.send ? 'Sending' : 'Opening in Betterbird'), h('span', { class: 'spacer' }), h('button', { class: 'small ghost', onclick: () => box.remove() }, '✕')), line);
  document.body.append(box);
  const draw = st => { line.innerHTML = ''; (st.events || []).forEach(e => line.append(h('div', {}, `+${e.at}s  ${e.step}`))); if (st.state === 'queued') line.append(h('div', {}, `+${st.elapsed}s  waiting for the add-on…`)); };
  (async () => {
  // Send now: the add-on prepares the message in Betterbird and stops; opts.onReview shows Betterbird's own message and asks you.
  let until = Date.now() + 150000, i = 0, asked = false;
  while (Date.now() < until) {
    await new Promise(res => setTimeout(res, i++ < 10 ? 500 : 1500));
    const st = await api('reply/status?id=' + encodeURIComponent(r.id)).catch(() => null); if (!st) return;
    if (box.isConnected) draw(st);
    if (st.state === 'review' && !st.decision && !asked) { asked = true; try { await opts.onReview?.(r.id, st); } catch (e) { toast(e.message, true); } until = Date.now() + 120000; continue; }
    if (st.state === 'review') { until = Math.max(until, Date.now() + 60000); continue; }
    if (st.state === 'done') { toast(st.message || 'Done', !/^(Sent|Opened|Cancelled)/.test(st.message || '')); setTimeout(() => box.remove(), 15000); try { await opts.onDone?.(st); } catch (e) {} return; }
    if (st.state === 'failed' || st.state === 'gone') { toast(st.message, true); try { opts.onFail?.(st); } catch (e) {} return; }
  }
  toast('Betterbird has not answered. Is it running with the add-on?', true);
  })();
  return r;
}

/* The last question before anything is sent: Betterbird's own message, read back from its compose window, exactly as it would go out.
   Resolves once you have answered (send, cancel, or check it in Betterbird). Closing this window counts as cancel. */
function reviewSend(id, st) {
  const p = st.preview || {}, list = a => (a || []).join(', ');
  const row = (k, v, bad) => v ? h('div', {}, h('b', {}, k + ': '), bad ? h('span', { style: 'color:var(--bad)' }, v) : v) : null;
  const frame = h('iframe', { sandbox: '', referrerpolicy: 'no-referrer', title: 'The message as Betterbird has it', style: 'width:100%;height:300px;border:1px solid var(--rule);border-radius:6px;background:#fff' });
  frame.srcdoc = '<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">' +
    '<style>body{font:14px/1.5 system-ui,sans-serif;margin:12px;color:#111}blockquote{border-left:3px solid #ccc;margin:0 0 0 4px;padding-left:10px;color:#555}</style>' +
    (p.html || '<pre style="white-space:pre-wrap;font:inherit">' + esc(p.text || '') + '</pre>');
  return new Promise(resolve => {
    let answered = false;
    const answer = action => async () => { answered = true; await api('reply/decide', { body: { id, action } }); resolve(action); };
    const body = h('div', { class: 'col' },
      p.blocked ? h('div', { class: 'alert lv3', style: 'border-radius:6px' }, h('b', {}, 'Not sent. '), 'The message in Betterbird did not pass the checks:')
        : h('div', { class: 'small muted' }, 'This is the message Betterbird has ready, read back from its compose window. It is sent exactly like this when you press Send. It cannot be recalled.'),
      (p.problems || []).length ? h('ul', { style: 'margin:0;color:' + (p.blocked ? 'var(--bad)' : 'var(--warn)') }, p.problems.map(x => h('li', {}, x))) : null,
      row('From', p.from || "Betterbird's default address"), row('To', list(p.to)), row('Cc', list(p.cc)), row('Bcc', list(p.bcc)),
      row('Subject', p.subject || '(no subject)', !p.subject),
      (p.attachments || []).length ? row('Attachments', p.attachments.map(a => a.name + (a.size ? ` (${fileSize(a.size)})` : '')).join(', ')) : null,
      frame);
    const buttons = p.blocked
      ? [{ label: 'Discard it in Betterbird', run: answer('cancel') }, { label: 'Show it in Betterbird', cls: 'primary', run: answer('keep') }]
      : [{ label: 'Cancel', run: answer('cancel') }, { label: 'Check it in Betterbird', run: answer('keep') }, { label: 'Send', cls: 'primary', run: answer('send') }];
    modal(p.blocked ? 'Not sent' : 'Send this?', body, buttons, true, { stack: true, sticky: true,
      onclose: () => { if (!answered) { answered = true; api('reply/decide', { body: { id, action: 'cancel' } }).catch(() => {}).finally(() => resolve('cancel')); } } });
  });
}

/* Small rich-text box for replies: bold, italic, underline, lists, quote, link. Only plain formatting is kept (the app cleans it again
   before it goes to Betterbird). `.value` reads and writes plain text, so templates and the local AI work with it unchanged. */
function richEditor(placeholder) {
  const ed = h('div', { class: 'rte', contenteditable: 'true', spellcheck: 'true', 'data-ph': placeholder, role: 'textbox', 'aria-multiline': 'true' });
  Object.defineProperty(ed, 'value', {
    get() { return ed.innerText.replace(/\u00a0/g, ' ').replace(/\n{3,}/g, '\n\n'); },
    set(v) { ed.innerHTML = ''; String(v || '').split(/\n{2,}/).filter(x => x.length).forEach(par => { const p = h('p', {}); par.split('\n').forEach((line, i) => { if (i) p.append(h('br')); p.append(document.createTextNode(line)); }); ed.append(p); }); },
  });
  ed.addEventListener('paste', e => { e.preventDefault(); const t = (e.clipboardData || window.clipboardData).getData('text/plain'); document.execCommand('insertText', false, t); });
  let saved = null;
  const keep = () => { const sel = getSelection(); if (sel.rangeCount && ed.contains(sel.anchorNode)) saved = sel.getRangeAt(0).cloneRange(); };
  ed.addEventListener('keyup', keep); ed.addEventListener('mouseup', keep); ed.addEventListener('blur', keep);
  const run = (cmd, arg) => { ed.focus(); if (saved) { const sel = getSelection(); sel.removeAllRanges(); sel.addRange(saved); } document.execCommand(cmd, false, arg); keep(); };
  const btn = (label, title, fn, style) => h('button', { type: 'button', class: 'small ghost', title, style: style || '', onmousedown: e => e.preventDefault(), onclick: fn }, label);
  const linkIn = h('input', { type: 'text', placeholder: 'https://…', style: 'width:220px' }), linkRow = h('span', { class: 'row', style: 'display:none;gap:4px' }, linkIn,
    btn('Add', 'Add the link', () => { let u = linkIn.value.trim(); if (!u) return; if (!/^(https?:|mailto:)/i.test(u)) u = /@/.test(u) && !/\//.test(u) ? 'mailto:' + u : 'https://' + u; run('createLink', u); linkIn.value = ''; linkRow.style.display = 'none'; }),
    btn('✕', 'Cancel', () => { linkRow.style.display = 'none'; }));
  const bar = h('div', { class: 'rte-bar row', style: 'gap:2px;flex-wrap:wrap' },
    btn('B', 'Bold (Ctrl+B)', () => run('bold'), 'font-weight:700'), btn('I', 'Italic (Ctrl+I)', () => run('italic'), 'font-style:italic'), btn('U', 'Underline (Ctrl+U)', () => run('underline'), 'text-decoration:underline'),
    btn('• List', 'Bulleted list', () => run('insertUnorderedList')), btn('1. List', 'Numbered list', () => run('insertOrderedList')), btn('❝ Quote', 'Quote', () => run('formatBlock', 'blockquote')),
    btn('Link', 'Add a link to the selected text', () => { keep(); linkRow.style.display = 'inline-flex'; linkIn.focus(); }), btn('Clear', 'Remove formatting', () => run('removeFormat')), linkRow);
  return { ed, bar };
}

/* ---------- mail view: the list on the left, the reading pane on the right. Folders and categories are in the top bar. ---------- */
VIEWS.mail = async function () {
  const M = S.mail;
  if (S.ui.account !== undefined) {
    const want = S.ui.account; M.filter = S.ui.filter || {}; M.sel = S.ui.sel || null; delete S.ui.account; delete S.ui.filter; delete S.ui.sel;
    if (want !== curProfile()) { await api('settings', { body: { profile: want } }); await refresh(false); drawSwitcher(); }
  }
  const a = () => curProfile();
  const v = view();
  const list = h('section', {}), reader = h('section', { class: 'reader' });
  const shell = h('div', { class: 'mail' }, list, reader);
  v.innerHTML = ''; v.append(shell);
  const gs = $('#gsearch'); if (gs && document.activeElement !== gs) gs.value = M.filter.q || '';
  let rows = [], total = 0, drafts = [];
  const isDrafts = () => M.filter.drafts === '1';
  const sentLike = () => ['sent', 'drafts'].includes(M.filter.folder) || isDrafts();

  function title() {
    const f = M.filter;
    if (f.drafts) return 'Drafts';
    if (f.q) return `Search: “${f.q}”`;
    if (f.category) return f.sub ? `${f.category} / ${f.sub}` : f.category;
    if (f.unsorted) return 'Not sorted';
    if (f.linked) return 'Linked to another profile';
    if (f.alias) return f.alias;
    if (f.sender) return 'From ' + f.sender;
    if (f.risk) return 'Urgent';
    const x = FOLDER_NAV.find(([, ff]) => filterKey(ff) === filterKey(f));
    return x ? x[0] : 'Mail';
  }
  async function load(reset) {
    if (reset) { rows = []; list.querySelector('.scroll')?.scrollTo(0, 0); }
    const f = { ...M.filter }; if (isDrafts()) { delete f.drafts; f.folder = 'drafts'; }
    const qs = new URLSearchParams({ account: a(), offset: rows.length, limit: PAGE, ...Object.fromEntries(Object.entries(f).filter(([, x]) => x)) });
    if (M.threads && !isDrafts()) qs.set('threads', '1');
    if (reset && isDrafts()) { const d = await guard(() => api('drafts?account=' + encodeURIComponent(a())))(); drafts = d ? d.drafts : []; }
    else if (reset) drafts = [];
    const r = await guard(() => api('messages?' + qs))(); if (!r) return;
    const from = rows.length; rows = rows.concat(r.rows); total = r.total; drawList(reset ? 0 : from);
  }
  const rowTo = m => m.to_addr ? `To ${m.to_addr}` : '(no recipient)';
  // Only the newly loaded rows are added, so a long list stays fast and keeps its scroll position.
  function drawList(from = 0) {
    const count = isDrafts() ? `${fmt(drafts.length + total)} drafts` : `${fmt(total)} ${M.threads ? 'conversations' : 'emails'}`;
    let sc = from > 0 ? list.querySelector('.scroll') : null;
    if (sc) { sc.querySelector('.more')?.remove(); list.querySelector('.pane-head .cnt').textContent = count; }
    else {
      list.innerHTML = '';
      const thr = h('input', { type: 'checkbox', checked: M.threads, onchange: () => { M.threads = thr.checked; load(true); } });
      appendAll(list, h('div', { class: 'pane-head' }, h('b', {}, title()), h('span', { class: 'muted small cnt' }, count),
        isDrafts() ? null : h('label', { class: 'chk', title: 'Show each conversation once, with the number of messages in it' }, thr, 'Conversations')));
      sc = h('div', { class: 'scroll' }); appendAll(list, sc);
      sc.addEventListener('scroll', () => { if (!M.loading && rows.length < total && sc.scrollTop + sc.clientHeight > sc.scrollHeight - 400) { M.loading = true; load(false).finally(() => { M.loading = false; }); } });
      from = 0;
      drafts.forEach(d => appendAll(sc, h('div', { class: 'msg-row draft', onclick: guard(() => openDraft(d.id)) },
        h('div', { class: 'l1' }, h('span', { class: 'from' }, 'Draft' + (d.to ? ' to ' + d.to : '')), h('span', { class: 'when' }, when(d.updated))),
        h('div', { class: 'subj' }, h('span', {}, d.subject || '(no subject)')),
        h('div', { class: 'l3' }, h('span', { class: 'snip' }, d.body || ''), d.files.length ? h('span', {}, '📎 ' + d.files.length) : null, !a() ? h('span', { class: 'pname' }, pname(d.account)) : null,
          h('button', { class: 'small ghost rowx', title: 'Delete this draft', onclick: e => { e.stopPropagation(); modal('Delete this draft?', h('div', {}, 'The draft "' + (d.subject || '(no subject)') + '" is deleted from this app. Nothing was sent.'),
            [{ label: 'Keep it' }, { label: 'Delete draft', cls: 'primary', run: async () => { await api('drafts/' + d.id, { method: 'DELETE' }); toast('Draft deleted'); await load(true); refreshDrafts(); } }], false, { stack: true }); } }, 'Delete')))));
    }
    if (!rows.length && !drafts.length) appendAll(sc, h('div', { class: 'empty' }, (a() ? S.st.accounts[a()].total : sumAcc('total')) ? (isDrafts() ? 'No drafts. Press New message to write one.' : 'Nothing here.') : 'No mail imported yet. Use Import and profiles (in the top menu).'));
    const prim = a() ? S.st.accounts[a()].alias_primary : '';
    rows.slice(from).forEach(m => appendAll(sc, h('div', { class: 'msg-row' + (M.sel === m.id ? ' on' : '') + (m.unread ? ' unread' : ''), 'data-id': m.id, onclick: () => open(m.id) },
      h('div', { class: 'l1' }, h('span', { class: 'from' }, sentLike() ? rowTo(m) : (m.from_name || m.from_addr || '(unknown)')), h('span', { class: 'when' }, when(m.ts))),
      h('div', { class: 'subj' }, h('span', {}, m.subject || '(no subject)'), m.tcount > 1 ? h('span', { class: 'tcount', title: `${m.tcount} messages in this conversation` }, m.tcount) : null),
      h('div', { class: 'l3' }, m.category ? chip(m.category, m.subcategory) : h('span', { class: 'pill' }, 'not sorted'), m.risk_level ? lvPill(m.risk_level) : null, m.has_attach ? '📎' : null, prim && m.alias && m.alias !== prim && !M.filter.alias ? h('span', { class: 'pill', title: 'Sent to this alias' }, '↳ ' + m.alias.split('@')[0]) : null, !a() ? h('span', { class: 'pname' }, pname(m.account)) : null))));
    if (rows.length < total) appendAll(sc, h('div', { class: 'more', style: 'padding:10px;text-align:center' }, h('button', { onclick: () => load(false) }, `Load more (${fmt(total - rows.length)} left)`)));
  }
  async function open(id, remote) {
    M.sel = id; list.querySelectorAll('.msg-row[data-id]').forEach(r => r.classList.toggle('on', +r.dataset.id === id));
    const m = await guard(() => api(`message?id=${id}&remote=${remote ? 1 : 0}`))(); if (!m) return;
    drawReader(m, remote);
  }
  async function drawThread(m, box) {
    const t = await api('thread?id=' + m.id).catch(() => null);
    if (!t || t.messages.length < 2 || !box.isConnected) { box.remove(); return; }
    const ids = new Set(t.messages.map(x => x.id));
    list.querySelectorAll('.msg-row[data-id]').forEach(r => r.classList.toggle('on', ids.has(+r.dataset.id)));
    appendAll(box, h('div', { class: 'thr-head small muted' }, `Conversation: ${t.messages.length} messages`),
      t.messages.map(x => h('div', { class: 'thr-item' + (x.id === m.id ? ' on' : ''), title: x.subject || '', onclick: () => { if (x.id !== m.id) open(x.id); } },
        h('span', {}, ['sent', 'drafts'].includes(x.folder) ? 'You' : (x.from_name || x.from_addr || '?'), x.unread ? ' •' : ''), h('span', { class: 'muted' }, x.snippet || x.subject || ''), h('span', { class: 'muted' }, when(x.ts)))));
  }
  function drawReader(m, remote) {
    reader.innerHTML = ''; shell.classList.add('reading');
    const iframe = h('iframe', { sandbox: 'allow-popups allow-popups-to-escape-sandbox', referrerpolicy: 'no-referrer', title: 'Message body' }); iframe.srcdoc = m.frame;
    const hdrs = h('div', { class: 'hdrs', style: 'display:none' }, m.headers.map(([k, x]) => `${k}: ${x}`).join('\n') + (m.proton_meta ? '\n\n[Proton metadata]\n' + JSON.stringify(m.proton_meta, null, 1) : ''));
    const thr = h('div', { class: 'thr' });
    const again = () => { drawSide(); load(true); open(m.id, remote); };
    const moveBtn = h('button', { class: 'small', onclick: () => {
      const ci = catInputs({ category: m.category, sub: m.subcategory }, m.account);
      modal('Move to category', h('div', { class: 'col' }, h('div', { class: 'muted' }, 'Moves just this email inside this app. It stays where you put it, even when rules re-run. Nothing changes in Betterbird or in your mailbox.'), ci.el),
        [{ label: 'Cancel' }, { label: 'Move', cls: 'primary', run: async () => { if (!ci.cat.value.trim()) throw new Error('Pick a category'); const chosen = { category: ci.cat.value.trim(), sub: ci.sub.value.trim() }; await api('messages/category', { body: { ids: [m.id], category: ci.cat.value, sub: ci.sub.value } }); await refresh(false); await load(true); open(m.id, remote); setTimeout(() => suggestRule(m, chosen, again), 50); } }]);
    } }, 'Move…');
    appendAll(reader,
      h('div', { class: 'row backrow', style: 'padding:6px 12px;border-bottom:1px solid var(--rule)' }, h('button', { class: 'small ghost', onclick: () => shell.classList.remove('reading') }, '← List')),
      m.risk_level ? h('div', { class: 'alert lv' + m.risk_level }, h('b', {}, lvName[m.risk_level].toUpperCase()), h('span', {}, m.risk_reasons || ''), h('span', { class: 'spacer' }),
        h('button', { class: 'small', style: 'color:#000', onclick: guard(async () => { await api('risk/ack', { body: { ids: [m.id], ack: !m.risk_ack } }); await refresh(false); open(m.id, remote); }) }, m.risk_ack ? 'Mark unhandled' : 'Mark handled')) : null,
      m.mentions.length ? h('div', { class: 'banner' }, h('b', {}, 'Linked: '), [...new Set(m.mentions.map(x => `${x.address} (${x.other_name})`))].join(', '), ` appears in this message's ${[...new Set(m.mentions.map(x => x.found_in))].join('/')}, which links ${m.profile_name} with ${[...new Set(m.mentions.map(x => x.other_name))].join(', ')}. `,
        h('a', { href: '#links', onclick: () => go('links') }, 'See all links')) : null,
      h('div', { class: 'meta' }, h('h2', {}, m.subject || '(no subject)'),
        h('div', {}, h('b', {}, m.from_name || ''), ' ', h('span', { class: 'muted' }, `<${m.from_addr}>`), m.auth === 'fail' ? h('span', { class: 'pill error', style: 'margin-left:8px' }, 'sender check failed') : null),
        h('div', { class: 'small muted' }, `To ${m.to || '?'}${m.alias && m.alias !== (m.to || '').toLowerCase() ? ' · via ' + m.alias : ''} · ${m.ts ? new Date(m.ts * 1000).toLocaleString() : ''} · ${m.folder}`),
        h('div', { class: 'row', style: 'margin-top:8px' }, h('span', { class: 'pname' }, m.profile_name), m.category ? chip(m.category, m.subcategory) : h('span', { class: 'pill' }, 'not sorted'),
          h('span', { class: 'small muted' }, m.source ? ({ rule: 'built-in rule ' + (m.rule_id || ''), user: 'your rule ' + (m.rule_id || ''), ai: 'AI', manual: 'moved by you' }[m.source] || m.source) : ''),
          m.labels.filter(l => !/^(inbox|spam|trash|sent|drafts|archive)$/i.test(l)).slice(0, 5).map(l => h('span', { class: 'pill' }, l))),
        h('div', { class: 'row', style: 'margin-top:10px' },
          h('button', { class: 'small primary', onclick: () => composer({ kind: 'reply', m }) }, 'Reply'),
          m.can_reply_all ? h('button', { class: 'small', onclick: () => composer({ kind: 'replyAll', m }) }, 'Reply all') : null,
          h('button', { class: 'small', onclick: () => composer({ kind: 'forward', m }) }, 'Forward'), moveBtn,
          h('button', { class: 'small', onclick: () => ruleModal({ account: m.account, email: m, title: 'Make a rule from this email', onSaved: again }) }, 'Make rule…'),
          m.blocked_images ? h('button', { class: 'small', onclick: () => open(m.id, true) }, `Show ${m.blocked_images} blocked image(s)`) : null,
          h('button', { class: 'small ghost', onclick: () => { hdrs.style.display = hdrs.style.display === 'none' ? 'block' : 'none'; } }, 'Headers'),
          m.attachments.map(x => h('a', { class: 'small', href: `/api/attachment?id=${m.id}&index=${x.index}`, download: x.name }, `📎 ${x.name}`)))),
      thr, hdrs, iframe);
    drawThread(m, thr);
  }
  async function openDraft(id) {
    const d = await api('draft?id=' + id);
    await composeDraft(d);
  }
  // Redraw when the app says data changed: counts always; the list only if you are at the top, so reading is never interrupted.
  VIEWS['mail:update'] = async () => { const sc = list.querySelector('.scroll'); if (!sc || sc.scrollTop < 40) await load(true); };
  await load(true);
  if (M.sel) open(M.sel);
  else appendAll(reader, h('div', { class: 'empty' }, 'Pick a message. Remote images stay blocked until you allow them for that message.'));
};
VIEWS['mail:done'] = () => {};
