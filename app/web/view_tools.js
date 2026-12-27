/* Tools tab: digest, bulk clean (unsubscribe / remove from the app), duplicates and big attachments, backup, self-check.
   Nothing here changes your export folders, nor your mailbox unless you switched that on (view_changes.js). Every unsubscribe and every removal asks "are you sure" first. */
const TL = { sub: 'digest', clean: { q: '', min: 3, only_unsub: false } };
const bytesFmt = n => n > 1e9 ? (n / 1e9).toFixed(1) + ' GB' : n > 1e6 ? (n / 1e6).toFixed(1) + ' MB' : n > 1e3 ? Math.round(n / 1e3) + ' KB' : (n || 0) + ' B';
const acctQ = () => curProfile() ? 'account=' + encodeURIComponent(curProfile()) : '';

VIEWS.tools = async function () {
  const v = view(); v.innerHTML = '';
  const page = h('div', { class: 'col' });
  v.append(h('h1', {}, 'Tools'), h('div', { class: 'subtabs' }, [['digest', 'Digest'], ['clean', 'Bulk clean'], ['dupes', 'Duplicates & attachments'], ['backup', 'Backup'], ['check', 'Self-check'], ...(mailboxOn() || TL.sub === 'changes' ? [['changes', 'Mailbox changes']] : []), ...(S.st?.app?.edition === 'test' ? [['testlab', 'Test lab']] : [])].map(([id, l]) =>
    h('button', { class: TL.sub === id ? 'on' : '', onclick: () => { TL.sub = id; VIEWS.tools(); } }, l))), page);
  if (TL.sub === 'testlab' && !window.toolTestlab) await new Promise((ok, no) => { const sc = document.createElement('script'); sc.src = 'view_testlab.js'; sc.onload = ok; sc.onerror = () => no(new Error('The test lab is not part of this edition.')); document.head.append(sc); });
  await ({ digest: toolDigest, clean: toolClean, dupes: toolDupes, backup: toolBackup, check: toolCheck, changes: toolChanges, testlab: window.toolTestlab }[TL.sub])(page);
};

/* ---------- digest ---------- */
async function toolDigest(page) {
  const d = await api('tools/digest?' + acctQ());
  const sec = (title, body) => h('div', { class: 'card col' }, h('h3', {}, title), body);
  const open = id => { S.mail.sel = id; S.mail.filter = {}; go('mail'); };
  page.append(h('div', { class: 'card col' },
    h('div', { class: 'row' }, h('h3', { style: 'margin:0' }, d.first ? 'Everything so far' : 'Since you last marked this as seen'), h('span', { class: 'spacer' }),
      h('button', { class: 'primary', onclick: guard(async () => { await api('tools/digest/seen', { body: { newest_id: d.newest_id } }); toast('Marked as seen'); VIEWS.tools(); }) }, 'Mark as seen')),
    h('div', {}, h('b', {}, fmt(d.new_total)), ' new email(s)' + (d.since ? ' since ' + new Date(d.since * 1000).toLocaleString() : ''),
      Object.entries(d.new).map(([a, n]) => h('span', { class: 'pill', style: 'margin-left:6px' }, `${pname(a)}: ${fmt(n)}`))),
    h('div', { class: 'small muted' }, d.schedule ? `Last automatic run: ${new Date(d.schedule.at * 1000).toLocaleString()}.` : 'Automatic import is off. Turn it on in Settings > Performance.', ` ${fmt(d.unsorted)} email(s) are still not sorted.`)));
  page.append(sec('Needs attention', d.risk.length ? h('ul', {}, d.risk.map(r => h('li', {}, lvPill(r.risk_level), ' ', h('a', { href: '#mail', onclick: () => open(r.id) }, r.subject || '(no subject)'), h('span', { class: 'muted' }, ` ${r.from_addr || ''}`)))) : h('div', { class: 'muted' }, 'No new urgent emails.')));
  page.append(sec('Bills and payments still open', d.bills.length ? h('ul', {}, d.bills.map(r => h('li', {}, h('a', { href: '#mail', onclick: () => open(r.id) }, r.subject || '(no subject)'), h('span', { class: 'muted' }, ` ${r.from_addr || ''} · ${when(r.ts)}`)))) : h('div', { class: 'muted' }, 'None found.')));
  page.append(sec('New categories', d.new_categories.length ? h('ul', {}, d.new_categories.map(c => h('li', {}, c.name, h('span', { class: 'muted' }, ` (${fmt(c.count)})`)))) : h('div', { class: 'muted' }, d.first ? 'Shown after the first time you mark the digest as seen.' : 'No new categories.')));
  page.append(sec('Busiest new senders', d.top_senders.length ? h('ul', {}, d.top_senders.map(c => h('li', {}, c.group_key || '(unknown)', h('span', { class: 'muted' }, ` (${fmt(c.n)})`)))) : h('div', { class: 'muted' }, 'Nothing new.')));
}

/* ---------- bulk clean ---------- */
function confirmModal(title, lines, danger, onYes, yesLabel, needTick) {
  const tick = needTick ? h('input', { type: 'checkbox' }) : null;
  const yes = { label: yesLabel || 'Yes, continue', cls: 'primary', run: async () => { if (tick && !tick.checked) { toast('Tick the box to confirm.', true); return false; } await onYes(); } };
  modal(title, h('div', { class: 'col' }, ...lines.map(l => typeof l === 'string' ? h('div', {}, l) : l), danger ? h('div', { class: 'alert lv2' }, h('b', {}, 'Are you sure? '), danger) : null,
    tick ? h('label', { class: 'row' }, tick, h('span', {}, 'Yes, I am sure')) : null), [{ label: 'Cancel' }, yes]);
}

async function toolClean(page) {
  const f = TL.clean;
  const q = h('input', { type: 'text', placeholder: 'Filter senders', value: f.q }), min = h('input', { type: 'number', min: 1, value: f.min, style: 'width:70px' });
  const un = h('input', { type: 'checkbox', checked: f.only_unsub });
  const go2 = () => { f.q = q.value; f.min = +min.value || 1; f.only_unsub = un.checked; VIEWS.tools(); };
  q.addEventListener('keydown', e => { if (e.key === 'Enter') go2(); }); min.addEventListener('change', go2); un.addEventListener('change', go2);
  page.append(h('div', { class: 'card col' }, h('p', { class: 'lead', style: 'margin:0' }, 'The noisiest senders first. "Remove from app" only hides their emails inside this app (your mailbox and export stay as they are) and you can restore them below. "Unsubscribe" only shows the sender\'s own unsubscribe option; you open it yourself after a confirmation.'),
    h('div', { class: 'row' }, q, h('label', { class: 'row' }, h('span', {}, 'At least'), min, h('span', {}, 'emails')), h('label', { class: 'row' }, un, h('span', {}, 'Only senders with an unsubscribe option')), h('button', { onclick: go2 }, 'Apply'))));
  const d = await api('tools/senders?' + new URLSearchParams({ account: curProfile(), q: f.q, min: f.min, only_unsub: f.only_unsub ? 1 : 0 }));
  const t = h('table', {}, h('tr', {}, ['Sender', 'Emails', 'Unread', 'Last', 'Size', ''].map(x => h('th', {}, x))));
  d.rows.forEach(r => t.append(h('tr', {},
    h('td', {}, h('b', {}, r.name || r.group_key), h('div', { class: 'small muted' }, r.group_key), r.category ? h('div', {}, chip(r.category)) : null),
    h('td', {}, fmt(r.n)), h('td', {}, fmt(r.unread || 0)), h('td', {}, when(r.last_ts)), h('td', {}, bytesFmt(r.bytes)),
    h('td', { style: 'white-space:nowrap' },
      r.unsub ? h('button', { class: 'small', onclick: guard(() => unsubFlow(r)) }, 'Unsubscribe…') : null, ' ',
      h('button', { class: 'small', onclick: () => { go('mail', { account: curProfile(), filter: { sender: r.group_key } }); } }, 'View'), ' ',
      h('button', { class: 'small', onclick: guard(() => removeFlow(r)) }, 'Remove from app…'),
      mailboxOn() && curProfile() ? [' ', h('button', { class: 'small', title: 'Moves this sender\'s emails to Trash in your real mailbox', onclick: guard(() => trashSender(r)) }, 'Delete in mailbox…')] : null))));
  page.append(d.rows.length ? h('div', { class: 'card', style: 'overflow:auto' }, t) : h('div', { class: 'empty' }, 'No senders match.'));
  const rm = await api('tools/removed?' + acctQ());
  if (rm.rows.length) {
    const total = rm.rows.reduce((n, r) => n + r.n, 0);
    const rt = h('table', {}, h('tr', {}, ['Hidden sender', 'Emails', ''].map(x => h('th', {}, x))));
    rm.rows.forEach(r => rt.append(h('tr', {}, h('td', {}, r.name || r.group_key, h('div', { class: 'small muted' }, r.group_key)), h('td', {}, fmt(r.n)),
      h('td', {}, h('button', { class: 'small', onclick: guard(async () => { await api('tools/restore', { body: { account: curProfile(), sender: r.group_key } }); await refresh(false); toast('Restored'); VIEWS.tools(); }) }, 'Restore')))));
    page.append(h('div', { class: 'card col' }, h('div', { class: 'row' }, h('h3', { style: 'margin:0' }, `Removed from the app (${fmt(total)})`), h('span', { class: 'spacer' }),
      h('button', { onclick: () => confirmModal('Erase hidden emails for good?', [`${fmt(total)} hidden email(s) will be erased from this app's database.`, 'Your export folder and mailbox are not touched, but a later import of the same export can bring them back.'],
        'This cannot be undone here.', async () => { await api('tools/purge', { body: { account: curProfile(), expect: total, confirm: true } }); await refresh(false); toast('Erased'); VIEWS.tools(); }, 'Erase for good', true) }, 'Erase for good…')), rt));
  }
}

async function unsubFlow(r) {
  const o = await api('tools/unsub?' + new URLSearchParams({ sender: r.group_key, account: curProfile() }));
  if (!o.options.length) { toast('This sender did not include a usable unsubscribe link.', true); return; }
  const rows = o.options.map(opt => {
    const host = opt.kind === 'web' ? (() => { try { return new URL(opt.url).host; } catch (e) { return opt.url; } })() : opt.url.replace(/^mailto:/i, '').split('?')[0];
    return h('div', { class: 'card col' }, h('div', {}, h('b', {}, opt.kind === 'web' ? 'Web page: ' : 'Email address: '), host), h('div', { class: 'small muted', style: 'word-break:break-all' }, opt.url),
      h('button', { onclick: () => confirmModal(opt.kind === 'web' ? 'Open the unsubscribe page?' : 'Start an unsubscribe email?',
        [`Sender: ${r.name || r.group_key} (${fmt(r.n)} emails)`, opt.kind === 'web' ? `This opens ${host} in a new tab. Only continue if you trust it; the page tells the sender your address is active.` : `This opens your default mail app with a message to ${host}. Nothing is sent until you press Send there.`],
        'You are about to contact the sender\'s system.', () => { if (opt.kind === 'web') window.open(opt.url, '_blank', 'noopener,noreferrer'); else location.href = opt.url; }, opt.kind === 'web' ? 'Yes, open it' : 'Yes, open the mail app', true) }, opt.kind === 'web' ? 'Open page…' : 'Open mail app…'));
  });
  modal(`Unsubscribe from ${r.name || r.group_key}`, h('div', { class: 'col' }, h('div', { class: 'muted' }, 'These come from the sender\'s own email. Nothing is contacted until you confirm.'), ...rows,
    o.one_click ? h('div', { class: 'small muted' }, 'This sender supports one-click unsubscribe; the page link above does it for you.') : null), [{ label: 'Close' }]);
}

async function removeFlow(r) {
  const p = await api('tools/remove/preview', { body: { account: curProfile(), sender: r.group_key } });
  if (!p.count) { toast('Nothing to remove.'); return; }
  confirmModal(`Remove ${fmt(p.count)} email(s) from the app?`, [`Sender: ${r.name || r.group_key} (${r.group_key})`,
    'They disappear from Mail, reports and counts. They are not deleted from your mailbox or export folder, and you can restore them on this page.'],
    `${fmt(p.count)} email(s) will be hidden.`, async () => { const res = await api('tools/remove', { body: { account: curProfile(), sender: r.group_key, expect: p.count, confirm: true } }); await refresh(false); toast(`${fmt(res.removed)} hidden`); VIEWS.tools(); }, 'Remove from app', true);
}

/* ---------- duplicates and big attachments ---------- */
async function toolDupes(page) {
  const [d, a] = await Promise.all([api('tools/duplicates?' + acctQ()), api('tools/attachments?' + acctQ())]);
  const open = id => { S.mail.sel = id; S.mail.filter = {}; go('mail'); };
  page.append(h('div', { class: 'card col' }, h('h3', {}, 'Duplicate emails'), h('p', { class: 'lead', style: 'margin:0' }, `Same Message-ID found more than once (for example in Proton, Gmail and Betterbird). ${fmt(d.extra_copies)} extra copies. This list only reports; nothing is removed.`),
    d.groups.length ? h('div', { style: 'overflow:auto' }, h('table', {}, h('tr', {}, ['Subject', 'Copies', 'Where'].map(x => h('th', {}, x))),
      d.groups.map(g => h('tr', {}, h('td', {}, h('a', { href: '#mail', onclick: () => open(g.rows[0].id) }, g.rows[0].subject || '(no subject)'), h('div', { class: 'small muted' }, g.rows[0].from_addr || '')),
        h('td', {}, g.count), h('td', {}, g.rows.map(r => h('span', { class: 'pill', style: 'margin-right:4px', title: r.folder }, `${pname(r.account)} / ${r.folder}`))))))) : h('div', { class: 'muted' }, 'No duplicates found.')));
  page.append(h('div', { class: 'card col' }, h('h3', {}, 'Largest emails with attachments'), h('p', { class: 'lead', style: 'margin:0' }, `${fmt(a.count)} emails with attachments, ${bytesFmt(a.bytes)} in total. The 100 biggest are listed. Report only.`),
    a.rows.length ? h('div', { style: 'overflow:auto' }, h('table', {}, h('tr', {}, ['Subject', 'From', 'Size', 'Date', 'Profile'].map(x => h('th', {}, x))),
      a.rows.map(r => h('tr', {}, h('td', {}, h('a', { href: '#mail', onclick: () => open(r.id) }, r.subject || '(no subject)')), h('td', {}, r.from_addr || ''), h('td', {}, bytesFmt(r.size)), h('td', {}, when(r.ts)), h('td', {}, pname(r.account)))))) : h('div', { class: 'muted' }, 'None.')));
}

/* ---------- backup and restore ---------- */
async function toolBackup(page) {
  const mode = h('select', {}, h('option', { value: 'full' }, 'With rules and filters: emails index with sorting results, your rules, settings, reply templates, and the generated reports/filters'),
    h('option', { value: 'raw' }, 'Raw database only: emails index without categories, rules or filters'));
  const p1 = h('input', { type: 'password', placeholder: 'Backup passphrase (8+ characters)', autocomplete: 'new-password' }), p2 = h('input', { type: 'password', placeholder: 'Repeat the passphrase', autocomplete: 'new-password' });
  page.append(h('div', { class: 'card col' }, h('h3', {}, 'Create a backup'),
    h('p', { class: 'lead', style: 'margin:0' }, 'The file is encrypted (AES-256) with a passphrase you choose. It never contains your emails\' files, your PIN or the Betterbird pairing code. Keep the passphrase safe: there is no way to recover it.'),
    h('label', { class: 'field' }, h('span', {}, 'What to include'), mode), p1, p2,
    h('button', { class: 'primary', onclick: guard(async () => {
      if (p1.value !== p2.value) throw new Error('The two passphrases differ.');
      const r = await fetch('/api/backup/create', { method: 'POST', headers: { 'X-Requested-With': 'sorter', 'Content-Type': 'application/json' }, body: JSON.stringify({ mode: mode.value, passphrase: p1.value }) });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || r.statusText);
      const blob = await r.blob(), a = h('a', { href: URL.createObjectURL(blob), download: (r.headers.get('Content-Disposition') || '').split('filename=')[1]?.replace(/"/g, '') || 'email-sorter.esbk' });
      document.body.append(a); a.click(); a.remove(); toast('Backup downloaded'); p1.value = p2.value = '';
    }) }, 'Create and download')));
  const file = h('input', { type: 'file', accept: '.esbk' }), pw = h('input', { type: 'password', placeholder: 'Passphrase of that backup' }), out = h('div', { class: 'col' });
  const hdr = extra => ({ 'X-Requested-With': 'sorter', 'X-Pass': encodeURIComponent(pw.value), ...extra });
  const rules = h('input', { type: 'checkbox', checked: true });
  page.append(h('div', { class: 'card col' }, h('h3', {}, 'Restore a backup'),
    h('p', { class: 'lead', style: 'margin:0' }, 'Replaces the email index for the profiles that exist here. A safety copy of the current state is saved in the backups folder first. Export folders are never touched.'),
    file, pw, h('button', { onclick: guard(async () => {
      const f = file.files[0]; if (!f) throw new Error('Choose a backup file first.');
      const r = await fetch('/api/backup/inspect', { method: 'POST', headers: hdr(), body: f }); const j = await r.json(); if (!r.ok) throw new Error(j.error);
      out.innerHTML = '';
      out.append(h('div', {}, h('b', {}, j.mode === 'full' ? 'With rules and filters' : 'Raw database only'), ` · made ${new Date(j.created * 1000).toLocaleString()} · app ${j.version || '?'} · ${fmt(j.counts.emails || 0)} emails · profiles: ${j.profiles.join(', ')}`),
        j.mode === 'full' ? h('label', { class: 'row' }, rules, h('span', {}, 'Also restore my rules, settings, reply templates and reports')) : null,
        h('button', { class: 'primary', onclick: () => confirmModal('Restore this backup?', [`${fmt(j.counts.emails || 0)} emails from ${new Date(j.created * 1000).toLocaleDateString()} replace the current index for: ${j.profiles.join(', ')}.`, 'A safety copy of the current state is saved first.'],
          'Your current sorting results' + (j.mode === 'full' && rules.checked ? ', rules and settings' : '') + ' will be replaced.', async () => {
            const rr = await fetch('/api/backup/restore', { method: 'POST', headers: hdr({ 'X-Confirm': '1', 'X-Rules': rules.checked ? '1' : '0' }), body: f }); const jj = await rr.json(); if (!rr.ok) throw new Error(jj.error);
            await refresh(false); toast(`Restored ${fmt(jj.emails)} emails` + (jj.skipped_unknown_profile ? `; ${fmt(jj.skipped_unknown_profile)} skipped (profile not set up here)` : '')); VIEWS.tools();
          }, 'Restore', true) }, 'Restore…'));
    }) }, 'Check this backup'), out));
}

/* ---------- self-check ---------- */
async function toolCheck(page) {
  const box = h('div', { class: 'col' });
  const run = guard(async () => {
    box.innerHTML = ''; box.append(h('div', { class: 'muted' }, 'Checking…'));
    const d = await api('tools/selfcheck'); box.innerHTML = '';
    const icon = { ok: '✓', warn: '!', fail: '✗' };
    d.checks.forEach(c => box.append(h('div', { class: 'card col', style: 'gap:2px' }, h('div', { class: 'row' }, h('span', { class: 'pill' + (c.status === 'fail' ? ' error' : '') }, icon[c.status] + ' ' + c.status), h('b', {}, c.title)),
      h('div', {}, c.detail), c.fix ? h('div', { class: 'small muted' }, 'Fix: ' + c.fix) : null)));
  });
  page.append(h('div', { class: 'card col' }, h('p', { class: 'lead', style: 'margin:0' }, 'Checks this computer\'s setup: database, folders, the Betterbird add-on and the local reply AI. It only reads state and sends nothing.'), h('div', {}, h('button', { class: 'primary', onclick: run }, 'Run the checks'))), box);
  run();
}
