/* Settings: general, AI, themes, config files, Thunderbird (placeholder). */
async function saveSettings(patch, msg = 'Saved') { await api('settings', { body: patch }); await refresh(false); toast(msg); }

VIEWS.settings = async function () {
  const T = S.ui.set ||= { sub: 'general' };
  if (S.ui.sub) { T.sub = S.ui.sub; delete S.ui.sub; }
  const v = view(); v.innerHTML = '';
  const page = h('div', { class: 'page' });
  page.append(h('h2', { style: 'margin-bottom:10px' }, 'Settings'),
    h('div', { class: 'subtabs' }, [['general', 'General'], ['menu', 'Menu'], ['replies', 'Writing mail'], ['betterbird', 'Betterbird'], ['ai', 'AI'], ['security', 'Security'], ['app', 'App'], ['performance', 'Performance'], ['themes', 'Themes'], ['files', 'Config files'], ['update', 'Update']].map(([id, l]) =>
      h('button', { class: T.sub === id ? 'on' : '', onclick: () => { T.sub = id; VIEWS.settings(); } }, l))));
  v.append(page);
  await ({ general, menu: menuPage, app: appPage, ai, replies, performance, themes, files, betterbird, security, update: updatePage }[T.sub])(page);
};
VIEWS['settings:done'] = () => {};
VIEWS['settings:live'] = () => {};

function numField(label, value, onSave, tip) {
  const i = h('input', { type: 'number', value, step: 'any' });
  i.addEventListener('change', guard(() => onSave(+i.value)));
  return h('label', { class: 'field', title: tip || '' }, h('span', {}, label), i);
}
function textField(label, value, onSave, tip) {
  const i = h('input', { type: 'text', value });
  i.addEventListener('change', guard(() => onSave(i.value)));
  return h('label', { class: 'field', title: tip || '' }, h('span', {}, label), i);
}
function checkField(label, value, onSave) {
  const i = h('input', { type: 'checkbox', checked: value });
  i.addEventListener('change', guard(() => onSave(i.checked)));
  return h('label', { class: 'chk' }, i, label);
}

/* Menu: what the top bar shows. Each item is in the bar, under "More", on the Advanced page, or hidden. Settings, New message and the profile picker stay put. */
async function menuPage(page) {
  const items = () => navAll().filter(it => it.id !== 'addresses' || true);
  // every save writes all places, so a later change of the standard menu does not move anything the user has seen here (layout: see menuPlace in app.js)
  const set = async (patch, msg) => { await api('settings', { body: { menu: { placement: placementNow(), layout: 2, ...patch } } }); await refresh(false); drawNav(true); await VIEWS.settings(); if (msg) toast(msg); };
  const placementNow = () => Object.fromEntries(NAV.map(it => [it.id, navPlace(it)]));
  const move = (id, dir) => { const ids = items().map(i => i.id), i = ids.indexOf(id), j = i + dir; if (j < 0 || j >= ids.length) return; [ids[i], ids[j]] = [ids[j], ids[i]]; return set({ order: ids }, 'Moved'); };
  const names = { bar: 'Shown in the bar', more: 'Under More', advanced: 'Under Advanced', side: 'Shown in the side bar', off: 'Hidden' };
  const rows = items().map((it, k, all) => h('div', { class: 'menu-row' },
    h('div', { class: 'menu-name' }, h('b', {}, it.label), it.help ? h('div', { class: 'small muted' }, it.help) : null),
    h('select', { 'aria-label': it.label + ': where it is shown', onchange: guard(e => set({ placement: { ...placementNow(), [it.id]: e.target.value } }, 'Saved')) },
      (it.side ? ['side', 'off'] : ['bar', 'more', 'advanced', 'off']).map(v => h('option', { value: v, selected: navPlace(it) === v }, names[v]))),
    h('span', { class: 'menu-move' },
      h('button', { class: 'small', title: 'Move up', 'aria-label': 'Move ' + it.label + ' up', disabled: k === 0, onclick: guard(() => move(it.id, -1)) }, '▲'),
      h('button', { class: 'small', title: 'Move down', 'aria-label': 'Move ' + it.label + ' down', disabled: k === all.length - 1, onclick: guard(() => move(it.id, 1)) }, '▼'))));
  // which categories (and sub-categories) the side bar lists; hiding only changes the list, the mail stays sorted as before
  const hid = () => S.st.settings.menu?.hidden_cats || [];
  const setHid = (list, msg) => set({ hidden_cats: list }, msg);
  const toggle = (key, show) => setHid(show ? hid().filter(x => x !== key) : hid().concat(key));
  const cats = navData().categories || [];
  const catCard = h('div', { class: 'col', style: 'gap:8px' }, h('h4', { style: 'margin:6px 0 0' }, 'Categories in the side bar'),
    h('div', { class: 'small muted' }, 'Untick a category to leave it out of the side bar. Its mail is still sorted and still found by search, All mail and Reports.'),
    cats.length ? h('div', { class: 'cat-pick' }, cats.flatMap(c => [
      h('label', { class: 'chk' }, h('input', { type: 'checkbox', checked: !catHidden(c.category), onchange: guard(e => toggle(c.category, e.target.checked)) }), c.category),
      ...(c.subs || []).map(x => h('label', { class: 'chk sub' }, h('input', { type: 'checkbox', checked: !catHidden(c.category, x.sub), disabled: catHidden(c.category), onchange: guard(e => toggle(c.category + ' > ' + x.sub, e.target.checked)) }), x.sub))])) : h('div', { class: 'small muted' }, 'No categories yet. They appear after the first sort.'),
    cats.length ? h('div', { class: 'row' }, h('button', { class: 'small', onclick: guard(() => setHid([], 'All categories shown')) }, 'Show all'), h('button', { class: 'small', onclick: guard(() => setHid(cats.map(c => c.category), 'All categories hidden')) }, 'Hide all')) : null);
  const deep = NAV.filter(it => it.def === 'advanced' && navPlace(it) !== 'off');
  page.append(h('div', { class: 'card col' }, h('h3', {}, 'The menu'),
    h('div', { class: 'lead', style: 'margin:0' }, 'Choose what sits in the bar, what is tucked under "More" to save space, what is on the "Advanced" page, and what you never want to see. Urgent and the categories live in the side bar on the left; hide both and the side bar goes away. The bar also moves items under "More" by itself when the window is too narrow. The order here is the order in the bar.'),
    deep.length && !NAV.some(it => navPlace(it) === 'advanced') ? h('div', { class: 'row' }, h('div', { class: 'small', style: 'flex:1;min-width:220px' }, 'Your menu has no Advanced tab. It can hold the deeper features (' + deep.map(it => it.label).join(', ') + ') so the bar stays short. Everything else stays as you arranged it.'),
      h('button', { onclick: guard(() => set({ placement: { ...placementNow(), ...Object.fromEntries(deep.map(it => [it.id, 'advanced'])) } }, 'Moved under Advanced')) }, 'Move them under Advanced')) : null,
    h('div', { class: 'menu-list' }, rows),
    catCard,
    h('div', { class: 'small muted' }, 'The profile picker, New message and Settings are always there; More and Advanced are there while something is in them. Import and profiles is in the bar until the first mail is imported, unless you hide it. Hidden items are only hidden from the menu; nothing is deleted, and you can show them again here.'),
    h('div', { class: 'row' }, h('button', { onclick: guard(() => set({ placement: Object.fromEntries(NAV.map(it => [it.id, it.def])), order: [], hidden_cats: [] }, 'Menu reset')) }, 'Back to the standard menu'))));
}

async function general(page) {
  const s = S.st.settings;
  page.append(
    h('div', { class: 'card col' }, h('h3', {}, 'Where things are kept'),
      textField('Database file', s.db_path, v => saveSettings({ db_path: v }), 'Relative paths are inside the app folder. Must not be inside an export folder.'),
      textField('Reports folder', s.output_dir, v => saveSettings({ output_dir: v })),
      h('div', { class: 'small muted' }, 'Your export folders are set under Import and profiles. They are only ever read.')),
    h('div', { class: 'card col' }, h('h3', {}, 'Filter suggestions'),
      h('div', { class: 'grid2' },
        numField('Smallest sender worth a filter (emails)', s.filters.min_emails, v => saveSettings({ filters: { min_emails: v } })),
        numField('How uniform a sender must be (0 to 1)', s.filters.dominance, v => saveSettings({ filters: { dominance: v } }), 'Share of a sender\'s mail that must be one category')),
      numField('Most senders in one filter', s.filters.max_senders_per_filter, v => saveSettings({ filters: { max_senders_per_filter: v } })),
      h('div', { class: 'grid2' }, textField('Proton folder name', s.filters.proton_folder_template, v => saveSettings({ filters: { proton_folder_template: v } }), 'Use {category} and {subcategory}'),
        textField('Gmail label name', s.filters.gmail_label_template, v => saveSettings({ filters: { gmail_label_template: v } }), 'Use {category} and {subcategory}')),
      h('div', { class: 'small muted' }, 'Run step 4 (Reports) again after changing these.')),
    h('div', { class: 'card col' }, h('h3', {}, 'Window'),
      h('div', { class: 'small muted' }, 'Window, closing, console and Betterbird opening are under Settings > App.')),
    h('div', { class: 'card col' }, h('h3', {}, 'Risk and viewer'),
      checkField('Also check spam, trash, sent and drafts for urgent mail', s.risk.include_junk_folders, v => saveSettings({ risk: { include_junk_folders: v } }, 'Saved. Run "Rules and risk" again to apply.')),
      checkField('Load remote images in messages automatically (reveals to senders that you opened it)', s.viewer.load_remote_images, v => saveSettings({ viewer: { load_remote_images: v } }))));
}

function selectField(label, value, options, onSave, tip) {
  const i = h('select', {}, ...options.map(([v, l]) => h('option', { value: v, selected: v === value }, l)));
  i.addEventListener('change', guard(() => onSave(i.value)));
  return h('label', { class: 'field', title: tip || '' }, h('span', {}, label), i);
}

async function appPage(page) {
  const s = S.st.settings, a = S.st.app || {}, bb = a.betterbird || {}, w = s.window, cfg = s.betterbird;
  const name = (bb.name || 'betterbird').replace(/^./, c => c.toUpperCase());
  page.append(
    h('div', { class: 'card col' }, h('h3', {}, 'Window and startup'),
      checkField('Open in its own window (no tabs or address bar; needs Edge, Chrome, Chromium, Brave or Vivaldi, else a browser tab opens)', w.app_mode, v => saveSettings({ window: { app_mode: v } }, 'Saved. It applies the next time the app opens a window.')),
      checkField('Stop the app when its window is closed (a running import is allowed to finish first, up to 2 minutes)', w.quit_on_close, v => saveSettings({ window: { quit_on_close: v } }, v ? 'Closing the window now stops the app.' : 'Closing the window leaves the app running in the background. Starting it again opens a window; Quit stops it.')),
      checkField('Show the console (terminal) window. Normally hidden; turn on to watch the app\'s messages live. Applies the next time the app starts.', w.show_console, v => saveSettings({ window: { show_console: v } }, 'Saved. Applies the next time the app starts.')),
      selectField('Interface size', String(w.ui_scale || 0), [['0', 'Automatic (follows the window size)'], ['80', '80%'], ['90', '90%'], ['100', '100%'], ['110', '110%'], ['125', '125%'], ['150', '150%']],
        async v => { await saveSettings({ window: { ui_scale: +v } }, 'Saved'); applyScale(); }, 'Ctrl and + / - / 0 also zoom the window.'),
      ...(a.native?.windows ? [selectField('Window style', w.engine || 'auto', [['auto', 'Own window with the app\'s own title bar (needs the native component)'], ['chromium', 'Browser app window (with the system title bar)']],
          v => saveSettings({ window: { engine: v } }, 'Saved. It applies the next time the app opens a window.')),
        h('div', { class: 'row' }, h('span', { class: 'pill ' + (a.native.available ? 'finished' : '') }, a.native.available ? 'native window component installed' : 'native window component not installed'),
          h('button', { onclick: guard(async () => { const r = await api('app/native/install', { body: {} }); toast(r.message); }) }, a.native.available ? 'Reinstall it' : 'Try to install it'))] : []),
      h('div', { class: 'small muted' }, 'With the console hidden, messages go to data/app.log inside the app folder. It only applies to the desktop shortcut (or app.pyw); Start.bat always shows its console. Only quitting while the window is the app\'s own window stops it: in a browser tab the app keeps running.')),
    h('div', { class: 'card col' }, h('h3', {}, `${name} (new mail source)`),
      h('div', { class: 'row' }, h('span', { class: 'pill ' + (bb.running ? 'finished' : '') }, bb.running === null || bb.running === undefined ? 'checking...' : bb.running ? `${name} is open` : `${name} is not open`),
        bb.hidden_by_us ? h('span', { class: 'pill' }, 'window hidden by this app') : '', h('div', { class: 'spacer' }),
        h('button', { class: 'primary', onclick: guard(async () => { const r = await api('betterbird/open', { body: {} }); toast(r.message || 'Opening'); }) }, bb.hide_mode === 'normal' ? `Open ${name}` : `Open ${name} (hidden)`),
        h('button', { onclick: guard(async () => { const r = await api('betterbird/show', { body: {} }); toast(r.message || 'Done'); }) }, 'Show its window')),
      checkField(`Show a banner at the top when ${name} is not open`, cfg.banner !== false, v => saveSettings({ betterbird: { banner: v } })),
      checkField(`Open ${name} by itself when this app starts (if it is not already open)`, !!cfg.auto_open, v => saveSettings({ betterbird: { auto_open: v } }, 'Saved. It applies the next time the app starts.')),
      selectField('When this app opens it', cfg.hide_mode || 'hidden', [['hidden', 'Hidden (no window, no taskbar button)'], ['minimized', 'Minimized to the taskbar'], ['normal', 'Normal window']],
        v => saveSettings({ betterbird: { hide_mode: v } }), bb.can_hide ? '' : 'Hiding works on Windows and macOS. On Linux the program opens normally.'),
      h('div', { class: 'grid2' },
        textField('Program name to watch for (betterbird, or thunderbird)', cfg.app_name || 'betterbird', v => saveSettings({ betterbird: { app_name: v.trim().toLowerCase() } })),
        textField('Full path to the program (leave empty to find it automatically)', cfg.exe_path || '', v => saveSettings({ betterbird: { exe_path: v.trim() } }))),
      h('div', { class: 'small muted' }, bb.found ? `Found: ${bb.exe}` : `Not found yet. Enter its full path above (for example C:\\Users\\you\\AppData\\Local\\Programs\\Betterbird\\betterbird.exe).`),
      h('div', { class: 'small muted' }, `${name} has no true "start hidden" switch, so on Windows the app hides its window right after it opens. "Show its window" (or the button here) brings it back. The mail still downloads while it is hidden; it only has to be running.`)),
    h('div', { class: 'card col' }, h('h3', {}, 'Sign-in codes and links'),
      checkField('Show a small window when a one-time code, a "confirm your account" link or a "yes, sign me in" link arrives', s.signin?.window !== false, v => saveSettings({ signin: { window: v } }, 'Saved')),
      h('div', { class: 'small muted' }, `It comes up over other programs, only for unread mail that arrived in the last 30 minutes. This app and ${name} have to be running (minimized is fine), and with a PIN the app has to be unlocked.`),
      h('div', { class: 'row' }, h('button', { onclick: guard(async () => { const r = await api('signin/example', { body: {} }); toast(r.ok ? 'The example opens at the bottom right.' : 'This copy of the app opens no windows.', !r.ok); }) }, 'Show an example'))),
    h('div', { class: 'card col' }, h('h3', {}, 'Install and shortcuts'),
      h('div', { class: 'small muted' }, `This copy lives in: ${a.root || S.st.root}`),
      h('div', { class: 'small muted' }, a.installed ? 'It is the installed copy.' : 'This is not the installed copy. To put the app on your C: drive with a desktop shortcut, run Install.bat (Windows), Install.command (Mac) or Install.sh (Linux) from the download. It carries your data and settings over.'),
      h('div', { class: 'row' },
        h('button', { onclick: guard(async () => { const r = await api('app/shortcut', { body: { kind: 'desktop' } }); toast('Desktop shortcut: ' + r.path); }) }, 'Make a desktop shortcut'),
        h('button', { onclick: guard(async () => { const r = await api('app/shortcut', { body: { kind: 'start' } }); toast('Start menu shortcut: ' + r.path); }) }, 'Make a Start menu shortcut')),
      h('div', { class: 'small muted' }, 'The shortcut starts the app with no terminal window and opens its own window. Update the app with Settings > Update; the shortcut keeps working.')));
}

async function ai(page) {
  const a = S.st.settings.ai, info = S.st.ai;
  const prov = h('select', {}, [['anthropic', 'Claude API (online)'], ['ollama', 'Ollama (on this computer)']].map(([v, l]) => h('option', { value: v, selected: a.provider === v }, l)));
  prov.addEventListener('change', guard(() => saveSettings({ ai: { provider: prov.value } }).then(() => VIEWS.settings())));
  const out = h('div', { class: 'small' });
  page.append(h('div', { class: 'card col' }, h('h3', {}, 'AI step'),
    h('p', { class: 'lead', style: 'margin:0' }, 'The AI only sees senders the rules could not place. Mail is grouped by sender, so a few calls cover thousands of emails. Your own rules and manual moves are never overwritten.'),
    h('label', { class: 'field' }, h('span', {}, 'Provider'), prov),
    a.provider === 'anthropic' ? [textField('Model', a.model, v => saveSettings({ ai: { model: v } })),
      h('div', { class: 'small' }, `API key: ${info.key_set ? 'found in the environment' : 'NOT set. Start the app from a terminal where ANTHROPIC_API_KEY is set.'} · anthropic package: ${info.sdk_installed ? 'installed' : 'downloads on first use'}`)]
      : [textField('Ollama address', a.ollama_url, v => saveSettings({ ai: { ollama_url: v } })), textField('Ollama model', a.ollama_model, v => saveSettings({ ai: { ollama_model: v } }), 'For example llama3.1:8b. Run "ollama pull" for it first.'),
        h('div', { class: 'small muted' }, 'Runs offline: nothing leaves this computer. An address on another computer is refused, unless you allow it in Settings > Writing mail. That switch covers sorting as well as replies: sender addresses, subjects and previews are then sent to that computer.')],
    h('div', { class: 'grid2' }, numField('Sender groups per request', a.groups_per_call, v => saveSettings({ ai: { groups_per_call: v } })), numField('Sample subjects per sender', a.samples_per_group, v => saveSettings({ ai: { samples_per_group: v } }))),
    checkField('Send a short body preview (about 150 characters) with each sender', a.send_snippets, v => saveSettings({ ai: { send_snippets: v } })),
    a.provider === 'anthropic' ? h('div', { class: 'small', style: 'color:var(--warn)' }, 'With the Claude API, sender addresses, sample subjects and previews are sent online. Choose Ollama to keep everything local.') : null,
    h('div', { class: 'row' }, h('button', { onclick: guard(async () => { out.textContent = 'Testing…'; const r = await api('ai/test'); out.textContent = (r.ok ? '✓ ' : '✗ ') + r.message; out.style.color = r.ok ? 'var(--good)' : 'var(--bad)'; }) }, 'Test connection'), out)));
}

async function themes(page) {
  const all = await api('themes'); S.themes = all; const cur = S.st.settings.theme;
  const grid = h('div', { style: 'display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:12px' });
  Object.entries(all).forEach(([id, t]) => grid.append(h('div', { class: 'theme-card' + (id === cur ? ' on' : ''), onclick: guard(async () => { await saveSettings({ theme: id }); applyTheme(id); VIEWS.settings(); }) },
    h('div', { class: 'row' }, h('b', {}, t.name), h('span', { class: 'pill' }, t.mode)),
    h('div', { class: 'swatch', style: 'margin-top:8px' }, ['ground', 'panel', 'ink', 'accent', 'bad'].map(k => h('i', { style: `background:${t.vars[k]}` }))))));
  const custom = all.custom || { name: 'Custom', mode: 'light', vars: { ...all.harbor.vars } };
  const pick = (k, val) => { const el = h('input', { type: 'color', value: /^#[0-9a-f]{6}$/i.test(val) ? val : '#888888', style: 'padding:0;height:30px' });
    el.addEventListener('input', () => { custom.vars[k] = el.value; applyTheme('custom'); S.themes.custom = custom; }); return h('label', { class: 'field' }, h('span', {}, k), el); };
  const colorKeys = Object.keys(custom.vars).filter(k => /^#/.test(custom.vars[k]));
  const mode = h('select', { style: 'width:auto' }, ['light', 'dark'].map(m => h('option', { value: m, selected: custom.mode === m }, m)));
  page.append(h('div', { class: 'card' }, h('h3', { style: 'margin-bottom:10px' }, 'Pick a theme'), grid),
    h('div', { class: 'card col' }, h('h3', {}, 'Your own theme'), h('p', { class: 'lead', style: 'margin:0' }, 'Changes show live. Save to keep them, then pick "Custom" above.'),
      h('div', { style: 'display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:10px' }, colorKeys.map(k => pick(k, custom.vars[k]))),
      h('div', { class: 'row' }, h('span', { class: 'muted' }, 'Mode'), mode, h('div', { class: 'spacer' }),
        h('button', { onclick: guard(async () => { applyTheme(cur); VIEWS.settings(); }) }, 'Undo preview'),
        h('button', { class: 'primary', onclick: guard(async () => { custom.mode = mode.value; custom.name = 'Custom'; const data = { ...all, custom };
          await api('config/file', { method: 'PUT', body: { name: 'themes.json', text: JSON.stringify(data, null, 2) } }); await saveSettings({ theme: 'custom' }, 'Custom theme saved'); S.themes = data; applyTheme('custom'); VIEWS.settings(); }) }, 'Save custom theme'))));
}

async function files(page) {
  const names = await api('config/files'); const T = S.ui.set;
  T.file = S.ui.file && names.includes(S.ui.file) ? S.ui.file : (T.file || names[0]); delete S.ui.file;
  const sel = h('select', { style: 'width:auto', onchange: e => { T.file = e.target.value; VIEWS.settings(); } }, names.map(n => h('option', { value: n, selected: n === T.file }, n)));
  const f = await api('config/file?name=' + T.file);
  const ta = h('textarea', { rows: 26, spellcheck: false, style: 'width:100%;tab-size:2' }, f.text); ta.value = f.text;
  const msg = h('span', { class: 'small' });
  const check = () => { try { JSON.parse(ta.value); msg.textContent = 'Valid JSON'; msg.style.color = 'var(--good)'; return true; } catch (e) { msg.textContent = e.message; msg.style.color = 'var(--bad)'; return false; } };
  ta.addEventListener('input', debounce(check, 200));
  const help = { 'rules_user.json': 'Your rules. They run first.', 'rules_common.json': 'Built-in rules for both accounts.', 'rules_proton.json': 'Extra built-in rules for Proton only.', 'rules_gmail.json': 'Extra built-in rules for Gmail only (Gmail category hints).',
    'risk.json': 'What counts as urgent: rules, brand look-alike list, labels.', 'themes.json': 'Colours for every theme.', 'settings.json': 'All settings. The Settings tabs edit this file.' }[T.file] || '';
  page.append(h('div', { class: 'card col' }, h('div', { class: 'row' }, h('h3', {}, 'Config files'), sel, h('span', { class: 'muted small' }, help), h('div', { class: 'spacer' }), msg),
    ta, h('div', { class: 'row' }, h('span', { class: 'small muted' }, 'Rules and risk files are checked before saving. The previous version is kept as a .bak file next to it.'), h('div', { class: 'spacer' }),
      h('button', { onclick: () => VIEWS.settings() }, 'Revert'),
      h('button', { class: 'primary', onclick: guard(async () => { if (!check()) return toast('Fix the JSON first', true); await api('config/file', { method: 'PUT', body: { name: T.file, text: ta.value } }); await refresh(false);
        if (T.file === 'themes.json') { S.themes = await api('themes'); applyTheme(S.st.settings.theme); } if (T.file === 'settings.json') applyTheme(S.st.settings.theme);
        toast(T.file.startsWith('rules') || T.file === 'risk.json' ? 'Saved. Press Run on "Rules and risk" to re-sort.' : 'Saved'); }) }, 'Save'))));
  check();
}

async function betterbird(page) {
  const b = S.st.betterbird, cfg = S.st.settings.betterbird;
  const ago = t => !t ? 'never' : (Date.now() / 1000 - t < 90 ? 'just now' : new Date(t * 1000).toLocaleTimeString());
  const tokenBox = h('input', { type: 'text', readonly: true, value: b.token, class: 'mono' });
  setTimeout(drawLink);   // once the page is on the screen
  page.append(
    h('div', { class: 'card col' }, h('div', { class: 'row' }, h('h3', {}, 'Betterbird sync'), h('div', { class: 'spacer' }),
      h('button', { class: 'small', onclick: guard(async () => { await refresh(false); toast(b.link === S.st.betterbird.link ? 'Checked: ' + LINK_TEXT[S.st.betterbird.link][0].toLowerCase() + '.' : 'Updated.'); VIEWS.settings(); }) }, 'Check again')),
      h('div', { id: 'linkstate', role: 'status', style: 'border-radius:6px' }),
      b.connected && !b.send_ready ? h('div', { class: 'alert lv2', style: 'border-radius:6px' }, h('b', {}, 'The add-on does not match. '), addonProblem(b)) : null,
      b.https?.error ? h('div', { class: 'alert lv2', style: 'border-radius:6px' }, h('b', {}, 'HTTPS does not work, so the add-on cannot connect. '), b.https.error) : null,
      h('p', { class: 'lead', style: 'margin:0' }, 'A small add-on inside Betterbird (or Thunderbird) sends your mail to this app on 127.0.0.1, over an encrypted connection (HTTPS). It works for any account Betterbird has: Gmail, Outlook, Proton Bridge, IMAP. Each Betterbird account becomes a profile here, matched by its email address.'),
      h('div', { class: 'small muted' }, `Add-on last heard from: ${ago(b.last_seen)} · Last sync: ${b.last_sync ? `${b.last_sync.at} (${pname(b.last_sync.profile)})` : 'never'}`),
      (() => { const e = b.addon_ev || {}, t = v => v ? ago(v / 1000) : 'never';
        return h('div', { class: 'small muted' }, `Add-on ${b.addon || 'unknown'} · Betterbird new-mail event: ${e.events ? `fired ${e.events} time(s), last ${t(e.last_event)}` : 'has not fired since the add-on started'} · Other signals (folder count / moved / sent / count watcher): ${e.folder_ev || 0} / ${e.moved_ev || 0} / ${e.sent_ev || 0} / ${e.watch_ev || 0} (watching ${e.watch_n || 0} folders), last ${t(e.last_signal)} · Last check: ${t(e.last_check)} · Last new mail found by a check: ${t(e.last_new)}`); })(),
      h('div', { class: 'row' }, h('button', { class: 'primary', onclick: guard(async () => { await api('betterbird/sync', { body: {} }); await refresh(false); toast('Sync requested. Betterbird picks it up within a minute, or when you press the toolbar button there.'); VIEWS.settings(); }) }, 'Sync now'),
        b.want_sync ? h('span', { class: 'small muted' }, 'Waiting for Betterbird to pick up the request…') : null)),
    h('div', { class: 'card col' }, h('h3', {}, 'Set it up'),
      h('div', {}, h('b', {}, '1. Install the add-on. '), h('button', { class: 'small primary', onclick: guard(saveAddon) }, `Save the add-on (${b.addon_bundled || ''}) to Downloads`), ' ',
        h('span', { class: 'small muted' }, `Betterbird is running: ${b.addon || 'not seen yet'}.`),
        h('div', { class: 'small muted' }, 'In Betterbird: Tools > Add-ons and Themes > the gear > Install Add-on From File. Then restart Betterbird. It will say that the add-on has full access: sending your mail without opening a write window needs that. The add-on is not signed by Mozilla. If Betterbird refuses it, set xpinstall.signatures.required to false (Settings > General > Config Editor), or use "Debug Add-ons > Load Temporary Add-on" and pick the manifest.json inside the unzipped file (lasts until Betterbird restarts).')),
      h('div', {}, h('b', {}, '2. Link them. '), 'The add-on opens a page in Betterbird when it is not linked (or press the Sync Sorter button there). Press Link with Email Sorter on it, then Yes here if both show the same number.',
        h('div', { class: 'small muted', style: 'margin-top:8px' }, 'Or paste this pairing code on that page:'), h('div', { class: 'row', style: 'flex-wrap:nowrap;margin-top:6px' }, tokenBox,
        h('button', { onclick: () => navigator.clipboard.writeText(b.token).then(() => toast('Copied')) }, 'Copy'),
        h('button', { class: 'danger', onclick: guard(async () => { await api('betterbird/token/reset', { body: {} }); await refresh(false); VIEWS.settings(); toast('New pairing code. Link the add-on again.'); }) }, 'New code')),
        h('div', { class: 'small muted' }, 'The code is what keeps other programs on this computer out: the add-on can read, send and move your mail, so both sides prove they know the code, and every request is signed with it. It crosses the connection only once, encrypted, when you link with the button and say yes.'),
        h('details', { class: 'small muted' }, h('summary', {}, 'The certificate of the encrypted connection'),
          h('p', {}, 'The app makes a new certificate each time it starts. The add-on accepts this one by itself, after the app has proved with the pairing code that it is its own. If you would rather be asked each time, switch off "Trust Email Sorter\'s own certificate without asking" in the add-on\'s options, and compare the fingerprint it shows with this one:'),
          h('code', { style: 'word-break:break-all' }, b.https?.fp ? b.https.fp.toUpperCase().match(/../g).join(':') : 'not made yet'))),
      h('div', {}, h('b', {}, '3. Sync. '), 'Press the "Sync Sorter" toolbar button in Betterbird, press Sync now here, or just leave both running: the add-on syncs when the app starts and on the schedule below.')),
    mailboxCard(),
    h('div', { class: 'card col' }, h('h3', {}, 'Sync options'),
      checkField('Sync automatically (new mail is sent as Betterbird receives it, and checked on the schedule below)', cfg.auto_sync, v => saveSettings({ betterbird: { auto_sync: v } })),
      numField('Minutes between automatic checks (1 is quick and light, 0 = never)', cfg.sync_minutes, v => saveSettings({ betterbird: { sync_minutes: v } })),
      checkField('Create a profile for each Betterbird account that does not have one yet', cfg.auto_create_profiles, v => saveSettings({ betterbird: { auto_create_profiles: v } })),
      h('div', { class: 'small muted' }, (mailboxOn() ? 'Syncing only reads mail. ' : 'The add-on only reads mail. It never changes, moves or deletes anything in Betterbird. ') + 'A message is sent once. The add-on sends new mail when Betterbird reports it (add-on 1.5 or newer), and also checks on your schedule in case that event is missed: the check only looks at recent mail, so it is light. A full check runs when Betterbird starts and every 6 hours. Mail can only be seen once Betterbird itself has downloaded it, so also keep the check inside Betterbird (Account Settings > Server Settings > Check for new messages every N minutes) short. Sorting here never moves mail inside Betterbird: use the filter reports for that.')));
}


async function security(page) {
  const sc = S.st.security || {};
  const pw = ph => h('input', { type: 'password', placeholder: ph, autocomplete: 'off' });
  if (!sc.pin) {
    const a = pw('New PIN (6+ characters)'), b = pw('Repeat the PIN');
    page.append(h('div', { class: 'card col' }, h('h3', {}, 'PIN and encryption: off'),
      h('p', { class: 'lead', style: 'margin:0' }, 'Without a PIN your data sits in plain files in this folder. The app still only opens from the one-time link, so other programs on this computer cannot read it through the web page, but anyone who can open the files can.'),
      a, b, h('div', {}, h('button', { class: 'primary', disabled: !sc.available, onclick: guard(async () => {
        if (a.value !== b.value) throw new Error('The two PINs differ.');
        toast('Encrypting…'); await api('auth/setup', { body: { pin: a.value } }); await refresh(false); VIEWS.settings(); toast('PIN set. Data encrypted.'); }) }, 'Set PIN and encrypt my data')),
      sc.available ? null : h('div', { class: 'small err' }, 'The "cryptography" package is not installed and could not be downloaded, so encryption is unavailable.')));
  } else {
    const o = pw('Current PIN'), n = pw('New PIN'), n2 = pw('Repeat new PIN'), off = pw('PIN, to turn encryption off');
    page.append(
      h('div', { class: 'card col' }, h('h3', {}, 'PIN and encryption: on'),
        h('p', { class: 'lead', style: 'margin:0' }, 'The app asks for the PIN when it starts and after it locks. It locks by itself when idle, when you press Lock, and when you quit.'),
        numField('Lock after this many idle minutes (0 = never; a running job delays it)', sc.auto_lock_minutes, v => api('auth/autolock', { body: { minutes: v } }).then(() => refresh(false)))),
      h('div', { class: 'card col' }, h('h3', {}, 'Change PIN'), o, n, n2,
        h('div', {}, h('button', { onclick: guard(async () => { if (n.value !== n2.value) throw new Error('The two PINs differ.'); await api('auth/change', { body: { old: o.value, new: n.value } }); o.value = n.value = n2.value = ''; toast('PIN changed.'); }) }, 'Change PIN'))),
      h('div', { class: 'card col' }, h('h3', {}, 'Turn encryption off'), off,
        h('div', {}, h('button', { class: 'danger', onclick: guard(async () => { await api('auth/disable', { body: { pin: off.value } }); await refresh(false); location.reload(); }) }, 'Decrypt everything and remove the PIN'))));
  }
  page.append(h('div', { class: 'card col' }, h('h3', {}, 'What this does and does not protect'),
    h('ul', { class: 'small', style: 'margin:0;padding-left:18px;line-height:1.6' },
      h('li', {}, 'Encrypted on disk (AES-256-GCM, key from your PIN with scrypt): the database, settings, your rules, the reports and mail received from Betterbird.'),
      h('li', {}, 'Not encrypted: your original export folders (they are only ever read) and the built-in rules and themes.'),
      h('li', {}, `While unlocked, a working copy of the database is held ${sc.memory_backed ? 'in memory (RAM disk)' : 'in a private temporary folder'} and wiped when you lock or quit. If the computer loses power it can be left behind until the next start.`),
      h('li', {}, 'A short PIN can be guessed by someone who copies the encrypted files. Use 10 or more characters if the computer is shared or the files are backed up elsewhere.'),
      h('li', {}, 'There is no way to recover a forgotten PIN. Delete the data folder and config/vault.json, then import again.'),
      h('li', {}, 'On SSDs, overwriting a deleted plaintext file is best effort. Turn the PIN on before importing for the cleanest result.'),
      h('li', {}, 'The AI step sends sender addresses, subjects and short previews to the Claude API when that provider is chosen. Choose Ollama in Settings > AI to keep it offline.'))));
}


/* ---------- Replies: your details, local AI, sending, ready-made replies ---------- */
async function replies(page) {
  const r = S.st.settings.reply, data = await api('reply/user-templates');
  const area = (label, value, onSave, rows = 3) => { const t = h('textarea', { rows }); t.value = value; t.addEventListener('change', guard(() => onSave(t.value))); return h('label', { class: 'field' }, h('span', {}, label), t); };
  const tone = h('select', {}, [['friendly', 'Friendly'], ['formal', 'Formal'], ['brief', 'Brief'], ['neutral', 'Neutral']].map(([v, l]) => h('option', { value: v, selected: r.tone === v }, l)));
  tone.addEventListener('change', guard(() => saveSettings({ reply: { tone: tone.value } })));
  const test = h('div', { class: 'small muted' });
  page.append(
    h('div', { class: 'card col' }, h('h3', {}, 'About you'),
      h('p', { class: 'lead', style: 'margin:0' }, 'Used by the ready-made replies and the AI when you answer an email in Mail.'),
      h('div', { class: 'grid2' }, textField('Your name (for sign-offs)', r.my_name, v => saveSettings({ reply: { my_name: v } })), textField('Language to write in', r.language, v => saveSettings({ reply: { language: v } }))),
      area('Signature (added under every message you start here; the one set in Betterbird is not used here)', r.signature, v => saveSettings({ reply: { signature: v } })),
      profs().length ? h('div', { class: 'col' }, h('div', { class: 'small muted' }, 'A different signature for one profile. Leave it empty to use the signature above.'),
        profs().map(p => area('Signature for ' + p.name, (r.signatures || {})[p.id] || '', v => saveSettings({ reply: { signatures: { [p.id]: v } } })))) : null,
      h('label', { class: 'field' }, h('span', {}, 'Usual tone'), tone)),
    h('div', { class: 'card col' }, h('h3', {}, 'Local AI for writing replies'),
      h('p', { class: 'lead', style: 'margin:0' }, 'Uses Ollama on this computer, so the email you are answering never leaves it. Install Ollama, then run for example: ollama pull llama3.1:8b. The address comes from Settings > AI.'),
      textField('Model for replies (empty = the Ollama model from Settings > AI)', r.model, v => saveSettings({ reply: { model: v } })),
      checkField('Allow an Ollama address that is not on this computer, for replies and for the AI sort step (mail data is sent there)', r.allow_remote_model, v => saveSettings({ reply: { allow_remote_model: v } })),
      h('div', { class: 'row' }, h('button', { onclick: guard(async () => { test.textContent = 'Testing…'; const t = await api('reply/ai-test'); test.textContent = t.ok ? `${t.message} Sample: ${t.sample}` : t.message; test.style.color = t.ok ? '' : 'var(--bad)'; }) }, 'Test the AI'), test)),
    templatesCard(data));
}

function templatesCard(data) {
  const card = h('div', { class: 'card col' });
  let mine = data.templates.slice();
  const save = async msg => { const r = await api('reply/user-templates', { body: { templates: mine } }); mine = r.templates; toast(msg || 'Saved'); VIEWS.settings(); };
  function edit(t) {
    const name = h('input', { type: 'text', value: t?.name || '', placeholder: 'Name' }), group = h('input', { type: 'text', value: t?.group || 'Mine', placeholder: 'Group' });
    const text = h('textarea', { rows: 8 }); text.value = t?.text || '';
    modal(t ? 'Edit ready-made reply' : 'New ready-made reply', h('div', { class: 'col' }, h('div', { class: 'grid2' }, h('label', { class: 'field' }, h('span', {}, 'Name'), name), h('label', { class: 'field' }, h('span', {}, 'Group'), group)),
      h('label', { class: 'field' }, h('span', {}, 'Text'), text), h('div', { class: 'small muted' }, 'You can use {name} (their first name), {sender}, {subject} and {my_name}.')),
      [{ label: 'Cancel' }, { label: 'Save', cls: 'primary', run: async () => { if (!text.value.trim()) throw new Error('Type the text'); const item = { id: t?.id, name: name.value, group: group.value, text: text.value }; mine = t ? mine.map(x => x.id === t.id ? item : x) : [...mine, item]; await save(); } }], true);
  }
  card.append(h('div', { class: 'row' }, h('h3', {}, 'Ready-made replies'), h('div', { class: 'spacer' }), h('button', { class: 'small primary', onclick: () => edit(null) }, 'New reply…')),
    h('p', { class: 'lead', style: 'margin:0' }, `${data.builtin.length} come with the app. Yours (★) are kept separately, are encrypted with your PIN, and are never replaced by an update.`),
    mine.length ? h('table', {}, mine.map(t => h('tr', {}, h('td', {}, '★ ', h('b', {}, t.name), h('div', { class: 'small muted' }, t.group)), h('td', { class: 'small' }, t.text.slice(0, 90) + (t.text.length > 90 ? '…' : '')),
      h('td', {}, h('button', { class: 'small', onclick: () => edit(t) }, 'Edit'), ' ', h('button', { class: 'small danger', onclick: guard(async () => { mine = mine.filter(x => x.id !== t.id); await save('Deleted'); }) }, 'Delete'))))) : h('div', { class: 'muted small' }, 'You have not added any yet.'),
    h('details', {}, h('summary', { class: 'small muted', style: 'cursor:pointer' }, 'Show the built-in ones'),
      h('table', {}, data.builtin.map(t => h('tr', {}, h('td', {}, h('b', {}, t.name), h('div', { class: 'small muted' }, t.group)), h('td', { class: 'small' }, t.text.replace(/\n+/g, ' ').slice(0, 110) + '…'))))));
  return card;
}

/* ---------- Performance ---------- */
async function performance(page) {
  const cores = S.st.cores || 1, p = S.st.settings.performance;
  const pick = (label, key, auto) => {
    const sel = h('select', {}, h('option', { value: 0, selected: !p[key] }, auto), Array.from({ length: Math.min(cores, 32) }, (_, i) => i + 1).map(n => h('option', { value: n, selected: p[key] === n }, `${n} ${n === 1 ? 'core' : 'cores'}`)));
    sel.addEventListener('change', guard(() => saveSettings({ performance: { [key]: +sel.value } })));
    return h('label', { class: 'field' }, h('span', {}, label), sel);
  };
  page.append(h('div', { class: 'card col' }, h('h3', {}, 'Speed'),
    h('p', { class: 'lead', style: 'margin:0' }, `This computer has ${cores} ${cores === 1 ? 'core' : 'cores'}. Importing a large mailbox for the first time is the slow part, so it uses every core by default. After that only new mail is read, so it uses half of them and leaves the computer free for other things.`),
    h('div', { class: 'grid2' }, pick('First import of a mailbox', 'first_import_workers', `Automatic (all ${cores})`), pick('Every import after that', 'workers', `Automatic (${Math.max(1, Math.floor(cores / 2))})`)),
    h('div', { class: 'small muted' }, 'A job shows how many cores it is using. The change applies to the next import. Using more cores than the computer has does nothing, and very small imports run on one core anyway.')));
  const sch = S.st.settings.schedule || { enabled: false, minutes: 60 };
  const on = h('input', { type: 'checkbox', checked: !!sch.enabled }), mins = h('input', { type: 'number', min: 5, max: 1440, value: sch.minutes || 60, style: 'width:90px' });
  on.addEventListener('change', guard(() => saveSettings({ schedule: { enabled: on.checked } })));
  mins.addEventListener('change', guard(() => saveSettings({ schedule: { minutes: Math.max(5, +mins.value || 60) } })));
  page.append(h('div', { class: 'card col' }, h('h3', {}, 'Automatic import and sort'),
    h('p', { class: 'lead', style: 'margin:0' }, 'While this app is open, re-read your export folders, apply your rules and rewrite the reports on a timer, and ask Betterbird to sync. It never runs the AI step, never sends anything and never changes your mailbox. The Tools tab digest shows what is new.'),
    h('label', { class: 'row' }, on, h('span', {}, 'Run automatically while the app is open')),
    h('label', { class: 'row' }, h('span', {}, 'Every'), mins, h('span', {}, 'minutes (at least 5)'))));
}

/* ---------- Update: from GitHub, with the Windows installer ---------- */
async function updatePage(page) {
  const card = h('div', { class: 'card col' }), result = h('div', { class: 'col' });
  const ver = S.st.app_version, test = S.st.app?.edition === 'test';
  const checkBtn = h('button', { onclick: guard(check) }, 'Check for updates');
  const clear = () => { result.innerHTML = ''; return result; };
  async function check() {
    checkBtn.disabled = true; clear().append(h('div', { class: 'muted' }, 'Asking GitHub…'));
    try { offer(await api('update/check')); } catch (e) { clear().append(h('div', { style: 'color:var(--bad)' }, e.message)); } finally { checkBtn.disabled = false; }
  }
  function offer(r) {
    clear();
    if (!r.newer) { result.append(h('div', {}, h('b', {}, 'You have the newest version.'), ` (${r.have})`)); return; }
    const n = r.newer;
    const install = h('button', { class: 'primary', onclick: () => modal('Install version ' + n.version + '?', h('div', { class: 'col' },
      h('div', {}, `The app downloads ${n.setup.name} (${Math.round(n.setup.size / 1e6)} MB) from GitHub, checks it against the release's checksum, then closes and runs it. The installer updates the app and opens it again in a minute or so.`),
      h('div', { class: 'small muted' }, 'Your mail data, settings, PIN and your own rules are kept. A running import must finish first. If you use a PIN, enter it again afterwards.')),
      [{ label: 'Cancel' }, { label: 'Download and install', cls: 'primary', run: async () => {
        install.disabled = true;
        try { await api('update/install', { body: { version: n.version } }); } catch (e) { install.disabled = false; throw e; }
        follow();
      } }]) }, 'Download and install');
    appendAll(result, h('div', {}, h('b', {}, `Version ${n.version} is available.`), ` You have ${r.have}.`),
      n.notes ? h('details', {}, h('summary', { class: 'small' }, 'What is in it'), h('div', { class: 'small muted', style: 'white-space:pre-wrap;max-height:200px;overflow:auto' }, n.notes)) : null,
      r.can_install ? h('div', { class: 'row' }, install)
        : h('div', { class: 'small' }, 'This copy was not installed with the Windows installer, so it cannot update itself. ', h('a', { href: n.page, target: '_blank', rel: 'noopener' }, 'Download it from GitHub'), '.'));
  }
  // The update runs in the app, not in this page: leaving Settings and coming back shows how far it is.
  async function follow() {
    checkBtn.disabled = true;
    const fill = h('i', { style: 'width:0;transition:width .3s' }), btn = h('button', { class: 'primary', disabled: true }, 'Updating…'), text = h('span', { class: 'small muted', role: 'status' });
    clear().append(h('div', { class: 'row' }, btn, text), h('div', { class: 'bar', style: 'width:100%' }, fill));
    const mb = n => (n / 1e6).toFixed(n < 1e7 ? 1 : 0);
    let last = '', missed = 0;
    while (card.isConnected) {
      let p;
      try { p = await api('update/status'); missed = 0; } catch (e) { if (['starting', 'closing'].includes(last) || ++missed > 8) return installing(); }
      if (p) {
        last = p.state;
        const part = p.total ? Math.min(1, p.done / p.total) : 0;
        if (p.state === 'failed') { checkBtn.disabled = false; clear().append(h('div', { style: 'color:var(--bad)' }, p.error), h('div', { class: 'small muted' }, 'The app was not changed. Press Check for updates to try again.')); return; }
        if (p.state === 'closing') return installing();
        if (p.state === 'idle') { checkBtn.disabled = false; clear(); return; }
        btn.textContent = { looking: 'Starting…', downloading: 'Downloading…', checking: 'Checking…', starting: 'Installing…' }[p.state];
        text.textContent = p.state === 'downloading' ? `${mb(p.done)} of ${mb(p.total)} MB (${Math.floor(part * 100)}%)` : { looking: 'Asking GitHub for the files', checking: 'Checking the download against the release\'s checksum', starting: 'Starting the installer' }[p.state];
        fill.style.width = (p.state === 'downloading' ? part * 100 : p.state === 'looking' ? 0 : 100) + '%';
      }
      await new Promise(r => setTimeout(r, 500));
    }
  }
  const installing = () => { document.body.innerHTML = '<div class="empty"><h2>Installing the update</h2><p>The app closes now and the installer takes over. It shows its own progress window, and Email Sorter opens again when it is done.</p></div>'; };
  card.append(h('h3', {}, 'Updates'),
    h('p', { class: 'lead', style: 'margin:0' }, `Installed version: ${ver}${test ? ' (test edition: it follows the test releases)' : ''}. The app looks for updates only when you press the button; it asks GitHub and sends nothing about you.`),
    h('div', { class: 'row' }, checkBtn), result,
    h('div', { class: 'small muted' }, 'You can also run a newer EmailSorter-Setup .exe from the Releases page yourself; it updates this copy the same way.'));
  page.append(card);
  api('update/status').then(p => { if (!['idle', 'failed'].includes(p.state)) follow(); }).catch(() => {});
}
