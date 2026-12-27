/* Risk tab: urgent mail from every category, plus the Reports tab. */
VIEWS.risk = async function () {
  const F = S.ui.riskF ||= { account: '', level: '', type: '', days: '', ack: '' };
  F.account = curProfile(); F.alias = curAlias();
  const v = view(); v.innerHTML = '';
  if (S.ui.riskMode === 'breach') return riskBreaches(v, F);
  const qs = () => new URLSearchParams(Object.fromEntries(Object.entries(F).filter(([, x]) => x)));
  const r = await api('risk?' + qs());
  const sel = (key, opts) => h('select', { style: 'width:auto', onchange: e => { F[key] = e.target.value; VIEWS.risk(); } }, opts.map(([val, l]) => h('option', { value: val, selected: F[key] === val }, l)));
  const picked = new Set();
  const list = h('div', {}), reader = h('section', { class: 'reader' });
  const bulk = h('button', { class: 'small', disabled: true, onclick: guard(async () => { await api('risk/ack', { body: { ids: [...picked], ack: F.ack !== '1' } }); await refresh(); VIEWS.risk(); }) }, F.ack === '1' ? 'Mark unhandled' : 'Mark handled');
  const sync = () => { bulk.disabled = !picked.size; bulk.textContent = (F.ack === '1' ? 'Mark unhandled' : 'Mark handled') + (picked.size ? ` (${picked.size})` : ''); };
  r.rows.forEach(m => {
    const cb = h('input', { type: 'checkbox', onclick: e => { e.stopPropagation(); e.target.checked ? picked.add(m.id) : picked.delete(m.id); sync(); } });
    list.append(h('div', { class: 'risk-row', onclick: () => show(m.id) }, cb,
      h('div', { class: 'rr-main' },
        h('div', { class: 'rr-top' }, lvPill(m.risk_level), h('span', { class: 'rr-from' }, m.from_name || m.from_addr), h('span', { class: 'small muted rr-when' }, when(m.ts))),
        h('div', { class: 'rr-subj' }, m.subject || '(no subject)'),
        h('div', { class: 'cat', title: m.category ? `${m.category} / ${m.subcategory}` : '' }, (m.category ? `${m.category} / ${m.subcategory}` : 'not sorted') + ' · ' + pname(m.account)),
        m.risk_reasons ? h('div', { class: 'why' }, m.risk_reasons) : null)));
  });
  const opening = newestOnly();
  const show = id => opening(() => api('message?id=' + id), draw);
  function draw(m) {
    reader.innerHTML = ''; const f = h('iframe', { sandbox: 'allow-popups allow-popups-to-escape-sandbox', title: 'Message body' }); f.srcdoc = m.frame;
    reader.append(h('div', { class: 'alert lv' + m.risk_level }, h('b', {}, lvName[m.risk_level].toUpperCase()), h('span', {}, m.risk_reasons || '')),
      h('div', { class: 'meta' }, h('h2', {}, m.subject), h('div', {}, `${m.from_name || ''} <${m.from_addr}>`), h('div', { class: 'small muted' }, new Date(m.ts * 1000).toLocaleString()),
        h('div', { class: 'row', style: 'margin-top:8px' }, h('button', { class: 'small', onclick: guard(async () => { await api('risk/ack', { body: { ids: [m.id], ack: !m.risk_ack } }); await refresh(); VIEWS.risk(); }) }, m.risk_ack ? 'Mark unhandled' : 'Mark handled'),
          h('button', { class: 'small', onclick: () => go('mail', { account: m.account, alias: curAlias(), filter: { sender: m.group_key } }) }, 'Open in Mail'))), f);
  }
  const typeOpts = [['', 'All types'], ...Object.entries(r.types).sort((a, b) => b[1] - a[1]).map(([t, n]) => [t, `${r.type_labels[t] || t} (${n})`])];
  v.append(h('div', { class: 'split' }, h('section', {},
    h('div', { class: 'pane-head', style: 'flex-wrap:wrap;position:sticky;top:0;background:var(--panel);z-index:2' }, riskModeTabs(),
      h('span', { class: 'muted small' }, `${fmt(r.levels[3] || 0)} critical · ${fmt(r.levels[2] || 0)} high · ${fmt(r.levels[1] || 0)} medium`), h('div', { class: 'spacer' }),
       sel('level', [['', 'All levels'], ['3', 'Critical'], ['2', 'High'], ['1', 'Medium']]), sel('type', typeOpts),
      sel('days', [['', 'Any date'], ['7', 'Last 7 days'], ['30', 'Last 30 days'], ['90', 'Last 90 days']]), sel('ack', [['', 'Open'], ['1', 'Handled']]), bulk),
    r.rows.length ? list : h('div', { class: 'empty' }, 'Nothing urgent here. Import and sort mail first, or change the filters.'),
    r.total > r.rows.length ? h('div', { class: 'empty small' }, `Showing the first ${r.rows.length} of ${fmt(r.total)}. Narrow the filters to see the rest.`) : null),
    reader));
  reader.append(h('div', { class: 'empty' }, 'Risk checks run on every email whatever its category: account closures, sign-ins, bills, fraud, expiry, legal notices and more. Junk, spam and trash are skipped (Settings > General).'));
  sync();
};
VIEWS['risk:done'] = () => {};

VIEWS.reports = async function () {
  const v = view(); v.innerHTML = '';
  const files = await api('reports'); const cur = S.ui.file || files.find(f => f === `FILTERS-${curProfile()}.md`) || files.find(f => f.startsWith('FILTERS')) || files[0];
  const left = h('div', { class: 'card col', style: 'align-self:start' }, h('h3', {}, 'Files'), files.length ? files.map(f => h('button', { class: f === cur ? 'primary' : '', style: 'text-align:left', onclick: () => { S.ui.file = f; VIEWS.reports(); } }, f)) : h('div', { class: 'muted' }, 'No reports yet. Run step 4 on the Profiles tab.'),
    h('button', { onclick: guard(async () => { for (const a of pids()) if (S.st.accounts[a].total) await api('run', { body: { account: a, step: 'report' } }).catch(() => {}); toast('Writing reports'); }) }, 'Refresh reports'));
  const right = h('div', { class: 'card md' });
  v.append(h('div', { class: 'page', style: 'display:grid;grid-template-columns:240px minmax(0,1fr);gap:14px' }, left, right));
  if (!cur) return right.append(h('div', { class: 'empty' }, 'Nothing to show yet.'));
  const r = await api('report?name=' + encodeURIComponent(cur));
  right.append(h('div', { class: 'row', style: 'margin-bottom:8px' }, h('span', { class: 'mono muted' }, 'output/' + cur), h('div', { class: 'spacer' }),
    h('button', { class: 'small', onclick: () => navigator.clipboard.writeText(r.text).then(() => toast('Copied')) }, 'Copy all'),
    h('a', { href: '/api/report/download?name=' + encodeURIComponent(cur), download: cur }, h('button', { class: 'small' }, 'Download'))));
  if (cur.endsWith('.xml')) right.append(h('p', { class: 'muted' }, 'Import this file in Gmail (for the right account): Settings > See all settings > Filters and Blocked Addresses > Import filters.'), h('pre', {}, r.text));
  else { const d = h('div', { html: md(r.text) }); right.append(d); d.querySelectorAll('pre').forEach(p => p.querySelector('.copy').onclick = () => navigator.clipboard.writeText(p.querySelector('code').textContent).then(() => toast('Copied'))); }
};
VIEWS['reports:done'] = () => VIEWS.reports();

function riskModeTabs() {
  const b = (mode, label) => h('button', { class: 'small' + ((S.ui.riskMode || 'urgent') === mode ? ' primary' : ''), onclick: () => { S.ui.riskMode = mode; VIEWS.risk(); } }, label);
  return h('div', { class: 'row', style: 'gap:4px' }, b('urgent', 'Urgent'), b('breach', 'Data breach notices'));
}

/* Data breach notices: emails that tell you a company was breached, grouped by company. Read-only. */
async function riskBreaches(v, F) {
  const B = S.ui.breachF ||= { days: '', ack: '0' };
  const qs = new URLSearchParams({ account: F.account || '', alias: F.alias || '', days: B.days, ack: B.ack });
  const r = await api('risk/breaches?' + qs);
  const list = h('div', {}), reader = h('section', { class: 'reader' });
  const sel = (key, opts) => h('select', { style: 'width:auto', onchange: e => { B[key] = e.target.value; VIEWS.risk(); } }, opts.map(([val, l]) => h('option', { value: val, selected: B[key] === val }, l)));
  const chip = (t, cls) => h('span', { class: 'chip', style: `margin:0 4px 4px 0;--h:${cls === 'soft' ? 150 : 25}` }, t);
  const mark = guard(async (ids, ack) => { await api('risk/ack', { body: { ids, ack } }); await refresh(); VIEWS.risk(); });
  const opening = newestOnly();
  const show = m => opening(() => api('message?id=' + m.id), draw);
  function draw(d) {
    reader.innerHTML = ''; const f = h('iframe', { sandbox: 'allow-popups allow-popups-to-escape-sandbox', title: 'Message body' }); f.srcdoc = d.frame;
    reader.append(h('div', { class: 'alert lv2' }, h('b', {}, 'CHECK BEFORE ACTING'), h('span', {}, 'Fake breach notices are a common scam. Do not use links or phone numbers in the email: open the company site yourself, and never send a password by reply.')),
      h('div', { class: 'meta' }, h('h2', {}, d.subject), h('div', {}, `${d.from_name || ''} <${d.from_addr}>`), h('div', { class: 'small muted' }, new Date(d.ts * 1000).toLocaleString()),
        h('div', { class: 'row', style: 'margin-top:8px' }, h('button', { class: 'small', onclick: () => mark([d.id], !d.risk_ack) }, d.risk_ack ? 'Mark unhandled' : 'Mark handled'),
          h('button', { class: 'small', onclick: () => go('mail', { account: d.account, alias: curAlias(), filter: { sender: d.group_key } }) }, 'Open in Mail'))), f);
  }
  r.groups.forEach(g => {
    const rows = r.rows.filter(m => g.ids.includes(m.id));
    const box = h('div', { class: 'card', style: 'margin:8px;padding:10px' },
      h('div', { class: 'row' }, h('b', {}, g.company), h('span', { class: 'muted small mono' }, g.domain), h('div', { class: 'spacer' }),
        h('span', { class: 'small muted' }, `${g.count} notice${g.count === 1 ? '' : 's'} · latest ${when(g.latest)}`)),
      h('div', { class: 'small muted' }, 'Sent to: ' + g.accounts.join(', ')),
      g.suspect.length ? h('div', { class: 'alert lv3', style: 'margin:6px 0' }, h('b', {}, 'POSSIBLE SCAM'), h('span', {}, g.suspect.join('. '))) : null,
      g.exposed.length ? h('div', { style: 'margin-top:6px' }, h('div', { class: 'small muted' }, 'Data the preview says was exposed'), g.exposed.map(t => chip(t))) : h('div', { class: 'small muted', style: 'margin-top:6px' }, 'The preview does not say which data was exposed. Open the notice to read it.'),
      g.advice.length ? h('div', {}, h('div', { class: 'small muted' }, 'Mentioned in the notice'), g.advice.map(t => chip(t, 'soft'))) : null,
      h('div', { style: 'margin-top:6px' }, rows.map(m => h('div', { class: 'risk-row', style: 'cursor:pointer;grid-template-columns:minmax(0,1fr)', onclick: () => show(m) },
        h('div', { class: 'rr-main' }, h('div', { class: 'rr-top' }, h('span', { class: 'rr-from' }, m.subject || '(no subject)'), h('span', { class: 'small muted rr-when' }, when(m.ts))),
          h('div', { class: 'cat' }, m.profile + (m.ack ? ' · handled' : '')))))),
      h('div', { class: 'row', style: 'margin-top:6px' }, h('button', { class: 'small', onclick: () => mark(g.ids, B.ack !== '1') }, B.ack === '1' ? 'Mark all unhandled' : 'Mark all handled')));
    list.append(box);
  });
  const total = r.groups.length;
  v.append(h('div', { class: 'split' }, h('section', {},
    h('div', { class: 'pane-head', style: 'flex-wrap:wrap;position:sticky;top:0;background:var(--panel);z-index:2' }, riskModeTabs(),
      h('span', { class: 'muted small' }, `${fmt(r.total)} notice${r.total === 1 ? '' : 's'} from ${fmt(total)} compan${total === 1 ? 'y' : 'ies'}`), h('div', { class: 'spacer' }),
      sel('days', [['', 'Any date'], ['30', 'Last 30 days'], ['90', 'Last 90 days'], ['365', 'Last year']]), sel('ack', [['0', 'Open'], ['1', 'Handled']])),
    total ? list : h('div', { class: 'empty' }, 'No breach notices found in this profile. Import and sort mail first, or change the filters.')), reader));
  reader.append(h('div', { class: 'empty' }, 'Emails that say a company had a data breach or security incident, grouped by company. Found from the subject and the start of the message, so the exposed-data list is only what that part mentions. Nothing here changes your mail or contacts anyone.'));
}
