/* Calendar: events and reminders. The reminder cards at the top right are drawn on every page (drawReminders, called by refresh in app.js). */
const CAL = { month: null, day: null, mode: 'month', data: null };
const p2 = n => String(n).padStart(2, '0');
const dayKey = d => `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())}`;
const localDate = s => { const [d, t] = s.split('T'), [y, m, a] = d.split('-').map(Number), [H, M] = (t || '00:00').split(':').map(Number); return new Date(y, m - 1, a, H, M); };
const addDays = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n, d.getHours(), d.getMinutes());
const stampOf = d => `${dayKey(d)}T${p2(d.getHours())}:${p2(d.getMinutes())}`;
const clock = s => localDate(s).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
const dayName = (k, o) => localDate(k).toLocaleDateString([], o || { weekday: 'long', month: 'long', day: 'numeric' });
/* the first day of the week where you live (0 = Sunday) */
const weekStart = (() => { try { const l = new Intl.Locale(navigator.language), w = l.getWeekInfo ? l.getWeekInfo() : l.weekInfo; return (w?.firstDay ?? 7) % 7; } catch (e) { return 0; } })();
const REPEAT = [['', 'Does not repeat'], ['daily', 'Every day'], ['weekdays', 'Every weekday (Mon to Fri)'], ['weekly', 'Every week'], ['monthly', 'Every month'], ['yearly', 'Every year']];
const REMIND = [['', 'No reminder'], [0, 'When it starts'], [5, '5 minutes before'], [10, '10 minutes before'], [15, '15 minutes before'], [30, '30 minutes before'], [60, '1 hour before'], [120, '2 hours before'], [1440, '1 day before'], [2880, '2 days before'], [10080, '1 week before']];
const REMIND_DAY = [['', 'No reminder'], [0, 'At 9:00 that day'], [1440, 'At 9:00, 1 day before'], [2880, 'At 9:00, 2 days before'], [10080, 'At 9:00, 1 week before']];

function calTime(x) {
  if (x.all_day) return 'All day';
  if (x.kind === 'reminder' || x.ends === x.occ) return clock(x.occ);
  return x.ends.slice(0, 10) === x.occ.slice(0, 10) ? `${clock(x.occ)} – ${clock(x.ends)}` : `${clock(x.occ)} – ${dayName(x.ends.slice(0, 10), { month: 'short', day: 'numeric' })}, ${clock(x.ends)}`;
}
/* the days an entry covers; an event that ends at midnight does not count for the day that begins then */
function calDays(x) {
  const a = localDate(x.occ.slice(0, 10)), e = localDate(x.ends), out = [];
  const last = !x.all_day && x.ends > x.occ && x.ends.endsWith('T00:00') ? addDays(e, -1) : e;
  for (let d = a; d <= last && out.length < 370; d = addDays(d, 1)) out.push(dayKey(d));
  return out.length ? out : [dayKey(a)];
}

VIEWS.calendar = async function () {
  const today = dayKey(new Date());
  CAL.month ||= today.slice(0, 7); CAL.day ||= today;
  await drawCalendar();
};
/* after a change (here, or by the app): new contents, same place */
VIEWS['calendar:update'] = async () => { if (S.tab === 'calendar') await drawCalendar(); };

async function drawCalendar() {
  const first = localDate(CAL.month + '-01'), seen = CAL.seen = (CAL.seen || 0) + 1;
  const from = CAL.mode === 'month' ? addDays(first, -((first.getDay() - weekStart + 7) % 7)) : localDate(dayKey(new Date()));
  const weeks = Math.ceil(Math.round((new Date(first.getFullYear(), first.getMonth() + 1, 1) - from) / 864e5) / 7);
  const to = addDays(from, CAL.mode === 'month' ? weeks * 7 - 1 : 90);
  const r = await api('calendar?' + new URLSearchParams({ from: dayKey(from), to: dayKey(to) }));
  if (seen !== CAL.seen || S.tab !== 'calendar') return;   // another month was chosen, or another page, while this one was on its way
  const by = {};
  r.items.forEach(x => calDays(x).forEach(k => (by[k] ||= []).push(x)));
  const focus = document.activeElement?.dataset?.cal;
  const move = n => guard(async () => { const d = new Date(first.getFullYear(), first.getMonth() + n, 1); CAL.month = dayKey(d).slice(0, 7); CAL.day = CAL.month === dayKey(new Date()).slice(0, 7) ? dayKey(new Date()) : dayKey(d); await drawCalendar(); });
  const mode = m => guard(async () => { CAL.mode = m; await drawCalendar(); });
  const page = h('div', { class: 'cal' },
    h('div', { class: 'cal-head' },
      h('h2', {}, CAL.mode === 'month' ? first.toLocaleDateString([], { month: 'long', year: 'numeric' }) : 'The next three months'),
      CAL.mode === 'month' ? h('div', { class: 'cal-move' }, h('button', { 'data-cal': 'prev', 'aria-label': 'Previous month', onclick: move(-1) }, '‹'),
        h('button', { 'data-cal': 'today', onclick: guard(async () => { CAL.month = null; CAL.day = null; await VIEWS.calendar(); }) }, 'Today'),
        h('button', { 'data-cal': 'next', 'aria-label': 'Next month', onclick: move(1) }, '›')) : null,
      h('div', { class: 'spacer' }),
      h('div', { class: 'cal-mode', role: 'group', 'aria-label': 'Show as' }, [['month', 'Month'], ['list', 'List']].map(([m, l]) => h('button', { 'data-cal': 'm-' + m, class: CAL.mode === m ? 'on' : '', 'aria-pressed': String(CAL.mode === m), onclick: mode(m) }, l))),
      h('button', { onclick: () => calEdit({ kind: 'reminder' }) }, 'New reminder'), h('button', { class: 'primary', onclick: () => calEdit({ kind: 'event' }) }, 'New event')),
    calNotice(r.notify),
    CAL.mode === 'month' ? h('div', { class: 'cal-body' }, calGrid(from, weeks, by), calDay(by[CAL.day] || [], r.notify)) : calList(from, by));
  const v = view(), top = v.scrollTop; v.innerHTML = ''; v.append(page); v.scrollTop = top;
  if (focus) v.querySelector(`[data-cal="${focus}"]`)?.focus({ preventScroll: true });
}

/* says so when reminders will not reach you outside the app */
function calNotice(n) {
  const off = { user: 'Notifications are turned off in Windows', app: 'Notifications for Email Sorter are turned off in Windows', policy: 'Notifications are turned off on this computer by its administrator' }[n.off];
  const msg = !n.windows ? 'On this system reminders are shown only while Email Sorter is open. Ones you missed are shown when you open it.'
    : n.error ? `Windows did not take your reminders, so they are shown only while Email Sorter is open. (${n.error})`
      : off ? `${off}, so reminders are shown only while Email Sorter is open. You can change that in Windows: Settings > System > Notifications.` : '';
  return msg ? h('div', { class: 'cal-note' + (n.windows ? ' warn' : '') }, msg) : null;
}

function calItem(x, short) {
  const late = x.kind === 'reminder' && !x.done && localDate(x.occ) < new Date();
  return h('span', { class: `cal-it ${x.kind}${x.done ? ' done' : ''}${x.all_day ? ' allday' : ''}${late ? ' late' : ''}`, title: `${calTime(x)}  ${x.title}` },
    !x.all_day && !(short && x.kind !== 'reminder' && x.ends.slice(0, 10) !== x.occ.slice(0, 10)) ? h('span', { class: 't' }, clock(x.occ)) : null, h('span', { class: 'x' }, x.title));
}

function calGrid(from, weeks, by) {
  const today = dayKey(new Date());
  const pick = (k, open) => guard(async () => { CAL.day = k; if (open) { calEdit({ kind: 'event' }); return; } await drawCalendar(); });
  const grid = h('div', { class: 'cal-grid', role: 'grid', 'aria-label': 'Month', style: `grid-template-rows:auto repeat(${weeks},minmax(88px,1fr))` });
  for (let i = 0; i < 7; i++) grid.append(h('div', { class: 'cal-wd' }, addDays(from, i).toLocaleDateString([], { weekday: 'short' })));
  for (let i = 0; i < weeks * 7; i++) {
    const k = dayKey(addDays(from, i)), list = by[k] || [], room = list.length > 3 ? 2 : 3;
    grid.append(h('button', { type: 'button', 'data-cal': k, 'aria-label': `${dayName(k)}, ${list.length ? list.length + (list.length === 1 ? ' entry' : ' entries') : 'nothing planned'}`, 'aria-pressed': String(k === CAL.day),
      class: 'cal-day' + (k.slice(0, 7) !== CAL.month ? ' out' : '') + (k === today ? ' today' : '') + (k === CAL.day ? ' on' : ''), onclick: pick(k), ondblclick: pick(k, true),
      onkeydown: guard(async e => { const n = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[e.key]; if (!n) return; e.preventDefault(); view().querySelector(`[data-cal="${dayKey(addDays(localDate(k), n))}"]`)?.focus(); }) },
      h('span', { class: 'cal-n' }, +k.slice(8)), list.slice(0, room).map(x => calItem(x, true)), list.length > room ? h('span', { class: 'cal-more' }, `${list.length - room} more`) : null));
  }
  return grid;
}

const tickDone = x => h('input', { type: 'checkbox', checked: x.done, 'aria-label': 'Done: ' + x.title, onchange: guard(async e => { await api('calendar/mark', { body: { id: x.id, occ: x.occ, action: e.target.checked ? 'done' : 'undone' } }); await calChanged(); }) });
function calRow(x) {
  return h('div', { class: 'cal-row ' + x.kind + (x.done ? ' done' : '') }, x.kind === 'reminder' ? tickDone(x) : h('span', { class: 'cal-dot' }),
    h('button', { type: 'button', class: 'cal-open', onclick: () => calEdit(x) }, h('b', {}, x.title), h('span', { class: 'small muted' }, calTime(x) + (x.repeat ? ' · ' + REPEAT.find(o => o[0] === x.repeat)[1] : x.dates ? ' · Repeats' : '')),
      x.notes ? h('span', { class: 'small muted cal-notes' }, x.notes) : null));
}
function calDay(list, notify) {
  return h('aside', { class: 'cal-side card', 'aria-label': 'The chosen day' }, h('h3', {}, dayName(CAL.day)),
    list.length ? list.map(calRow) : h('p', { class: 'muted' }, 'Nothing planned.'),
    h('div', { class: 'row' }, h('button', { class: 'small', onclick: () => calEdit({ kind: 'event' }) }, 'Add event'), h('button', { class: 'small', onclick: () => calEdit({ kind: 'reminder' }) }, 'Add reminder')),
    notify.windows ? h('button', { class: 'ghost small', title: 'Shows one now, so you know that reminders reach you', onclick: guard(async () => { await api('calendar/test', { body: {} }); toast('Sent to Windows. If nothing appeared, check Do not disturb and Settings > System > Notifications.'); }) }, 'Show a test notification') : null);
}
function calList(from, by) {
  const days = Object.keys(by).filter(k => k >= dayKey(from)).sort();
  return h('div', { class: 'cal-list' }, days.length ? days.map(k => h('section', { class: 'card' }, h('h3', {}, dayName(k)), by[k].map(calRow))) : h('div', { class: 'empty' }, 'Nothing planned in the next three months.'));
}
async function calChanged() { await refresh(false); if (S.tab === 'calendar') await drawCalendar(); }

/* add or change an entry. x: an entry of the list, or just {kind} for a new one on the chosen day */
function calEdit(x) {
  const isNew = !x.id, soon = new Date(); soon.setMinutes(0, 0, 0); soon.setHours(soon.getHours() + 1);
  const base = x.dates ? localDate(x.occ) : !isNew ? localDate(x.first) : S.tab === 'calendar' && CAL.day && CAL.mode === 'month' && CAL.day !== dayKey(new Date()) ? localDate(CAL.day + 'T09:00') : soon;
  const ends = x.dates ? localDate(x.ends) : !isNew ? localDate(x.first_end) : new Date(+base + 36e5);
  let kind = x.kind, gap = ends - base;
  const title = h('input', { type: 'text', value: x.title || '', maxlength: 200, 'aria-label': 'Title', placeholder: 'Title' });
  const d1 = h('input', { type: 'date', value: dayKey(base), 'aria-label': 'Date' }), t1 = h('input', { type: 'time', value: x.all_day ? '09:00' : stampOf(base).slice(11), 'aria-label': 'Time' });
  const d2 = h('input', { type: 'date', value: dayKey(ends), 'aria-label': 'End date' }), t2 = h('input', { type: 'time', value: x.all_day ? '10:00' : stampOf(ends).slice(11), 'aria-label': 'End time' });
  const all = h('input', { type: 'checkbox', checked: x.all_day });
  const rep = h('select', {}, REPEAT.map(([v, l]) => h('option', { value: v, selected: v === (x.repeat || '') }, l)));
  const until = h('input', { type: 'date', value: x.until || '', 'aria-label': 'Repeat until' });
  const rem = h('select', {}), notes = h('textarea', { rows: 4, maxlength: 4000, value: x.notes || '', style: 'font-family:inherit;font-size:inherit' });
  const field = (l, ...k) => h('label', { class: 'field' }, h('span', {}, l), k);
  const endF = h('div', { class: 'field' }, h('span', {}, 'Ends'), h('div', { class: 'cal-when' }, d2, t2)), untilF = field('Repeat until (leave empty for no end)', until);
  let chosen = isNew ? (kind === 'reminder' ? 0 : 10) : x.remind;
  const kinds = h('div', { class: 'cal-mode', role: 'group', 'aria-label': 'Kind' });
  const draw = () => {
    kinds.innerHTML = ''; kinds.append(...[['event', 'Event'], ['reminder', 'Reminder']].map(([k, l]) => h('button', { type: 'button', class: kind === k ? 'on' : '', 'aria-pressed': String(kind === k), onclick: () => { kind = k; if (k === 'reminder' && chosen == null) chosen = 0; draw(); } }, l)));
    const list = (all.checked ? REMIND_DAY : REMIND).filter(o => kind === 'event' || o[0] !== '').map(o => kind === 'reminder' && !all.checked && o[0] === 0 ? [0, 'At that time'] : o);
    if (all.checked && chosen != null && !list.some(o => o[0] === chosen)) chosen = 0;
    if (chosen != null && !list.some(o => o[0] === chosen)) list.push([chosen, `${chosen} minutes before`]);
    rem.innerHTML = ''; rem.append(...list.map(([v, l]) => h('option', { value: v, selected: v === (chosen ?? '') }, l)));
    endF.hidden = kind === 'reminder'; t1.hidden = t2.hidden = all.checked; untilF.hidden = !rep.value;
    if (x.dates) { kinds.hidden = rep.parentElement.hidden = true; [d1, t1, d2, t2, all].forEach(i => { i.disabled = true; }); }   // set by the organizer
  };
  rem.onchange = () => { chosen = rem.value === '' ? null : +rem.value; };
  all.onchange = rep.onchange = draw;
  const begin = () => localDate(d1.value + 'T' + (t1.value || '00:00')), finish = () => localDate(d2.value + 'T' + (t2.value || '00:00'));
  const shift = () => { if (!d1.value || !t1.value) return; const e = new Date(+begin() + gap); if (isNaN(e)) return; d2.value = dayKey(e); t2.value = stampOf(e).slice(11); };   // the end moves along with the start
  d1.onchange = t1.onchange = shift;
  d2.onchange = t2.onchange = () => { const g = finish() - begin(); if (g >= 0) gap = g; };
  const body = h('div', { class: 'col cal-form' }, kinds, title,
    h('div', { class: 'field' }, h('span', {}, 'When'), h('div', { class: 'cal-when' }, d1, t1, h('label', { class: 'chk' }, all, 'All day'))), endF,
    h('div', { class: 'grid2' }, field('Remind me', rem), field('Repeat', rep)), untilF, field('Notes', notes),
    x.dates ? h('div', { class: 'small muted' }, `One of ${x.dates} dates of a meeting you were invited to. The organizer sets when it is; title, notes and reminder are yours and apply to every date.`)
      : x.repeat ? h('div', { class: 'small muted' }, 'Changes here apply to every date of this repeating entry.') : null);
  draw();
  const save = async () => {
    await api('calendar/save', { body: { id: x.id, kind, title: title.value, notes: notes.value, all_day: all.checked, start: `${d1.value}T${all.checked ? '00:00' : t1.value}`,
      ends: kind === 'event' ? `${d2.value}T${all.checked ? '00:00' : t2.value}` : '', repeat: rep.value, until: until.value, remind: chosen } });
    if (d1.value && S.tab === 'calendar' && (isNew || !x.dates && d1.value !== x.first.slice(0, 10))) { CAL.day = d1.value; CAL.month = d1.value.slice(0, 7); }
    await calChanged(); toast(isNew ? (kind === 'event' ? 'Event added' : 'Reminder added') : 'Saved');
  };
  const buttons = [{ label: 'Cancel' }, { label: 'Save', cls: 'primary', run: save }];
  if (!isNew) buttons.unshift({ label: 'Delete…', cls: 'danger', run: () => { calDelete(x); return false; } });
  const m = modal(isNew ? (kind === 'event' ? 'New event' : 'New reminder') : x.kind === 'event' ? 'Event' : 'Reminder', body, buttons, false, { sticky: true });
  title.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); m.box.querySelector('footer .primary').click(); } });
  title.focus();
}
function calDelete(x) {
  const many = x.repeat || x.dates;
  const gone = async (call, msg) => { await call(); $('#modal-root').innerHTML = ''; await calChanged(); toast(msg); };
  const all = { label: many ? 'Delete every date' : 'Delete', cls: 'danger', run: () => gone(() => api('calendar/' + x.id, { method: 'DELETE' }), 'Deleted') };
  const one = { label: 'Delete only this date', cls: 'primary', run: () => gone(() => api('calendar/mark', { body: { id: x.id, occ: x.occ, action: 'skip' } }), 'This date was deleted') };
  modal(`Delete "${x.title}"?`, h('div', {}, many ? `It repeats. Delete only ${dayName(x.occ.slice(0, 10))}, or every date?` : 'Are you sure? This cannot be undone.'), [{ label: 'Cancel' }, all, ...(many ? [one] : [])], false, { stack: true });
}

/* reminders whose time has come, at the top right of every page until you deal with them */
function drawReminders() {
  const box = $('#reminders'), list = S.st?.reminders || [];
  if (!box) return;
  const sig = JSON.stringify([list, dayKey(new Date())]);
  if (box.dataset.sig === sig || box.contains(document.activeElement) && document.activeElement.tagName === 'SELECT') return;   // not while you are choosing how long to snooze
  box.dataset.sig = sig; box.innerHTML = ''; box.hidden = !list.length;
  const act = (x, action, minutes) => guard(async () => { await api('calendar/mark', { body: { id: x.id, occ: x.occ, action, minutes } }); await calChanged(); });
  list.slice(0, 4).forEach(x => {
    const day = x.occ.slice(0, 10), today = dayKey(new Date());
    const on = day === today ? 'Today' : day === dayKey(addDays(new Date(), 1)) ? 'Tomorrow' : day === dayKey(addDays(new Date(), -1)) ? 'Yesterday' : dayName(day, { weekday: 'short', month: 'short', day: 'numeric' });
    const wait = h('select', { 'aria-label': 'Snooze ' + x.title, onchange: e => { const n = +e.target.value; e.target.blur(); if (n) act(x, 'snooze', n)(); } }, [[0, 'Snooze…'], [5, '5 minutes'], [10, '10 minutes'], [30, '30 minutes'], [60, '1 hour'], [1440, '1 day']].map(([v, l]) => h('option', { value: v }, l)));
    box.append(h('div', { class: 'rem-card' }, h('div', { class: 'rem-t' }, x.title), h('div', { class: 'small muted' }, `${on}, ${calTime(x)}`), x.notes ? h('div', { class: 'small rem-notes' }, x.notes) : null,
      h('div', { class: 'row' }, x.kind === 'reminder' ? h('button', { class: 'primary small', onclick: act(x, 'done') }, 'Done') : null, h('button', { class: 'small', onclick: act(x, 'dismiss') }, 'Dismiss'), wait)));
  });
  if (list.length > 4) box.append(h('div', { class: 'rem-card small' }, `and ${list.length - 4} more`));
}
