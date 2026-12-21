/* Links tab: profiles are linked when one profile's address shows up in another profile's mail. */
async function showMessageModal(id) {
  const m = await guard(() => api('message?id=' + id))(); if (!m) return;
  const f = h('iframe', { sandbox: 'allow-popups allow-popups-to-escape-sandbox', style: 'width:100%;height:340px;border:1px solid var(--rule);border-radius:6px', title: 'Message body' }); f.srcdoc = m.frame;
  modal(m.subject || '(no subject)', h('div', { class: 'col' },
    h('div', {}, h('b', {}, m.from_name || ''), ` <${m.from_addr}> · ${m.ts ? new Date(m.ts * 1000).toLocaleString() : ''} · in `, h('b', {}, m.profile_name)),
    m.mentions.length ? h('div', { class: 'banner', style: 'border-radius:6px' }, m.mentions.map(x => `${x.address} (${x.other_name}) found in ${x.found_in}`).join('; ')) : null, f),
    [{ label: 'Close' }, { label: 'Open in Mail', cls: 'primary', run: () => { go('mail', { account: m.account, filter: { linked: '1' } }); } }], true);
}

VIEWS.links = async function () {
  const v = view(); v.innerHTML = '';
  const L = await api('links'), cur = curProfile();
  const name = id => pname(id);
  const page = h('div', { class: 'page' });
  page.append(h('div', { class: 'row', style: 'margin-bottom:6px' }, h('h2', {}, 'Linked profiles'), h('div', { class: 'spacer' }),
    h('button', { onclick: guard(async () => { const r = await api('links/refresh', { body: {} }); toast(`${fmt(r.found)} linking messages found`); VIEWS.links(); }) }, 'Refresh links')),
    h('p', { class: 'lead' }, 'Two profiles are linked when an address that belongs to one of them appears in the other one\'s mail (sender, recipient, subject or the start of the body). The message that shows the link is listed, so you can see where a service was moved, forwarded or re-registered.'));
  // addresses
  page.append(h('div', { class: 'card' }, h('h3', { style: 'margin-bottom:8px' }, 'Addresses the app knows for each profile'),
    h('table', {}, L.profiles.map(p => h('tr', {}, h('td', {}, h('b', {}, p.name)), h('td', {}, p.addresses.map(a => h('span', { class: 'pill', style: 'margin-right:4px' }, a)),
      p.detected.map(a => h('span', { class: 'pill', title: 'Found automatically: most mail was sent to this address', style: 'margin-right:4px;border-style:dashed' }, a)),
      !p.addresses.length && !p.detected.length ? h('span', { class: 'muted' }, 'none yet: import mail or add one') : null),
      h('td', {}, h('button', { class: 'small', onclick: () => profileModal(p.id) }, 'Edit'))))),
    h('div', { class: 'small muted', style: 'margin-top:8px' }, 'Dashed = found automatically. Add addresses by hand (including old ones) so links to them are found.')));
  const pairs = L.pairs.filter(p => !cur || p.in_profile === cur || p.mentions === cur);
  const box = h('div', { class: 'card' }, h('h3', { style: 'margin-bottom:8px' }, cur ? `Links involving ${name(cur)}` : 'Links found'));
  if (!pairs.length) box.append(h('div', { class: 'empty' }, 'No links found. Make sure each profile has its addresses listed, then press Refresh links.'));
  pairs.forEach(p => {
    const detail = h('div', { style: 'display:none;margin:6px 0 4px 12px' });
    const head = h('div', { class: 'row', style: 'padding:8px 0;border-top:1px solid var(--rule);cursor:pointer' }, h('span', { class: 'caret' }, '▸'),
      h('div', { style: 'flex:1' }, h('b', {}, name(p.in_profile)), ' mail mentions an address of ', h('b', {}, name(p.mentions)),
        h('div', { class: 'small muted' }, `${fmt(p.count)} message(s), ${p.addresses} address(es)` + (p.first ? ` · ${new Date(p.first * 1000).toLocaleDateString()} to ${new Date(p.last * 1000).toLocaleDateString()}` : ''))),
      h('button', { class: 'small', onclick: e => { e.stopPropagation(); go('mail', { account: p.in_profile, filter: { linked: '1' } }); } }, 'View in Mail'));
    head.onclick = guard(async () => {
      if (detail.dataset.loaded !== '1') {
        const rows = await api(`links/messages?in=${encodeURIComponent(p.in_profile)}&mentions=${encodeURIComponent(p.mentions)}`);
        detail.append(h('table', {}, h('tr', {}, ['Date', 'From', 'Subject', 'Address', 'Found in'].map(x => h('th', {}, x))),
          rows.map(r => h('tr', { style: 'cursor:pointer', onclick: () => showMessageModal(r.id) }, h('td', {}, when(r.ts)), h('td', {}, r.from_name || r.from_addr), h('td', {}, r.subject || '(no subject)'), h('td', { class: 'mono' }, r.address), h('td', {}, r.found_in)))));
        detail.dataset.loaded = '1';
      }
      detail.style.display = detail.style.display === 'none' ? 'block' : 'none';
    });
    box.append(head, detail);
  });
  page.append(box); v.append(page);
};
VIEWS['links:done'] = () => {};
