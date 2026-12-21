/* Rules tab: your rules, the built-in ones, senders nothing matched, and a tester. */
VIEWS.rules = async function () {
  const R = S.ui.rules ||= { sub: 'mine', account: firstProfile() };
  if (curProfile()) R.account = curProfile(); else if (!pids().includes(R.account)) R.account = firstProfile();
  const v = view(); v.innerHTML = '';
  const page = h('div', { class: 'page' });
  const tabs = h('div', { class: 'subtabs' }, [['mine', 'My rules'], ['builtin', 'Built-in rules'], ['unsorted', 'Unsorted senders'], ['test', 'Test an email']].map(([id, l]) =>
    h('button', { class: R.sub === id ? 'on' : '', onclick: () => { R.sub = id; VIEWS.rules(); } }, l)));
  const acct = h('select', { style: 'width:auto', onchange: e => { R.account = e.target.value; VIEWS.rules(); } }, ACCOUNTS.map(a => h('option', { value: a, selected: a === R.account }, NICE[a])));
  page.append(h('div', { class: 'row', style: 'margin-bottom:10px' }, h('h2', {}, 'Rules'), h('div', { class: 'spacer' }), curProfile() ? h('span', { class: 'pill' }, pname(R.account)) : acct,
    h('button', { class: 'primary', onclick: () => ruleModal({ account: R.account, title: 'New rule', onSaved: () => VIEWS.rules() }) }, 'New rule…')), tabs);
  v.append(page);
  const body = h('div', {}); page.append(body);
  const L = await api('rules?account=' + R.account);

  const sm = L.summary || {}, bs = sm.by_source || {}, byRule = (bs.rule || 0) + (bs.user || 0);
  if (sm.total) {
    const parts = [`${fmt(bs.rule || 0)} by built-in rules`, `${fmt(bs.user || 0)} by your rules`, `${fmt(bs.ai || 0)} by the AI step`, `${fmt(bs.manual || 0)} moved by you`];
    body.append(h('div', { class: 'card small', style: 'margin-bottom:10px' }, h('b', {}, `${pname(R.account)}: `), `${fmt(sm.total)} emails. Sorted ${parts.join(', ')}. The Emails column below counts only this profile.`,
      sm.rule_without_id ? h('div', { style: 'margin-top:6px' }, `${fmt(sm.rule_without_id)} rule-sorted emails have no rule recorded, so the counts are low. `,
        h('button', { class: 'small', onclick: guard(async () => { const x = await api('rules/recount', { body: { account: R.account } }); toast(x.message || 'Recounting'); await refresh(false); VIEWS.rules(); }) }, 'Recount now')) : null));
  }
  if (R.sub === 'mine') {
    body.append(h('p', { class: 'lead' }, 'These run first, top to bottom, and override everything else. Saving a rule re-sorts your mail straight away (manual moves are kept).'));
    if (!L.user.length) body.append(h('div', { class: 'card empty' }, 'No rules of your own yet. Open a message in Mail and press "Make rule…", or use New rule.'));
    L.user.forEach((r, i) => body.append(h('div', { class: 'card row', style: 'flex-wrap:nowrap;margin-top:10px' },
      h('div', { style: 'flex:1;min-width:0' }, h('div', {}, h('b', {}, r.name || r.id), '  ', chip(r.category, r.subcategory), r.enabled === false ? h('span', { class: 'pill', style: 'margin-left:6px' }, 'off') : null),
        h('div', { class: 'mono muted', style: 'overflow-wrap:anywhere' }, Object.entries(r.match).map(([k, x]) => `${k}: ${[].concat(x).join(' | ')}`).join('   ·   ')),
        h('div', { class: 'small muted' }, `${fmt(r.hits)} emails sorted by this rule` + (r.accounts ? ` · ${r.accounts.join(', ')} only` : ' · both accounts'))),
      h('button', { class: 'small', disabled: i === 0, onclick: guard(async () => { await api('rules/move/' + encodeURIComponent(r.id), { body: { delta: -1 } }); VIEWS.rules(); }) }, '↑'),
      h('button', { class: 'small', disabled: i === L.user.length - 1, onclick: guard(async () => { await api('rules/move/' + encodeURIComponent(r.id), { body: { delta: 1 } }); VIEWS.rules(); }) }, '↓'),
      h('button', { class: 'small', onclick: guard(async () => { await api('rules/' + encodeURIComponent(r.id), { method: 'PUT', body: { rule: { ...r, hits: undefined, enabled: r.enabled === false ? true : false }, account: R.account, apply: true } }); await refresh(false); VIEWS.rules(); }) }, r.enabled === false ? 'Turn on' : 'Turn off'),
      h('button', { class: 'small', onclick: () => ruleModal({ account: R.account, rule: { ...r, hits: undefined }, onSaved: () => VIEWS.rules() }) }, 'Edit'),
      h('button', { class: 'small danger', onclick: () => modal('Delete this rule?', 'Mail it sorted keeps its category until rules run again.', [{ label: 'Cancel' }, { label: 'Delete', cls: 'primary', run: async () => { const x = await api(`rules/${encodeURIComponent(r.id)}?apply=1&account=${R.account}`, { method: 'DELETE' }); await refresh(false); toast(x.message || 'Deleted'); VIEWS.rules(); } }]) }, 'Delete'))));
  }
  if (R.sub === 'builtin') {
    const f = h('input', { type: 'search', placeholder: `Filter ${L.builtin.length} built-in rules…`, style: 'max-width:340px' });
    const tb = h('tbody', {});
    const draw = () => { tb.innerHTML = ''; const q = f.value.toLowerCase();
      L.builtin.filter(r => !q || (r.id + r.name + r.category + r.subcategory).toLowerCase().includes(q)).forEach(r =>
        tb.append(h('tr', {}, h('td', {}, r.name), h('td', {}, chip(r.category, r.subcategory)), h('td', { class: 'small muted' }, r.origin), h('td', { class: 'num' }, r.confidence), h('td', { class: 'num' }, fmt(r.hits)),
          h('td', {}, h('button', { class: 'small', title: 'Open the config file', onclick: () => go('settings', { sub: 'files', file: `rules_${r.origin}.json` }) }, 'JSON'))))); };
    f.addEventListener('input', draw); draw();
    body.append(h('p', { class: 'lead' }, 'Built into the app. To change one, make your own rule (yours win), or edit the JSON file in Settings.'), f,
      h('div', { class: 'card', style: 'margin-top:10px;padding:0' }, h('table', {}, h('thead', {}, h('tr', {}, ['Rule', 'Sorts into', 'From', 'Conf.', 'Emails', ''].map((x, i) => h('th', { class: i === 3 || i === 4 ? 'num' : '' }, x)))), tb)));
  }
  if (R.sub === 'unsorted') {
    const c = await api('coverage?account=' + R.account);
    body.append(h('p', { class: 'lead' }, `${fmt(c.unsorted)} of ${fmt(c.total)} emails have no category. Senders with the most mail are listed first, so a few rules here pay off most.`));
    body.append(h('div', { class: 'card', style: 'padding:0' }, c.senders.length ? h('table', {}, h('tr', {}, h('th', {}, 'Sender'), h('th', {}, 'Example subject'), h('th', { class: 'num' }, 'Emails'), h('th', {})),
      c.senders.map(s => h('tr', {}, h('td', {}, s.group_key), h('td', { class: 'muted' }, s.subject || ''), h('td', { class: 'num' }, fmt(s.n)),
        h('td', {}, h('button', { class: 'small', onclick: () => ruleModal({ account: R.account, email: { from_addr: s.group_key.includes('@') ? s.group_key : '', group_key: s.group_key }, title: `Rule for ${s.group_key}`, onSaved: () => VIEWS.rules() }) }, 'Make rule'),
          ' ', h('button', { class: 'small', onclick: () => go('mail', { account: R.account, filter: { sender: s.group_key } }) }, 'View mail'))))) : h('div', { class: 'empty' }, 'Every email has a category.')));
  }
  if (R.sub === 'test') {
    const f = { from: h('input', { type: 'text', placeholder: 'no-reply@bank.com' }), name: h('input', { type: 'text', placeholder: 'Display name (optional)' }),
      subject: h('input', { type: 'text', placeholder: 'Subject' }), body: h('textarea', { rows: 4, placeholder: 'Start of the body (optional)' }),
      unsub: h('input', { type: 'checkbox' }) };
    const out = h('div', { class: 'preview', style: 'margin-top:12px' }, 'Fill the form and press Test.');
    const run = guard(async () => {
      const r = await api('rules/test', { body: { account: R.account, email: { from: f.from.value, name: f.name.value, subject: f.subject.value, body: f.body.value, unsub: f.unsub.checked } } });
      out.innerHTML = ''; out.append(h('div', {}, h('b', {}, 'Sorted as: '), r.winner ? [chip(r.winner.category, r.winner.subcategory), ` by ${r.winner.origin} rule "${r.winner.name}" (confidence ${r.winner.confidence})`] : 'nothing matches'),
        r.also.length ? h('div', { class: 'small muted' }, 'Also matched: ' + r.also.map(x => `${x.name} → ${x.category}/${x.subcategory}`).join('; ')) : null,
        h('div', { style: 'margin-top:8px' }, h('b', {}, 'Urgency: '), r.risk.types.length ? [lvPill(Object.keys(lvName).find(k => lvName[k] === r.risk.level)), ' ' + r.risk.reasons.join('; ')] : 'not urgent'));
    });
    body.append(h('div', { class: 'card col' }, h('p', { class: 'lead' }, 'Try a made-up email against the rules for ' + NICE[R.account] + '. Nothing is saved.'),
      h('div', { class: 'grid2' }, h('label', { class: 'field' }, h('span', {}, 'From address'), f.from), h('label', { class: 'field' }, h('span', {}, 'Display name'), f.name)),
      h('label', { class: 'field' }, h('span', {}, 'Subject'), f.subject), h('label', { class: 'field' }, h('span', {}, 'Body'), f.body),
      h('label', { class: 'chk' }, f.unsub, 'Has an unsubscribe link'), h('div', {}, h('button', { class: 'primary', onclick: run }, 'Test')), out));
  }
};
VIEWS['rules:done'] = () => {};
