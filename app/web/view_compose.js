/* Writing mail. You write and send in Betterbird's own write window, opened in this app's colours, size and place. This app cannot send.
   writeNew: asks who from and who to, then opens that window. writeNow: opens it for a reply, reply to all or forward.
   composer: "Reply with help" (ready-made replies and the AI on this computer) and saved drafts; it hands the text to that same window. */

const ADDR_RE = /^[^@\s<>",;]+@[^@\s<>",;]+\.[^@\s<>",;]+$/;
const LIMITS = { files: 10, one: 15e6, total: 20e6 };   // the same limits the app and the add-on enforce
const fileSize = n => (n >= 1e6 ? (n / 1e6).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1e3)) + ' KB');
function bufToB64(buf) { const b = new Uint8Array(buf); let s = ''; for (let i = 0; i < b.length; i += 0x8000) s += String.fromCharCode.apply(null, b.subarray(i, i + 0x8000)); return btoa(s); }

/* Address box: typed addresses become chips; people you have written to or heard from are suggested as you type. */
function addrInput(getAccount, onChange, label) {
  const items = [];                                    // {addr, name, bad}
  const wrap = h('div', { class: 'chips', onclick: e => { if (e.target === wrap) inp.focus(); } });
  const inp = h('input', { type: 'text', autocomplete: 'off', spellcheck: 'false', 'aria-label': label });
  const drop = h('div', { class: 'suggest', hidden: true });
  let sugg = [], at = -1, seq = 0;
  const draw = () => {
    wrap.querySelectorAll('.chipaddr').forEach(x => x.remove());
    items.forEach((it, i) => wrap.insertBefore(h('span', { class: 'chipaddr' + (it.bad ? ' bad' : ''), title: it.bad ? 'This is not a valid address' : it.addr },
      it.name || it.addr, h('button', { type: 'button', class: 'x', 'aria-label': 'Remove ' + it.addr, onclick: () => { items.splice(i, 1); draw(); onChange?.(); inp.focus(); } }, '×')), inp));
  };
  const add = (addr, name) => {
    addr = addr.trim(); if (!addr) return;
    if (items.some(x => x.addr.toLowerCase() === addr.toLowerCase())) return;
    items.push({ addr, name: name || '', bad: !ADDR_RE.test(addr) });
  };
  function commit() {
    const t = inp.value; inp.value = '';
    t.split(/[,;\n]+/).map(x => x.trim()).filter(Boolean).forEach(part => {
      const found = part.match(/[^\s<>,;"'()]+@[^\s<>,;"'()]+/g);          // "Name <a@b.c>" or a bare address; anything else stays as a red chip
      if (found) found.forEach(x => add(x.replace(/[.]+$/, ''))); else add(part);
    });
    hide(); draw(); onChange?.();
  }
  const hide = () => { drop.hidden = true; sugg = []; at = -1; };
  const pick = c => { inp.value = ''; add(c.addr, c.name); hide(); draw(); onChange?.(); inp.focus(); };
  const showSugg = () => {
    drop.innerHTML = ''; if (!sugg.length) { drop.hidden = true; return; }
    sugg.forEach((c, i) => drop.append(h('div', { class: i === at ? 'on' : '', onmousedown: e => { e.preventDefault(); pick(c); } }, h('span', {}, c.name || c.addr), c.name ? h('span', { class: 'muted small' }, c.addr) : null)));
    drop.hidden = false;
  };
  const look = debounce(async () => {
    const q = inp.value.trim(), mine = ++seq; if (q.length < 2) { hide(); return; }
    try { const r = await api('contacts?account=' + encodeURIComponent(getAccount() || '') + '&q=' + encodeURIComponent(q)); if (mine !== seq) return; sugg = r.contacts.filter(c => !items.some(x => x.addr.toLowerCase() === c.addr.toLowerCase())); at = -1; showSugg(); } catch (e) { hide(); }
  }, 200);
  inp.addEventListener('input', () => { if (/[,;\n]\s*$/.test(inp.value)) commit(); else look(); onChange?.(); });
  inp.addEventListener('keydown', e => {
    if (!drop.hidden && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) { e.preventDefault(); at = (at + (e.key === 'ArrowDown' ? 1 : -1) + sugg.length) % sugg.length; showSugg(); }
    else if (e.key === 'Enter' || e.key === ',' || e.key === ';') { if (!drop.hidden && at >= 0) { e.preventDefault(); pick(sugg[at]); } else if (inp.value.trim()) { e.preventDefault(); commit(); } }
    else if (e.key === 'Tab' && inp.value.trim()) { if (!drop.hidden && at >= 0) { e.preventDefault(); pick(sugg[at]); } else commit(); }
    else if (e.key === 'Escape' && !drop.hidden) { e.stopPropagation(); hide(); }
    else if (e.key === 'Backspace' && !inp.value && items.length) { items.pop(); draw(); onChange?.(); }
  });
  inp.addEventListener('blur', () => setTimeout(() => { if (inp.value.trim()) commit(); else hide(); }, 120));
  wrap.append(inp, drop); draw();
  return {
    el: wrap, inp,
    set(list) { items.length = 0; (list || []).forEach(x => add(x)); draw(); },
    list() { if (inp.value.trim()) commit(); return items.map(x => x.addr); },
    peek(pending) { return items.map(x => x.addr).concat(pending && inp.value.trim() ? [inp.value.trim()] : []); },   // looks without turning typed text into a chip
    text() { return this.list().join(', '); },
    anyBad() { this.list(); return items.some(x => x.bad); },
    focus() { inp.focus(); },
  };
}

const COMPOSE_LABEL = { new: 'New message', reply: 'Reply', replyAll: 'Reply to all', forward: 'Forward' };

/* o: { kind: 'new'|'reply'|'replyAll'|'forward', m: the message being answered (not for 'new'), draft: a saved draft to continue, to: addresses to start with } */
async function composer(o) {
  const kind = o.kind || 'new', m = o.m || null, dr = o.draft || null;
  const R = () => S.st.settings.reply || {};
  const reply = kind !== 'new';
  let account = dr?.account || m?.account || curProfile() || firstProfile();
  if (!account) { toast('Add a profile first (Import and profiles (in the top menu)).', true); return; }
  let draftId = dr?.id || 0, files = (dr?.files || []).map(f => ({ name: f.name, type: f.type || 'application/octet-stream', size: f.size, b64: f.b64 || '' }));
  let storedFiles = files.length > 0, finished = false, status = null, M = null;

  // ----- sender, recipients, subject -----
  const acctSel = h('select', { 'aria-label': 'Profile' }, profs().map(p => h('option', { value: p.id, selected: p.id === account }, p.name)));
  const from = h('select', { 'aria-label': 'Send from' });
  const fillFrom = (list, want, defLabel) => {
    from.innerHTML = '';
    const all = list.slice(); if (want && !all.includes(want)) all.unshift(want);
    all.forEach(x => from.append(h('option', { value: x }, x))); from.append(h('option', { value: '' }, defLabel));
    from.value = want != null && (all.includes(want) || want === '') ? want : (reply ? '' : all[0] || '');
  };
  if (reply) fillFrom(m?.reply_from || [], dr ? dr.from : (m?.alias || ''), 'Let Betterbird choose');
  else {
    const s = await api('my-addresses?account=' + encodeURIComponent(account)).catch(() => ({ senders: [] }));
    fillFrom(s.senders, dr ? dr.from : (o.from || null), "Betterbird's default address");
  }
  acctSel.onchange = guard(async () => {
    const was = sigFor(account); account = acctSel.value; const s = await api('my-addresses?account=' + encodeURIComponent(account)); fillFrom(s.senders, null, "Betterbird's default address");
    if (sigBox.value === was) sigBox.value = sigFor(account);      // only swap the signature if it was not edited
    touch();
  });
  const toIn = addrInput(() => account, () => touch(), 'To'), ccIn = addrInput(() => account, () => touch(), 'Cc'), bccIn = addrInput(() => account, () => touch(), 'Bcc');
  const splitList = s => String(s || '').split(/[,;]/).map(x => x.trim()).filter(Boolean);
  if (dr) { toIn.set(splitList(dr.to)); ccIn.set(splitList(dr.cc)); bccIn.set(splitList(dr.bcc)); }
  else if (o.to) toIn.set(o.to);
  const replyTo = m ? (m.reply_to || m.from_addr || '') : '';
  const subj0 = reply ? (kind === 'forward' ? 'Fwd: ' : 'Re: ') + (m?.subject || '').replace(/^(re|fwd?):\s*/i, '') : '';
  const subjIn = h('input', { type: 'text', value: dr ? dr.subject : subj0, maxlength: 200, 'aria-label': 'Subject' });
  const subjNow = () => subjIn.value.replace(/[\r\n]+/g, ' ').trim() || subj0;

  // ----- body and signature -----
  const rte = richEditor(kind === 'forward' ? 'Optional note above the forwarded message' : reply ? 'Your reply. Betterbird adds the original message below it.' : 'Write your message');
  const body = rte.ed;
  if (dr?.html) body.innerHTML = dr.html; else body.value = dr?.body || '';
  const sigFor = acct => { const x = (R().signatures || {})[acct]; return x != null && String(x).trim() ? x : (R().signature || ''); };
  const sigBox = h('textarea', { class: 'sig', rows: 2, placeholder: 'Signature (set per profile in Settings > Writing mail)', 'aria-label': 'Signature' });
  sigBox.value = dr ? '' : sigFor(account);      // a saved draft already holds its signature inside the text
  sigBox.addEventListener('input', () => touch());
  body.addEventListener('input', () => touch());
  const combinedText = () => body.value.replace(/\s+$/, '') + (sigBox.value.trim() ? '\n\n' + sigBox.value.trim() : '');
  const combinedHtml = () => body.innerHTML + (sigBox.value.trim() ? '<br><div>' + esc(sigBox.value.trim()).replace(/\n/g, '<br>') + '</div>' : '');
  const stripSig = t => { const g = (R().signature || '').trim(); return g && t.endsWith(g) ? t.slice(0, -g.length).replace(/\s+$/, '') : t; };

  // ----- helpers for answering (not for a new message) -----
  const tplSel = h('select', { style: 'width:auto;max-width:300px' }, h('option', { value: '' }, 'Insert a ready-made reply…'));
  let tpls = [];
  if (reply) api('reply/templates?id=' + m.id).then(r => {
    tpls = r.templates; const groups = {};
    tpls.forEach(t => (groups[t.group || 'Other'] ||= []).push(t));
    Object.entries(groups).forEach(([g, list]) => tplSel.append(h('optgroup', { label: g }, list.map(t => h('option', { value: t.id }, (t.mine ? '★ ' : '') + t.name)))));
  }).catch(() => {});
  tplSel.onchange = () => { const t = tpls.find(x => x.id === tplSel.value); if (t) { const txt = stripSig(t.text); body.value = body.value.trim() ? body.value.trim() + '\n\n' + txt : txt; touch(); } tplSel.value = ''; };
  const instr = h('input', { type: 'text', placeholder: 'What should it say? (optional) e.g. "yes, but not before Friday"' });
  const tone = h('select', { style: 'width:auto' }, [['friendly', 'Friendly'], ['formal', 'Formal'], ['brief', 'Brief'], ['neutral', 'Neutral']].map(([v, l]) => h('option', { value: v, selected: v === (R().tone || 'friendly') }, l)));
  const aiButtons = [], statusLine = h('div', { class: 'small muted' });
  async function ai(action) {
    aiButtons.forEach(x => x.disabled = true); statusLine.textContent = 'Thinking… (the AI on this computer, can take up to a minute)';
    try { const r = await api('reply/ai', { body: { id: m.id, action, instruction: instr.value, tone: tone.value, current: body.value } }); body.value = stripSig(r.text); touch(); statusLine.textContent = `Written by ${r.model} on this computer. Read it before you send.`; }
    catch (e) { statusLine.textContent = ''; throw e; } finally { aiButtons.forEach(x => x.disabled = false); }
  }
  const aiBtn = (text, action, cls = 'small') => { const b = h('button', { type: 'button', class: cls, onclick: guard(() => ai(action)) }, text); aiButtons.push(b); return b; };

  // ----- attachments -----
  const attachBox = h('div', { class: 'row', style: 'gap:6px' }), fileIn = h('input', { type: 'file', multiple: true, hidden: true });
  const drawFiles = () => {
    attachBox.innerHTML = '';
    files.forEach((f, i) => attachBox.append(h('span', { class: 'attach', title: f.name }, '📎 ' + f.name, h('span', { class: 'muted' }, fileSize(f.size)), h('button', { type: 'button', 'aria-label': 'Remove ' + f.name, onclick: () => { files.splice(i, 1); drawFiles(); touch(); } }, '×'))));
    if (files.length) attachBox.append(h('span', { class: 'small muted' }, `${files.length} of ${LIMITS.files} files, ${fileSize(files.reduce((n, f) => n + f.size, 0))} of ${fileSize(LIMITS.total)}`));
  };
  async function addFiles(list) {
    for (const f of list) {
      if (files.length >= LIMITS.files) throw new Error(`At most ${LIMITS.files} files per message.`);
      if (f.size > LIMITS.one) throw new Error(`${f.name} is ${fileSize(f.size)}. One file can be at most ${fileSize(LIMITS.one)}.`);
      if (files.reduce((n, x) => n + x.size, 0) + f.size > LIMITS.total) throw new Error(`Attachments together can be at most ${fileSize(LIMITS.total)}.`);
      files.push({ name: f.name, type: f.type || 'application/octet-stream', size: f.size, b64: bufToB64(await f.arrayBuffer()) });
    }
    drawFiles(); touch();
  }
  fileIn.onchange = guard(async () => { const l = [...fileIn.files]; fileIn.value = ''; await addFiles(l); });
  drawFiles();

  // ----- the add-on must match this app: older ones could send a new message to the wrong person, so the app hands them nothing -----
  const noteBox = h('div', { class: 'small', style: 'color:var(--bad)' });
  const notes = () => {
    const bb = S.st.betterbird || {};
    noteBox.textContent = bb.connected && !bb.compose_ready ? addonProblem(bb) + ' (Settings > Betterbird has the add-on.)' : '';
  };

  // ----- saving drafts -----
  const snapshot = () => JSON.stringify([account, from.value, toIn.peek(1), ccIn.peek(1), bccIn.peek(1), subjIn.value, body.innerHTML, sigBox.value, files.map(f => f.name + f.size)]);
  let saved = null;     // snapshot at the last save (or at opening)
  const dirty = () => snapshot() !== saved;
  const empty = () => !toIn.peek(1).length && !ccIn.peek(1).length && !bccIn.peek(1).length && (!subjIn.value.trim() || subjIn.value === subj0) && !body.value.trim() && !files.length;
  function touch() { notes(); }
  async function save(silent) {
    const lst = x => (silent ? x.peek() : x.list()).join(', ');
    const b = { account, kind, ref_id: m?.id || 0, from: from.value, to: lst(toIn), cc: lst(ccIn), bcc: lst(bccIn), subject: subjIn.value.replace(/[\r\n]+/g, ' ').trim(), html: combinedHtml(), body: combinedText() };
    if (draftId) b.id = draftId;
    if (!silent) { b.attachments = files.map(f => ({ name: f.name, type: f.type, b64: f.b64 })); }
    const r = await api('drafts/save', { body: b });
    draftId = r.id; if (!silent) storedFiles = files.length > 0;
    saved = snapshot();
    status.textContent = 'Draft saved ' + new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    refreshDrafts();
  }
  const timer = setInterval(() => {
    if (finished || !M || !M.box.isConnected) return;
    if (dirty() && !empty() && !files.length && !storedFiles) save(true).catch(() => {});
  }, 20000);

  // ----- on to Betterbird -----
  function check() {
    if (toIn.anyBad() || ccIn.anyBad() || bccIn.anyBad()) throw new Error('One of the addresses (in red) is not valid. Fix or remove it.');
    if (toIn.list().length + ccIn.list().length + bccIn.list().length > 20) throw new Error('At most 20 recipients per message.');
  }
  const payload = () => {
    const p = { from: from.value, cc: ccIn.text(), bcc: bccIn.text(), subject: subjNow(), body: combinedText(), html: combinedHtml() };
    if (files.length) p.attachments = files.map(f => ({ name: f.name, type: f.type, b64: f.b64 }));
    if (kind === 'new') return { ...p, account, to: toIn.text() };
    return { ...p, id: m.id, kind, to: kind === 'forward' ? toIn.text() : undefined };
  };
  const removeDraft = async () => { if (draftId) { try { await api('drafts/' + draftId, { method: 'DELETE' }); } catch (e) {} draftId = 0; refreshDrafts(); } };
  // The text moves to Betterbird's window. The draft here is kept until Betterbird says everything arrived there.
  async function toBetterbird() {
    check();
    if (dirty() && !empty()) try { await save(false); } catch (e) { /* a full drafts list must not stop you */ }
    await openWrite(kind === 'new' ? 'compose' : 'reply', payload(), st => { if (st.message === OPENED) return removeDraft(); });
    finished = true;
  }
  function discard() {
    modal('Discard this message?', h('div', {}, draftId ? 'The message and its saved draft are deleted from this app. Nothing was sent.' : 'The message is thrown away. Nothing was saved or sent.'),
      [{ label: 'Keep writing' }, { label: 'Discard', cls: 'primary', run: async () => { await removeDraft(); finished = true; M.close(); } }], false, { stack: true });
  }
  function guardClose() {
    if (finished || !dirty() || empty()) return true;
    modal('Save this message as a draft?', h('div', {}, draftId ? 'You have unsaved changes. Your last saved draft stays in Drafts if you discard them.' : 'It has not been saved yet.'),
      [{ label: 'Keep writing' }, { label: draftId ? 'Discard changes' : 'Discard', run: () => { finished = true; M.close(); } },
       { label: 'Save draft and close', cls: 'primary', run: async () => { await save(false); finished = true; M.close(); } }], false, { stack: true });
    return false;
  }
  const mailto = () => 'mailto:' + encodeURIComponent(kind === 'forward' || kind === 'new' ? toIn.list().join(',') : replyTo) + '?subject=' + encodeURIComponent(subjNow()) +
    (ccIn.list().length ? '&cc=' + encodeURIComponent(ccIn.list().join(',')) : '') + (bccIn.list().length ? '&bcc=' + encodeURIComponent(bccIn.list().join(',')) : '') + '&body=' + encodeURIComponent(combinedText());

  // ----- the window -----
  status = h('span', { class: 'small muted' });
  const moreLinks = h('div', { class: 'cmp-links' });
  const ccRow = h('div', { class: 'cmp-row', hidden: true }, h('label', {}, 'Cc'), ccIn.el), bccRow = h('div', { class: 'cmp-row', hidden: true }, h('label', {}, 'Bcc'), bccIn.el);
  const showCc = () => { ccRow.hidden = false; ccIn.focus(); drawLinks(); }, showBcc = () => { bccRow.hidden = false; bccIn.focus(); drawLinks(); };
  const drawLinks = () => { moreLinks.innerHTML = ''; if (ccRow.hidden) moreLinks.append(h('a', { onclick: showCc }, 'Cc')); if (bccRow.hidden) moreLinks.append(h('a', { onclick: showBcc }, 'Bcc')); };
  if (ccIn.list().length) ccRow.hidden = false; if (bccIn.list().length) bccRow.hidden = false; drawLinks();
  const col = h('div', { class: 'col' },
    !reply && profs().length > 1 && !dr ? h('div', { class: 'cmp-row' }, h('label', {}, 'Profile'), acctSel) : null,
    h('div', { class: 'cmp-row' }, h('label', {}, 'From'), from),
    kind === 'new' || kind === 'forward'
      ? h('div', { class: 'cmp-row' }, h('label', {}, 'To'), h('div', {}, toIn.el, moreLinks))
      : h('div', { class: 'cmp-row' }, h('label', {}, 'To'), h('div', {}, h('div', { style: 'padding:6px 0' }, replyTo, kind === 'replyAll' && m.reply_all_to?.length ? ` and ${m.reply_all_to.length} more` : ''), moreLinks, h('div', { class: 'small muted' }, 'Betterbird fills in who it goes to. Add Cc or Bcc if you like.'))),
    ccRow, bccRow,
    h('div', { class: 'cmp-row' }, h('label', {}, 'Subject'), subjIn),
    reply ? h('div', { class: 'row' }, tplSel, h('div', { class: 'spacer' }), h('span', { class: 'small muted' }, 'Tone'), tone) : null,
    reply ? h('div', { class: 'row', style: 'flex-wrap:nowrap' }, instr, aiBtn('Write with local AI', 'draft', 'small primary nowrap')) : null,
    rte.bar, body, sigBox,
    h('div', { class: 'row' }, h('button', { type: 'button', class: 'small', onclick: () => fileIn.click() }, '📎 Attach files…'), fileIn, attachBox),
    reply ? h('div', { class: 'row' }, h('span', { class: 'small muted' }, 'Fix my text:'), aiBtn('Polish', 'polish'), aiBtn('Shorter', 'shorter'), aiBtn('More formal', 'formal'), aiBtn('Friendlier', 'friendly')) : null,
    statusLine, noteBox,
    h('div', { class: 'small muted' }, 'Continue in Betterbird moves this to Betterbird\'s write window, where you check it and press Send. ',
      h('a', { href: '#', onclick: e => { e.preventDefault(); check(); if (files.length) toast('Your default mail app cannot take the attachments from here. Use Continue in Betterbird for those.', true); window.open(mailto(), '_self'); } }, 'Use my default mail app instead'), '.'));
  col.addEventListener('dragover', e => { if ([...(e.dataTransfer?.types || [])].includes('Files')) { e.preventDefault(); col.classList.add('drop-on'); } });
  col.addEventListener('dragleave', e => { if (e.target === col) col.classList.remove('drop-on'); });
  col.addEventListener('drop', guard(async e => { e.preventDefault(); col.classList.remove('drop-on'); await addFiles([...(e.dataTransfer?.files || [])]); }));

  M = modal(COMPOSE_LABEL[kind] + (m ? ` · ${(m.subject || '(no subject)').slice(0, 60)}` : ''), col,
    [{ label: 'Discard…', cls: 'ghost', run: () => { discard(); return false; } },
     { label: 'Close', run: () => { if (!guardClose()) return false; } },
     { label: 'Save draft', keep: true, run: async () => { if (empty()) throw new Error('There is nothing to save yet.'); check(); await save(false); toast('Draft saved'); } },
     { label: 'Continue in Betterbird', cls: 'primary', run: toBetterbird }],
    true, { sticky: true, guardClose, onclose: () => { clearInterval(timer); if (!finished && dirty() && !empty() && !files.length && !storedFiles) save(true).catch(() => {}); } });
  const foot = M.box.querySelector('footer'); foot.prepend(status); status.style.marginRight = 'auto';   // the draft status sits left of the buttons
  saved = snapshot(); touch();
  setTimeout(() => (reply ? body : toIn.inp).focus(), 30);
  return M;
}

/* ---------- Betterbird's write window ---------- */
const OPENED = 'Opened in Betterbird. Press Send there.';
const hexOf = c => { const x = hexOf.x ||= document.createElement('canvas').getContext('2d'); x.fillStyle = '#000'; x.fillStyle = c; return x.fillStyle; };   // any CSS colour -> #rrggbb

/* How the window should look: the colours of the theme in use, and a place centred on this app's window, a little smaller than it. */
function writeLook() {
  const css = getComputedStyle(document.documentElement), look = { dark: document.documentElement.dataset.mode === 'dark', colors: {} };
  for (const k of ['ground', 'panel', 'panel2', 'ink', 'muted', 'rule', 'accent', 'accent-ink', 'accent-soft']) look.colors[k] = hexOf(css.getPropertyValue('--' + k).trim());
  const W = window.outerWidth, H = window.outerHeight, s = window.screen, fit = (v, lo, hi) => Math.round(Math.max(lo, Math.min(hi, v)));
  if (W > 300 && H > 300) {
    const width = fit(W * 0.86, 720, Math.min(1100, s.availWidth)), height = fit(H * 0.92, 560, Math.min(860, s.availHeight));
    const l0 = s.availLeft || 0, t0 = s.availTop || 0;
    look.rect = { width, height, left: fit(window.screenX + (W - width) / 2, l0, l0 + s.availWidth - width), top: fit(window.screenY + (H - height) / 2, t0, t0 + s.availHeight - height) };
  }
  return look;
}

/* Asks the add-on to open the window and waits for its answer. A short note says so if it takes more than a moment. */
async function openWrite(endpoint, payload, onDone) {
  const bb = S.st.betterbird || {};
  if (bb.connected && !bb.compose_ready) throw new Error(addonProblem(bb));
  if (openWrite.busy) throw new Error('Betterbird is still opening the last message. Try again in a moment.');
  openWrite.busy = true;
  try { return await waitWrite(await api(endpoint, { body: { ...payload, look: writeLook() } }), onDone); } finally { openWrite.busy = false; }
}
async function waitWrite(r, onDone) {
  const t0 = Date.now(); let told = false;
  for (let i = 0; Date.now() - t0 < 130000; i++) {
    await new Promise(res => setTimeout(res, i < 20 ? 250 : 1000));
    const st = await api('reply/status?id=' + encodeURIComponent(r.id));
    if (st.state === 'done') { if (st.message !== OPENED) toast(st.message, true); await onDone?.(st); return st; }
    if (st.state === 'failed' || st.state === 'gone') throw new Error(st.message);
    if (!told && Date.now() - t0 > 2500) { told = true; toast('Opening Betterbird\'s write window…'); }
  }
  throw new Error('Betterbird has not answered. Is it running with the add-on?');
}
const sigOf = acct => { const r = S.st.settings.reply || {}, x = (r.signatures || {})[acct]; return (x != null && String(x).trim() ? x : r.signature || '').trim(); };

/* Reply, Reply all and Forward: straight to Betterbird's window, with your signature. */
function writeNow(kind, m) {
  if (openWrite.busy) return;             // a double click opens one window
  const sig = sigOf(m.account);
  return openWrite('reply', { id: m.id, kind, from: m.alias || '', body: sig ? '\n\n' + sig : '' });
}

/* New message: who from and who to, then Betterbird's window opens with that filled in. o: { to: [addresses] } */
async function writeNew(o = {}) {
  const bb = S.st.betterbird || {}, acct = curProfile() || firstProfile() || '';
  const mine = acct ? (await api('my-addresses?account=' + encodeURIComponent(acct)).catch(() => ({ senders: [] }))).senders : [];
  const list = (bb.identities || []).map(x => x.email), names = Object.fromEntries((bb.identities || []).map(x => [x.email, x.name]));
  const all = list.length ? list : mine;      // the add-on says what Betterbird can send from; until it has, the addresses of this profile
  let last = ''; try { last = localStorage.getItem('writeFrom') || ''; } catch (e) {}
  const start = mine.find(x => all.includes(x)) || (all.includes(last) ? last : all[0] || '');
  const from = h('select', { 'aria-label': 'Send from' }, all.map(x => h('option', { value: x, selected: x === start }, names[x] ? `${names[x]} <${x}>` : x)), all.length ? null : h('option', { value: '' }, "Betterbird's default address"));
  const ins = {}, rows = {};
  for (const [k, label] of [['to', 'To'], ['cc', 'Cc'], ['bcc', 'Bcc']]) {
    ins[k] = addrInput(() => acct, null, label);
    rows[k] = h('div', { class: 'cmp-row', hidden: k !== 'to' }, h('label', {}, label), ins[k].el);
  }
  ins.to.set(o.to);
  const links = h('div', { class: 'cmp-links' }, ['cc', 'bcc'].map(k => h('a', { onclick: e => { rows[k].hidden = false; e.target.remove(); ins[k].focus(); } }, k === 'cc' ? 'Cc' : 'Bcc')));
  const problem = bb.connected ? (bb.compose_ready ? '' : addonProblem(bb)) : 'Betterbird is not connected. Open it with the Email Sorter add-on first.';
  const go = async () => {
    const lists = ['to', 'cc', 'bcc'].map(k => ins[k].list());
    if (Object.values(ins).some(x => x.anyBad())) throw new Error('One of the addresses (in red) is not valid. Fix or remove it.');
    if (!lists.flat().length) { ins.to.focus(); throw new Error('Type who it goes to.'); }
    if (lists.flat().length > 20) throw new Error('At most 20 recipients per message.');
    try { localStorage.setItem('writeFrom', from.value); } catch (e) {}
    const sig = sigOf(acct);
    await openWrite('compose', { account: acct, from: from.value, to: lists[0].join(', '), cc: lists[1].join(', '), bcc: lists[2].join(', '), body: sig ? '\n\n' + sig : '' });
  };
  const M = modal('New message', h('div', { class: 'col' },
    h('div', { class: 'cmp-row' }, h('label', {}, 'From'), from), rows.to, rows.cc, rows.bcc, h('div', { class: 'cmp-row' }, h('span', {}), links),
    h('div', { class: 'small muted' }, 'Next, Betterbird\'s write window opens for the subject and the message. You press Send there.'),
    problem ? h('div', { class: 'small', style: 'color:var(--bad)' }, problem) : null),
    [{ label: 'Cancel' }, { label: 'Write', cls: 'primary write-go', run: go }], false, { sticky: true });
  M.box.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.defaultPrevented && e.target === ins.to.inp && !ins.to.inp.value.trim() && ins.to.list().length) { e.preventDefault(); M.box.querySelector('.write-go').click(); } });
  setTimeout(() => ins.to.focus(), 30);
  return M;
}

/* Continue a saved draft. A reply or forward draft needs the message it answers; if that is gone it is opened as a new message. */
async function composeDraft(d) {
  if (d.kind !== 'new' && d.ref_id) {
    try { const m = await api(`message?id=${d.ref_id}&remote=0`); return composer({ kind: d.kind, m, draft: d }); }
    catch (e) { toast('The message this draft answers is no longer here. Opening it as a new message.', true); }
  }
  return composer({ kind: 'new', draft: d });
}
