/* Proton and Gmail tabs: choose the export, run the steps, see the categories. */
const STEPS = [
  ['import', '1  Import', 'Reads the export. Nothing in it is changed.', false],
  ['rules', '2  Rules and risk', 'Sorts with the built-in and your own rules, and flags urgent mail. No AI.', false],
  ['ai', '3  AI sort', 'Only for mail the rules could not place.', true],
  ['report', '4  Reports', 'Writes the markdown reports and the filters.', false],
];

function stepsCard(a) {
  const running = (S.st.running_all || []).find(k => k.startsWith(a + ':')), box = h('div', {});
  const quick = S.st.jobs[a + ':quick'];
  STEPS.forEach(([id, title, desc, ai]) => {
    const j = S.st.jobs[`${a}:${id}`] || {};
    const pct = j.total ? Math.min(100, Math.round(100 * j.done / j.total)) : (j.status === 'finished' ? 100 : 0);
    const isRunning = ['running', 'stopping'].includes(j.status) && running;
    let msg = j.message || desc;
    if (ai && !j.message) msg = `${fmt(S.st.ai.pending[a])} emails waiting. ` + desc;
    box.append(h('div', { class: 'step' },
      h('div', {}, h('b', {}, title), h('div', { class: 'small' }, j.status ? h('span', { class: 'pill ' + j.status }, j.status) : '')),
      h('div', {}, h('div', { class: 'meter' }, h('i', { style: `width:${pct}%` })), h('div', { class: 'msg', title: msg }, msg)),
      h('button', { class: 'small', disabled: !!running, onclick: guard(async () => { await api('run', { body: { account: a, step: id } }); await refresh(); VIEWS[S.tab](); }) }, ai ? 'Run AI' : 'Run')));
  });
  return box;
}

const KIND_HELP = {
  proton: ['Your Proton export', 'Choose the folder made by the Proton Export Tool. It holds the .eml files and a .metadata.json beside each one.'],
  gmail: ['Your Gmail Takeout', 'Choose the Takeout folder (or one .mbox file). In Google Takeout, pick only Mail. The .mbox files are inside the Mail folder.'],
  outlook: ['Your Outlook mail', 'Mail arrives through Betterbird (Settings > Betterbird), or choose a folder of .eml / .mbox files exported from Outlook. A .pst file must be converted first.'],
  imap: ['Betterbird / other mail', 'Mail arrives through the Betterbird add-on (Settings > Betterbird). You can also choose a folder of .eml / .mbox files instead.'],
};

function sourceCard(a) {
  const d = S.st.accounts[a], src = d.source, [title, help] = KIND_HELP[d.kind] || KIND_HELP.imap;
  const fed = ['outlook', 'imap'].includes(d.kind);
  return h('div', { class: 'card' },
    h('div', { class: 'row' }, h('h3', {}, '1. ' + title), h('div', { class: 'spacer' }), h('button', { class: 'small', onclick: () => profileModal(a) }, 'Edit profile')),
    h('p', { class: 'lead' }, help),
    h('div', { class: 'row', style: 'flex-wrap:nowrap' },
      h('input', { type: 'text', readonly: true, value: src, placeholder: fed ? 'No folder (using Betterbird sync)' : 'No folder chosen yet' }),
      h('button', { onclick: () => pickFolder(src, guard(async p => { await api('profiles/' + a, { method: 'PUT', body: { ...S.st.settings.profiles.find(x => x.id === a), source: p } }); await refresh(false); VIEWS.profiles(); }), 'Open the folder that holds your export. It is only read, never changed.') }, 'Choose…'),
      src ? h('button', { class: 'ghost', title: 'Forget this folder', onclick: guard(async () => { await api('profiles/' + a, { method: 'PUT', body: { ...S.st.settings.profiles.find(x => x.id === a), source: '' } }); await refresh(false); VIEWS.profiles(); }) }, '✕') : null),
    fed && !src ? h('div', { class: 'small muted', style: 'margin-top:8px' }, `Mail pushed from Betterbird is kept in ${d.effective_source}.`) : null,
    h('div', { class: 'small muted', style: 'margin-top:8px' }, 'Read-only. The app keeps its own copy of what it learns in data/sorter.db and refuses to put it inside an export folder.'),
    (S.st.settings.profiles.find(x => x.id === a).addresses || []).length ? h('div', { class: 'small muted', style: 'margin-top:6px' }, 'Addresses: ' + S.st.settings.profiles.find(x => x.id === a).addresses.join(', ')) : null);
}

function profileModal(id) {
  const cur = id ? S.st.settings.profiles.find(p => p.id === id) : { name: '', kind: 'gmail', source: '', addresses: [] };
  const name = h('input', { type: 'text', value: cur.name, placeholder: 'For example: Gmail (work)' });
  const kind = h('select', {}, Object.entries(S.st.kinds).map(([k, l]) => h('option', { value: k, selected: k === cur.kind }, l)));
  const addr = h('input', { type: 'text', value: (cur.addresses || []).join(', '), placeholder: 'me@gmail.com, me.old@gmail.com' });
  modal(id ? 'Edit profile' : 'Add profile', h('div', { class: 'col' },
    h('label', { class: 'field' }, h('span', {}, 'Name'), name), h('label', { class: 'field' }, h('span', {}, 'Provider'), kind),
    h('label', { class: 'field' }, h('span', {}, 'Email addresses of this mailbox'), addr),
    h('div', { class: 'small muted' }, 'Addresses are used to link profiles: if one profile\'s mail mentions another profile\'s address, they are linked. Addresses most mail was sent to are also found automatically. For Betterbird accounts they decide which profile the mail goes to.'),
    id ? h('div', { class: 'small muted' }, 'Changing the provider only matters for the next import and for which rules and filter format are used.') : null),
    [{ label: 'Cancel' }, { label: id ? 'Save' : 'Add profile', cls: 'primary', run: async () => {
      const body = { name: name.value, kind: kind.value, addresses: addr.value, source: cur.source };
      const res = id ? await api('profiles/' + id, { method: 'PUT', body }) : await api('profiles', { body });
      await refresh(false); if (!id) { await api('settings', { body: { profile: res.id } }); await refresh(false); } drawSwitcher(); VIEWS.profiles(); } }]);
}

function overview() {
  const v = view(); v.innerHTML = '';
  const rows = profs().map(p => { const d = S.st.accounts[p.id] || {}; const pct = d.total ? Math.round(100 * (d.total - d.unsorted) / d.total) : 0;
    return h('div', { class: 'card row', style: 'flex-wrap:nowrap;margin-top:10px' },
      h('div', { style: 'flex:1;min-width:0' }, h('div', {}, h('b', {}, p.name), '  ', h('span', { class: 'pill' }, S.st.kinds[p.kind])),
        h('div', { class: 'small muted' }, `${fmt(d.total)} emails · ${pct}% sorted · ${fmt(d.risk_open)} urgent` + (p.addresses.length ? ' · ' + p.addresses.join(', ') : '')),
        (d.aliases || []).length > 1 ? h('div', { class: 'small', style: 'margin-top:4px' }, h('b', {}, d.alias_primary || 'Main address'),
          (d.aliases || []).filter(x => x.address !== d.alias_primary).slice(0, 6).map(x => h('div', { class: 'muted', style: 'padding-left:14px' }, `↳ ${x.address} · ${fmt(x.count)}`)),
          d.aliases.length > 7 ? h('div', { class: 'muted', style: 'padding-left:14px' }, `↳ and ${d.aliases.length - 7} more`) : null) : null),
      h('button', { class: 'small', onclick: guard(async () => { await api('settings', { body: { profile: p.id } }); await refresh(false); drawSwitcher(); VIEWS.profiles(); }) }, 'Open'),
      h('button', { class: 'small', onclick: () => profileModal(p.id) }, 'Edit'),
      h('button', { class: 'small danger', onclick: () => modal(`Delete "${p.name}"?`, 'Removes this profile and what the app learned about its mail. Your export folder and original mail are not touched.',
        [{ label: 'Cancel' }, { label: 'Delete profile', cls: 'primary', run: async () => { await api('profiles/' + p.id, { method: 'DELETE' }); await refresh(false); drawSwitcher(); VIEWS.profiles(); } }]) }, 'Delete')); });
  v.append(h('div', { class: 'page' }, h('div', { class: 'row', style: 'margin-bottom:6px' }, h('h2', {}, 'Profiles'), h('div', { class: 'spacer' }), h('button', { class: 'primary', onclick: () => profileModal() }, 'Add profile…')),
    h('p', { class: 'lead' }, 'One profile per mailbox: Proton, several Gmail accounts, Outlook, or whatever Betterbird syncs. Use the profile picker at the left of the top bar to view one profile or all of them.'), rows,
    h('div', { class: 'card', style: 'margin-top:14px' }, h('h3', {}, 'Totals'), h('div', { class: 'stats' },
      h('div', { class: 'stat' }, h('b', {}, fmt(sumAcc('total'))), h('span', {}, 'emails')), h('div', { class: 'stat' }, h('b', {}, fmt(sumAcc('unsorted'))), h('span', {}, 'not sorted')),
      h('div', { class: 'stat', style: 'color:var(--bad)' }, h('b', {}, fmt(sumAcc('risk_open'))), h('span', {}, 'urgent'))))));
}

function statsCard(a) {
  const d = S.st.accounts[a], sorted = d.total - d.unsorted, pct = d.total ? Math.round(100 * sorted / d.total) : 0, bs = d.by_source;
  return h('div', { class: 'card' }, h('h3', {}, 'Progress'),
    h('div', { class: 'stats' },
      h('div', { class: 'stat' }, h('b', {}, fmt(d.total)), h('span', {}, 'imported')),
      h('div', { class: 'stat' }, h('b', {}, pct + '%'), h('span', {}, `sorted (${fmt(sorted)})`)),
      h('div', { class: 'stat' }, h('b', {}, fmt((bs.rule || 0) + (bs.user || 0))), h('span', {}, 'by rules')),
      h('div', { class: 'stat' }, h('b', {}, fmt(bs.ai || 0)), h('span', {}, 'by AI')),
      h('div', { class: 'stat' }, h('b', {}, fmt(d.unsorted)), h('span', {}, 'not sorted')),
      h('div', { class: 'stat', style: d.risk_open ? 'color:var(--bad)' : '' }, h('b', {}, fmt(d.risk_open)), h('span', {}, 'urgent'))),
    h('div', { class: 'meter' }, h('i', { style: `width:${pct}%` })));
}

function treeCard(a) {
  const d = S.st.accounts[a], max = Math.max(1, ...d.categories.map(c => c.count));
  const tree = h('div', { class: 'tree' });
  d.categories.forEach(c => {
    const el = h('div', { class: 'cat' + (S.ui['open:' + a + c.category] ? ' open' : '') },
      h('div', { class: 'head', onclick: e => { if (e.target.closest('.link')) return; el.classList.toggle('open'); S.ui['open:' + a + c.category] = el.classList.contains('open'); } },
        h('span', { class: 'caret' }, '▸'), h('b', {}, c.category), h('span', { class: 'num' }, fmt(c.count)),
        h('div', { class: 'bar' }, h('i', { style: `width:${100 * c.count / max}%` }))),
      h('div', { class: 'subs' },
        h('div', { class: 'sub', onclick: () => go('mail', { account: a, filter: { category: c.category } }) }, h('span', { class: 'link' }, 'Open all in Mail →'), h('span', {}), h('span', {})),
        c.subs.map(s => h('div', { class: 'sub', onclick: () => go('mail', { account: a, filter: { category: c.category, sub: s.sub } }) }, h('span', {}, s.sub), h('span', { class: 'num' }, fmt(s.count)),
          h('div', { class: 'bar' }, h('i', { style: `width:${100 * s.count / c.count}%` }))))));
    tree.append(el);
  });
  if (d.unsorted) tree.append(h('div', { class: 'cat' }, h('div', { class: 'head', onclick: () => go('mail', { account: a, filter: { unsorted: '1' } }) }, h('span', {}), h('i', {}, 'Not sorted yet'), h('span', { class: 'num' }, fmt(d.unsorted)), h('span', {}))));
  return h('div', { class: 'card' }, h('div', { class: 'row' }, h('h3', {}, 'Categories and subcategories'), h('div', { class: 'spacer' }),
    h('button', { class: 'small', onclick: () => go('reports', { file: `CATEGORIES-${a}.md` }) }, 'As markdown')),
    d.categories.length ? tree : h('div', { class: 'empty' }, 'Nothing sorted yet. Choose an export and press Quick run.'));
}

async function labelCard(a) {
  const labels = await api('labels?account=' + a);
  const sys = /^(inbox|sent|spam|trash|drafts|starred|important|unread|opened|chat|category .*|archived|all mail.*)$/i;
  const card = h('div', { class: 'card' }, h('h3', {}, 'Labels already in this export'),
    h('p', { class: 'lead' }, 'Gmail labels you made are strong hints. "Make rule" turns a label into a sorting rule.'));
  const mine = labels.filter(l => !sys.test(l.label));
  card.append(mine.length ? h('table', {}, h('tr', {}, h('th', {}, 'Label'), h('th', { class: 'num' }, 'Emails'), h('th', {})),
    mine.slice(0, 40).map(l => h('tr', {}, h('td', {}, l.label), h('td', { class: 'num' }, fmt(l.count)),
      h('td', {}, h('button', { class: 'small', onclick: () => ruleModal({ account: a, prefill: { labels_any: [l.label] }, title: `Rule for label "${l.label}"` }) }, 'Make rule'))))) : h('div', { class: 'muted' }, 'No custom labels found yet.'));
  return card;
}

function metaCard(a) {
  const keys = S.st.meta_keys[a] || {}, names = Object.keys(keys);
  return h('div', { class: 'card' }, h('h3', {}, 'What the .metadata.json files contain'),
    h('p', { class: 'lead' }, 'The app reads Proton\'s JSON for labels, folder, read state and time. These field names were found in your export, so you can check them.'),
    names.length ? h('div', { class: 'row' }, names.map(k => h('span', { class: 'pill' }, `${k} · ${fmt(keys[k])}`))) : h('div', { class: 'muted' }, 'Run the import to see them.'));
}

async function aliasCard(a) {
  const card = h('div', { class: 'card' });
  const o = await api('aliases?account=' + encodeURIComponent(a));
  const call = async (body, msg) => { await api('aliases/config', { body: { account: a, ...body } }); if (msg) toast(msg); S.ui['aliases:' + a] = null; await refresh(false); drawSwitcher(); VIEWS.profiles(); };
  const main = o.aliases.find(i => i.address === o.primary), rest = o.aliases.filter(i => i.address !== o.primary);
  const kindName = { listed: 'you listed it', seen: 'named in the mail headers', domain: 'on your own domain', plus: '+tag address', detected: 'most mail was sent to it' };
  const row = (i, nested) => h('div', { class: 'alias-row' + (nested ? ' nested' : '') },
    h('div', { class: 'who' }, nested ? h('span', { class: 'arrow' }, '↳') : null, h('b', {}, i.address), i.note ? h('span', { class: 'muted small' }, '  ' + i.note) : null,
      h('div', { class: 'small muted' }, `${kindName[i.kind] || ''}${i.last ? ' · last mail ' + new Date(i.last * 1000).toLocaleDateString() : ''}` + (i.categories.length ? ' · mostly ' + i.categories.slice(0, 2).map(c => c[0]).join(', ') : '') + (i.senders.length ? ' · from ' + i.senders.slice(0, 2).map(c => c[0]).join(', ') : ''))),
    h('span', { class: 'num' }, fmt(i.count)),
    h('div', { class: 'row', style: 'gap:4px;flex-wrap:nowrap' },
      h('button', { class: 'small', disabled: !i.count, onclick: () => go('mail', { account: a, filter: { alias: i.address, all: '1' } }) }, 'Open'),
      h('button', { class: 'small ghost', title: 'Add a note, make it the main address, or say it is not an alias', onclick: () => aliasModal(i) }, '…')));
  function aliasModal(i) {
    const note = h('input', { type: 'text', value: i.note || '', placeholder: 'For example: used for online shops' });
    modal(i.address, h('div', { class: 'col' }, h('label', { class: 'field' }, h('span', {}, 'Note'), note),
      h('div', { class: 'small muted' }, 'A note is only for you. "Not an alias" removes the address from this list; its emails are no longer tied to it.')),
      [{ label: 'Not an alias', run: async () => { await call({ ignore: [...o.ignored, i.address], add: o.added.filter(x => x !== i.address) }, 'Removed from the list'); } },
        ...(i.address !== o.primary ? [{ label: 'Make main address', run: async () => { await call({ primary: i.address }, 'Main address changed'); } }] : []),
        { label: 'Save note', cls: 'primary', run: async () => { await call({ notes: { ...o.notes, [i.address]: note.value } }); } }]);
  }
  function addModal() {
    const inp = h('input', { type: 'text', placeholder: 'shop.me@pm.me, me@mydomain.com' });
    modal('Add alias', h('div', { class: 'col' }, h('label', { class: 'field' }, h('span', {}, 'Address(es)'), inp),
      h('div', { class: 'small muted' }, 'Use this for an address the app could not work out by itself. Emails already imported are re-checked.')),
      [{ label: 'Cancel' }, { label: 'Add', cls: 'primary', run: async () => { const list = inp.value.split(/[,\s]+/).filter(x => x.includes('@')); if (!list.length) throw new Error('Type an address'); await call({ add: [...o.added, ...list], ignore: o.ignored.filter(x => !list.includes(x.toLowerCase())) }, 'Added'); } }]);
  }
  card.append(h('div', { class: 'row' }, h('h3', {}, 'Aliases'), h('div', { class: 'spacer' }),
    h('button', { class: 'small', onclick: guard(async () => { await api('aliases/scan', { body: { account: a } }); await refresh(false); drawSwitcher(); toast('Aliases checked'); VIEWS.profiles(); }) }, 'Check again'),
    h('button', { class: 'small', onclick: addModal }, 'Add alias…'),
    h('button', { class: 'small', onclick: () => go('reports', { file: `ALIASES-${a}.md` }) }, 'As markdown')),
    h('p', { class: 'lead' }, 'Addresses that deliver to this mailbox, listed under the main address. Found from the "sent to" details of each email.'));
  if (!o.aliases.length) {
    card.append(h('div', { class: 'muted' }, o.pending ? 'Press "Check again" to read who each email was sent to.' : 'None found yet. Import mail and run the rules, or list your addresses on the profile.'));
  } else {
    if (main) card.append(row(main, false)); else if (o.primary) card.append(h('div', { class: 'alias-row' }, h('div', { class: 'who' }, h('b', {}, o.primary), h('div', { class: 'small muted' }, 'main address, no mail traced to it')), h('span', { class: 'num' }, '0'), h('span', {})));
    rest.forEach(i => card.append(row(i, true)));
    if (o.unassigned) card.append(h('div', { class: 'small muted', style: 'margin-top:8px' }, `${fmt(o.unassigned)} emails could not be tied to one of your addresses (mailing lists, BCC, or the address is unknown). `,
      h('a', { href: '#mail', onclick: () => go('mail', { account: a, filter: { noalias: '1', all: '1' } }) }, 'Show them')));
  }
  if (o.ignored.length) card.append(h('div', { class: 'small muted', style: 'margin-top:6px' }, 'Not aliases: ' + o.ignored.join(', '), ' ',
    h('a', { href: '#', onclick: e => { e.preventDefault(); call({ ignore: [] }, 'Restored'); } }, 'Restore all')));
  return card;
}

async function servicesCard(a) {
  const card = h('div', { class: 'card' });
  const o = await api('services?account=' + encodeURIComponent(a));
  const al = await api('aliases?account=' + encodeURIComponent(a)).catch(() => ({ aliases: [] }));
  const F = S.ui['svc:' + a] = S.ui['svc:' + a] || { alias: '', q: '', strict: false };
  const conf = { signup: ['Signed up', 'finished'], activity: ['Account mail', ''], grant: ['Provider alert', ''] };
  const provName = { google: 'Google', apple: 'Apple', facebook: 'Facebook', github: 'GitHub', microsoft: 'Microsoft' };
  const body = h('div', {});
  const draw = () => {
    body.innerHTML = '';
    const list = o.items.filter(i => (!F.strict || i.confidence === 'signup') && (!F.alias || (i.aliases || []).includes(F.alias) || i.alias === F.alias) &&
      (!F.q || (i.name + ' ' + i.domain).toLowerCase().includes(F.q.toLowerCase())));
    if (!list.length) { body.append(h('div', { class: 'muted' }, o.items.length ? 'Nothing matches the filter.' : (o.at ? 'No accounts found in this mailbox yet.' : 'Not scanned yet. Press "Scan".'))); return; }
    body.append(h('table', {}, h('tr', {}, h('th', {}, 'Service'), h('th', {}, 'Evidence'), h('th', {}, 'Since'), h('th', {}, 'Address used'), h('th', {}, 'Signs in with'), h('th', {})),
      list.map(i => h('tr', {},
        h('td', {}, h('b', {}, i.name), i.domain ? h('div', { class: 'small muted' }, i.domain) : null),
        h('td', {}, h('span', { class: 'pill ' + conf[i.confidence][1], title: i.signup_subject || '' }, conf[i.confidence][0]), i.signup_subject ? h('div', { class: 'small muted', style: 'max-width:240px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap' }, i.signup_subject) : null),
        h('td', {}, i.first ? new Date(i.first * 1000).toLocaleDateString() : '-'),
        h('td', { class: 'small' }, i.alias || '-'),
        h('td', {}, i.methods.length ? i.methods.map(m => h('div', { class: 'small', title: m.how + (m.probable ? '. Matched by the service name, so it is a likely link, not a certain one.' : '') },
          h('span', { class: 'pill' }, provName[m.provider] || m.provider), ' ', m.via ? (m.probable ? 'likely ' : '') + '→ ' + pname(m.via) : h('span', { class: 'muted' }, m.provider === 'apple' ? 'private relay address' : 'which account is not named'))) : h('span', { class: 'muted small' }, '-')),
        h('td', {}, h('div', { class: 'row', style: 'gap:4px;flex-wrap:nowrap' },
          i.signup_id ? h('button', { class: 'small', onclick: () => go('mail', { account: i.confidence === 'grant' ? (i.methods[0]?.via || a) : a, filter: i.domain ? { sender: i.domain, all: '1' } : { all: '1' }, sel: i.signup_id }) }, 'Open email') : null,
          i.domain ? h('button', { class: 'small ghost', title: 'All mail from this service', onclick: () => go('mail', { account: a, filter: { sender: i.domain, all: '1' } }) }, `All ${fmt(i.count)}`) : null))))));
  };
  const aliasSel = h('select', { style: 'width:auto;max-width:280px', onchange: e => { F.alias = e.target.value; draw(); } }, h('option', { value: '' }, 'All addresses'),
    al.aliases.filter(x => x.count).map(x => h('option', { value: x.address, selected: x.address === F.alias }, x.address)));
  const q = h('input', { type: 'search', style: 'width:auto;flex:1;min-width:160px;max-width:300px', placeholder: 'Find a service…', value: F.q, oninput: e => { F.q = e.target.value; draw(); } });
  const strict = h('input', { type: 'checkbox', checked: F.strict, onchange: e => { F.strict = e.target.checked; draw(); } });
  const sign = {}; o.items.forEach(i => i.methods.forEach(m => { sign[m.provider] = (sign[m.provider] || 0) + 1; }));
  card.append(h('div', { class: 'row' }, h('h3', {}, `Accounts linked to this email (${fmt(o.items.length)})`), h('div', { class: 'spacer' }),
    h('button', { class: 'small', onclick: guard(async () => { await api('services/scan', { body: { account: a } }); toast('Accounts scanned'); VIEWS.profiles(); }) }, 'Scan'),
    h('button', { class: 'small', onclick: () => go('reports', { file: `ACCOUNTS-${a}.md` }) }, 'As markdown')),
    h('p', { class: 'lead' }, 'Services you signed up to, found from welcome, verification and account emails. "Signs in with" shows services that use a Google, Apple, Facebook or GitHub login, from the service\'s own mail or a provider alert such as Google\'s "was granted access to your Google Account".'),
    Object.keys(sign).length ? h('div', { class: 'row', style: 'margin-bottom:6px' }, Object.entries(sign).map(([k, n]) => h('span', { class: 'pill' }, `${provName[k] || k} login · ${n}`))) : null,
    h('div', { class: 'row', style: 'margin-bottom:8px' }, q, aliasSel, h('label', { class: 'small' }, strict, ' signups only')));
  card.append(body); draw();
  return card;
}

async function accountView(a) {
  const v = view(); v.innerHTML = '';
  const d = S.st.accounts[a]; if (!d) return overview();
  const mine = (S.st.running_all || []).some(k => k.startsWith(a + ':')), canRun = !mine && !!d.effective_source;
  const page = h('div', { class: 'page' },
    h('div', { class: 'row', style: 'margin-bottom:14px' }, h('h2', {}, d.name), h('span', { class: 'pill' }, S.st.kinds[d.kind]), h('div', { class: 'spacer' }),
      h('button', { class: 'primary', disabled: !canRun, onclick: guard(async () => { await api('run', { body: { account: a, step: 'quick' } }); await refresh(); VIEWS.profiles(); }) }, 'Quick run (steps 1, 2, 4)'),
      h('button', { disabled: !mine, onclick: guard(async () => { await api('stop', { body: { account: a } }); toast('Stopping after this batch'); }) }, 'Stop')),
    sourceCard(a),
    h('div', { class: 'card', id: 'steps' }, h('h3', {}, '2. Run'), h('div', { id: 'steps-body' }, stepsCard(a))),
    statsCard(a), treeCard(a));
  if (d.total) page.append(await aliasCard(a), await servicesCard(a));
  if (d.kind === 'gmail') page.append(await labelCard(a)); else if (d.kind === 'proton') page.append(metaCard(a));
  v.append(page);
}
VIEWS.profiles = () => curProfile() ? accountView(curProfile()) : overview();
VIEWS['profiles:live'] = () => { const b = $('#steps-body'); if (b && curProfile()) { b.innerHTML = ''; b.append(stepsCard(curProfile())); } };
