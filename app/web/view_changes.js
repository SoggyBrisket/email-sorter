/* Changes in the real mailbox, made by Betterbird when you ask for them here: mark as read, archive, move to a folder, delete (= move to Trash), and undo.
   Everything in this file is hidden until it is switched on in Settings > Betterbird, after its notice. The app's side is changes.py. */
const mailboxOn = () => S.st?.settings.betterbird?.mailbox_changes === true;
const plainPath = p => String(p || '').replace(/^\//, '');
const DONE_WORDS = { read: 'marked as read', unread: 'marked as unread', archive: 'archived', trash: 'moved to Trash', move: 'moved', back: 'put back' };

/* ---------- the strip at the bottom: what is happening, and Undo ---------- */
function mailboxStrip(text, opts = {}) {
  let el = $('#mailbox-strip');
  if (!el) { el = h('div', { id: 'mailbox-strip', role: 'status' }); document.body.append(el); }
  clearTimeout(mailboxStrip.t);
  el.className = opts.bad ? 'bad' : ''; el.innerHTML = '';
  appendAll(el, h('span', {}, text), opts.undo ? h('button', { class: 'small', onclick: () => undoChange(opts.undo, opts.after) }, 'Undo') : null,
    opts.busy ? null : h('button', { class: 'small ghost', 'aria-label': 'Close', onclick: () => el.remove() }, '✕'));
  if (!opts.busy) mailboxStrip.t = setTimeout(() => el.remove(), opts.bad ? 30000 : 15000);
}

/* Hands one change to Betterbird and waits for its answer. -> the change, or null when nothing was asked for */
async function runChange(path, body, busyText) {
  mailboxStrip(busyText || 'Asking Betterbird…', { busy: true });
  let c;
  try {
    const { id } = await api(path, { body });
    for (let i = 0; ; i++) {
      c = await api('mailbox/status?id=' + encodeURIComponent(id));
      if (!['queued', 'claimed'].includes(c.state)) break;
      if (i === 25) mailboxStrip('Betterbird is still working on it…', { busy: true });
      await new Promise(r => setTimeout(r, i < 20 ? 200 : 1000));
    }
  } catch (e) { mailboxStrip(e.message, { bad: true }); return null; }
  return c;
}
async function makeChange(body, after) {
  const c = await runChange('mailbox/change', body);
  if (!c) return null;
  if (c.state === 'done' && !c.changed) mailboxStrip(`${c.label} was already ${DONE_WORDS[c.action]} in Betterbird.`);
  else if (c.state === 'done') mailboxStrip(`${c.label} ${DONE_WORDS[c.action]}${c.to ? ' to ' + c.to : ''} in Betterbird.`, { undo: c.id, after });
  else mailboxStrip(c.message, { bad: true, undo: c.can_undo ? c.id : null, after });
  await refresh(false);
  await after?.(c);
  return c;
}
async function undoChange(id, after) {
  const c = await runChange('mailbox/undo', { id }, 'Undoing in Betterbird…');
  if (!c) return;
  if (c.state === 'done' && !c.changed) mailboxStrip(`Betterbird shows ${c.label} as it was before, so there was nothing to undo. If that is not right, it is still catching up with the mail server: wait a moment and press Undo again.`, { bad: true, undo: id, after });
  else mailboxStrip(c.state === 'done' ? `Undone: ${c.label}.` : 'Not everything was undone. ' + c.message, { bad: c.state !== 'done' });
  await refresh(false);
  await after?.(c, true);
}

/* ---------- the buttons in the reading pane ---------- */
function mailboxButtons(m, after) {
  if (!mailboxOn() || !m.mailbox) return null;
  if (!m.mailbox.can) return m.mailbox.why ? h('div', { class: 'small muted', style: 'margin-top:8px' }, m.mailbox.why) : null;
  const row = h('div', { class: 'row mailbox-row', style: 'margin-top:8px' });
  const press = fn => async () => {
    row.querySelectorAll('button').forEach(b => { b.disabled = true; });      // one change at a time for this email
    try { await fn(); } catch (e) { toast(e.message, true); } finally { row.querySelectorAll('button').forEach(b => { b.disabled = false; }); }
  };
  const go = (action, more) => makeChange({ action, ids: [m.id], ...more }, after);
  appendAll(row, h('span', { class: 'small muted' }, 'In your mailbox:'),
    m.unread ? h('button', { class: 'small', onclick: press(() => go('read')) }, 'Mark as read') : h('button', { class: 'small', onclick: press(() => go('unread')) }, 'Mark as unread'),
    m.folder === 'archive' ? null : h('button', { class: 'small', onclick: press(() => go('archive')) }, 'Archive'),
    h('button', { class: 'small', onclick: press(() => pickMailFolder(m, target => go('move', { target }))) }, 'Move to folder…'),
    m.folder === 'trash' ? null : h('button', { class: 'small', onclick: () => confirmModal('Move this email to Trash?', [h('b', {}, m.subject || '(no subject)'), `From ${m.from_name || m.from_addr || 'unknown'}`,
      'Betterbird moves it to Trash in your mailbox, so it is gone from the Inbox on your phone and other devices too. Undo brings it back while it is still in Trash.'],
      'This changes your real mailbox.', async () => { press(() => go('trash', { confirmed: true }))(); }, 'Move to Trash') }, 'Delete…'));
  return row;
}

async function pickMailFolder(m, onPick) {
  mailboxStrip('Asking Betterbird for its folders…', { busy: true });
  let r; try { r = await api('mailbox/folders', { body: { account: m.account } }); } catch (e) { mailboxStrip(e.message, { bad: true }); return; }
  $('#mailbox-strip')?.remove();
  const all = r.folders.filter(f => f.t !== 'trash');   // Trash has its own button, which asks first
  if (!all.length) { toast('Betterbird did not name any folders for this mailbox. Try again in a moment.', true); return; }
  const list = h('div', { class: 'dirs', style: 'max-height:320px;overflow:auto' }), q = h('input', { type: 'text', placeholder: 'Find a folder', 'aria-label': 'Find a folder' });
  const box = modal('Move to a folder in Betterbird', h('div', { class: 'col' }, h('div', { class: 'muted' }, 'The email moves in your real mailbox. Its category in this app stays the same.'), q, list), [{ label: 'Cancel' }]);
  const draw = () => {
    const t = q.value.trim().toLowerCase(), hit = all.filter(f => plainPath(f.p).toLowerCase().includes(t));
    list.innerHTML = '';
    appendAll(list, hit.map(f => h('button', { class: 'pop-item', type: 'button', onclick: () => { box.close(); guard(() => onPick({ a: f.a, p: f.p }))(); } }, '📁 ' + plainPath(f.p))), hit.length ? null : h('div', { class: 'muted' }, 'No folder with that name.'));
  };
  q.addEventListener('input', draw); draw(); q.focus();
}

/* ---------- Bulk clean: all mail of one sender to Trash ---------- */
async function trashSender(r) {
  const account = curProfile(), p = await api('mailbox/preview', { body: { account, sender: r.group_key } });
  if (!p.count) { toast('None of these emails can be changed in Betterbird: they came from an export, or are in Sent, Spam or Trash.', true); return; }
  confirmModal(`Move ${fmt(p.count)} email(s) to Trash in Betterbird?`, [`Sender: ${r.name || r.group_key} (${r.group_key})`,
    'They leave your real mailbox folders and go to Trash, on your phone and other devices too. Undo brings them back while they are still in Trash.',
    p.count >= p.max ? `These are the newest ${fmt(p.max)}. Repeat it for the rest.` : 'Only mail that came from Betterbird is counted. Sent, Spam and mail from exports are left alone.'],
    `${fmt(p.count)} email(s) in your real mailbox will be moved.`, async () => { makeChange({ action: 'trash', account, sender: r.group_key, expect: p.count, confirmed: true }, async () => { if (S.tab === 'tools') await VIEWS.tools(); }); }, 'Move to Trash', true);
}

/* ---------- Tools > Mailbox changes ---------- */
async function toolChanges(page) {
  const d = await api('mailbox'), again = async () => { if (S.tab === 'tools') await VIEWS.tools(); };
  const state = { queued: 'waiting', claimed: 'working', done: 'done', partly: 'partly done', failed: 'not done', unknown: 'not sure yet' };
  page.append(h('div', { class: 'card col' }, h('h3', {}, 'Changes made in your mailbox'),
    h('p', { class: 'lead', style: 'margin:0' }, 'The last 100 changes Betterbird made for this app. Undo puts emails back where they were, as long as they are still where the change put them.'),
    d.on ? null : h('div', { class: 'small muted' }, 'Changes in your mailbox are switched off, so nothing can be undone from here now. Switch them on again in Settings > Betterbird to use Undo.'),
    d.changes.length ? h('div', { style: 'overflow:auto' }, h('table', {}, h('tr', {}, ['When', 'Mailbox', 'What', 'Result', ''].map(x => h('th', {}, x))), d.changes.map(c => h('tr', {},
      h('td', { style: 'white-space:nowrap' }, when(c.at)), h('td', {}, pname(c.account)), h('td', {}, `${c.undo_of ? 'Undo' : c.verb}: ${c.label}${c.to ? ' → ' + c.to : ''}`),
      h('td', {}, h('span', { class: 'pill ' + ({ done: 'finished', failed: 'error', partly: 'error' }[c.state] || '') }, c.undone && c.undone >= c.changed ? 'undone' : state[c.state] || c.state), c.message ? h('div', { class: 'small muted' }, c.message) : null),
      h('td', {}, d.on && c.can_undo ? h('button', { class: 'small', onclick: guard(() => undoChange(c.id, again)) }, 'Undo') : null))))) : h('div', { class: 'muted' }, 'Nothing yet.')));
}

/* ---------- Settings > Betterbird ---------- */
function mailboxCard() {
  const b = S.st.betterbird, on = mailboxOn(), redraw = async msg => { await refresh(false); if (S.tab === 'settings') VIEWS.settings(); toast(msg); };
  const box = h('input', { type: 'checkbox', checked: on });
  box.addEventListener('change', guard(async () => {
    if (box.checked) { box.checked = false; mailboxNotice(redraw); return; }
    await api('mailbox/option', { body: { on: false } }); await redraw('Switched off. This app only reads your mailbox again.');
  }));
  return h('div', { class: 'card col', id: 'mailbox-card' }, h('h3', {}, 'Changes in your mailbox'),
    h('label', { class: 'row' }, box, h('span', {}, 'Let this app mark as read, archive, move and delete email in Betterbird, when I ask for it')),
    h('div', { class: 'small muted' }, on ? 'On. The buttons are in the reading pane, and Tools > Bulk clean can move a whole sender to Trash. Tools > Mailbox changes lists what was done, with Undo. Rules and sorting never change your mailbox.'
      : 'Off. This app only reads your mailbox: deleting or sorting here changes nothing in Betterbird. Switching it on first shows what it means.'),
    on && b.connected && !b.mailbox_ready ? h('div', { class: 'alert lv2', style: 'border-radius:6px' }, h('span', {}, `The add-on in Betterbird (${b.addon || 'an older version'}) cannot do this yet. Install add-on ${b.mailbox_addon_needed} or newer (step 1 above), then restart Betterbird.`)) : null);
}
function mailboxNotice(done) {
  const tick = h('input', { type: 'checkbox' }), li = (...t) => h('li', {}, t);
  modal('Let this app change your real mailbox?', h('div', { class: 'col' },
    h('div', {}, 'Until now this app only reads your mail. With this on, it gets buttons that change the email itself, through Betterbird.'),
    h('b', {}, 'What changes'),
    h('ul', { style: 'margin:0' }, li('Mark as read, Archive, Move to folder and Delete then happen in your real mailbox, so you see them on your phone, on the web and everywhere else you read this mail.'),
      li('Delete means “move to Trash”. This app never deletes for good, and Delete always asks first. The other buttons act at once.'),
      li('Only what you press happens. Rules, sorting and reports never change your mailbox, and “Remove from app” still only hides email here.'),
      li('Betterbird has to be open. If it is closed, nothing happens and nothing is saved up for later.')),
    h('b', {}, 'What Undo cannot bring back'),
    h('ul', { style: 'margin:0' }, li('Email that is no longer in Trash. Mail services empty Trash by themselves (Gmail after 30 days), and so can Betterbird or you.'),
      li('Email that was moved again after the change: by you, a filter, or another device.'),
      li('What others already did with it. Another program may have reacted to the change before you undid it.')),
    h('div', { class: 'small muted' }, 'If Betterbird is interrupted halfway, some emails can be changed and others not. The app then checks where they are and shows it in Tools > Mailbox changes. You can switch this off at any time; Undo needs it on.'),
    h('label', { class: 'row' }, tick, h('span', {}, 'I understand that this changes my real mailbox'))),
    [{ label: 'Keep it off' }, { label: 'Switch it on', cls: 'primary', run: async () => { if (!tick.checked) { toast('Tick the box first.', true); return false; } await api('mailbox/option', { body: { on: true, confirmed: true } }); await done('Switched on. The buttons are in the reading pane.'); } }], true);
}
