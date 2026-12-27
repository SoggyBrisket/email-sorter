/* A meeting invitation inside an email: what it says, a button to put it into the calendar, and Accept, Maybe and Decline.
   Nothing happens without a click. An answer opens the write window and goes through "Send this?" like every other email. */
const ANSWER = { accepted: ['Accept', 'Accepted', 'I accept this invitation.'], tentative: ['Maybe', 'Tentative', 'I may be able to come.'], declined: ['Decline', 'Declined', 'I cannot come.'] };
const YOU = { accepted: 'You accepted.', tentative: 'You answered maybe.', declined: 'You declined.' };
const THEY = { accepted: 'accepted', tentative: 'answered maybe', declined: 'declined', delegated: 'passed the invitation on to someone else' };
const personText = p => (p.name ? (p.addr ? `${p.name} <${p.addr}>` : p.name) : p.addr);

function inviteWhen(start, ends, allDay) {
  const year = localDate(start).getFullYear() !== new Date().getFullYear() ? { year: 'numeric' } : {}, day = k => dayName(k.slice(0, 10), { weekday: 'long', month: 'long', day: 'numeric', ...year });
  if (allDay) return ends.slice(0, 10) === start.slice(0, 10) ? `${day(start)}, all day` : `${day(start)} to ${day(ends)}, all day`;
  return `${day(start)}, ${calTime({ kind: 'event', occ: start, ends: ends || start })}`;
}

/* box: an empty element in the reader. m: the open email. open: shows another email */
async function drawInvite(m, box, open) {
  const r = await api('invite?id=' + m.id).catch(e => ({ items: [], error: e.message }));
  if (!box.isConnected) return;
  box.innerHTML = '';
  if (r.error) box.append(h('div', { class: 'small muted' }, `The invitation in this email could not be read. (${r.error})`));
  const again = () => drawInvite(m, box, open);
  r.items.forEach(x => box.append(inviteCard(m, x, open, again)));
  if (r.more) box.append(h('div', { class: 'small muted' }, `${r.more} more entries in this email are not shown.`));
}

function inviteCard(m, x, open, again) {
  const act = (path, msg) => guard(async () => { const r = await api('invite/' + path, { body: { id: m.id, n: x.n } }); await refresh(false); await again(); toast(typeof msg === 'function' ? msg(r) : msg); });
  const addText = x.changed ? 'Calendar changed' : 'Added to your calendar';
  const add = act('add', r => addText + (r.remind != null && !x.changed ? '. It reminds you 10 minutes before.' : '.'));
  const remove = () => modal('Take this out of your calendar?', h('div', {}, `"${x.title}" is removed from the calendar of this app${x.one_date ? ', on this one date' : x.repeat ? ', with all its dates' : ''}. Nothing is sent to anyone.`),
    [{ label: 'Cancel' }, { label: 'Remove', cls: 'primary', run: act('remove', 'Removed from your calendar') }]);
  const show = () => { CAL.mode = 'month'; CAL.day = x.at.slice(0, 10); CAL.month = x.at.slice(0, 7); go('calendar'); };
  const also = h('input', { type: 'checkbox', checked: true });
  const offer = x.can_add && x.can_answer;   // accepting can put it into the calendar in one go
  const answer = a => guard(() => composer({ kind: 'reply', m, to: [x.organizer], from: x.me, subject: `${ANSWER[a][1]}: ${x.title}`, text: ANSWER[a][2], answer: a,
    onSent: async () => { if (offer && also.checked && a !== 'declined') await act('add', `Answer sent. ${addText}.`)(); else await again(); } }));

  const lines = [], warn = [], say = t => lines.push(h('div', {}, t));
  if (x.kind === 'cancelled') warn.push(x.in_calendar ? (x.older ? 'This email cancels an older version of a meeting in your calendar.' : 'This meeting was cancelled. It is still in your calendar.') : 'This meeting was cancelled. It is not in your calendar.');
  else if (x.kind === 'reply') say(`${personText(x.from) || 'Someone'} ${THEY[x.from.answer] || 'answered'}.`);
  else if (x.kind === 'counter') say('Someone proposes another time for this meeting. Answer them with a normal reply.');
  else if (x.older) warn.push('Your calendar has a newer version of this meeting.');
  else if (x.newer) warn.push(x.newer.cancelled ? 'A later email cancels this meeting.' : 'A later email changes this meeting.');
  else if (x.changed) warn.push(x.was && x.was !== x.start && !x.repeat ? `This changes the meeting in your calendar, which is now on ${inviteWhen(x.was, x.was, x.all_day)}.` : 'This changes the meeting in your calendar.');
  if (x.other_organizer) warn.push(`Careful: the meeting in your calendar was organized by ${x.other_organizer}, not by the organizer named here.`);
  if (x.problem) warn.push(`${x.problem} It cannot be added to the calendar here.`);

  const rep = x.repeat && !x.problem ? [`Repeats${x.repeat.step ? ' ' + x.repeat.step : ' on given dates'}`, x.repeat.more ? '' : `, until ${dayName(x.repeat.last.slice(0, 10), { month: 'long', day: 'numeric', year: 'numeric' })}`].join('') : '';
  const fact = (k, v) => (v ? [h('dt', {}, k), h('dd', {}, v)] : []);
  const org = x.organizer, buttons = [];
  if (x.newer) buttons.push(h('button', { class: 'small primary', onclick: () => open(x.newer.id) }, 'Open the later email'));
  if (x.can_answer) Object.keys(ANSWER).forEach(a => buttons.push(h('button', { class: 'small' + (a === 'accepted' && !x.answer ? ' primary' : ''), onclick: answer(a) }, ANSWER[a][0])));
  if (x.can_add) buttons.push(h('button', { class: 'small' + (x.can_answer ? '' : ' primary'), onclick: add }, x.changed ? 'Change my calendar' : 'Add to calendar'));
  if (x.in_calendar && x.at) buttons.push(h('button', { class: 'small', onclick: show }, 'Show in calendar'));
  if (x.in_calendar && !x.older && !x.newer) buttons.push(h('button', { class: 'small' + (x.kind === 'cancelled' ? ' primary' : ' ghost'), onclick: remove }, 'Remove from calendar'));
  return h('section', { class: 'invite', 'aria-label': 'Invitation' },
    h('div', { class: 'invite-t' }, h('b', {}, x.title), x.in_calendar && x.kind !== 'cancelled' && !x.changed && !x.older ? h('span', { class: 'pill' }, 'In your calendar') : null, x.over && x.kind !== 'cancelled' ? h('span', { class: 'pill' }, 'Over') : null),
    warn.map(t => h('div', { class: 'invite-warn' }, t)), lines,
    h('dl', {}, ...fact('When', x.start ? inviteWhen(x.start, x.ends, x.all_day) + (x.there ? ` (${clock(x.there.start)} in ${x.there.zone})` : '') : ''), ...fact('Repeats', rep && rep.replace(/^Repeats /, '')),
      ...fact('Where', x.where), ...fact('Organizer', x.kind === 'reply' ? '' : personText(org) + (x.own ? ' (you)' : '')), ...fact('Guests', x.guests > 1 ? String(x.guests) : '')),
    rep && x.repeat.more && x.can_add ? h('div', { class: 'small muted' }, `It goes on for longer. The calendar gets its dates until ${dayName(x.repeat.last.slice(0, 10), { month: 'long', year: 'numeric' })}.`) : null,
    x.answer ? h('div', {}, YOU[x.answer] + (x.answer_old ? ' That was before this change, so the organizer may expect a new answer.' : '')) : null,
    x.can_answer && !x.me ? h('div', { class: 'small muted' }, 'None of your addresses is on the guest list. If you answer, the organizer sees the address you send from.') : null,
    buttons.length ? h('div', { class: 'row' }, buttons) : null,
    offer ? h('label', { class: 'chk small' }, also, x.changed ? 'Accept and Maybe also change it in my calendar' : 'Accept and Maybe also add it to my calendar') : null);
}
