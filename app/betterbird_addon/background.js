/* Email Sorter sync: sends mail from Betterbird/Thunderbird to the Email Sorter app on this computer.
   It only talks to 127.0.0.1. Flow per account: hello -> have (which ids are new) -> push (raw mail) -> done. */
const PORTS = Array.from({ length: 40 }, (_, i) => 8765 + i);
const SKIP_FOLDERS = new Set(["templates", "outbox"]);
const PRIORITY = { inbox: 0, sent: 1, drafts: 2, junk: 3, trash: 4 };
const BATCH_BYTES = 3_000_000, BATCH_COUNT = 25, HAVE_CHUNK = 1500;
let syncing = false, lastAutoSync = 0, newMailTimer = null, appBase = null, autoSyncOn = true, startupChecked = false;
const sk = (id, type) => id + (type === "inbox" ? "|i" : "|o");   // an inbox copy and a sent copy of one message (mail to yourself) are different
const seen = new Set(), diag = { events: 0, last_event: 0, last_check: 0, last_new: 0, checks: 0, folder_ev: 0, moved_ev: 0, sent_ev: 0, watch_ev: 0, watch_n: 0, last_signal: 0 };   // seen: mail already sent this session, so a quick check can skip the app when nothing is new
const pendingNew = new Map();   // headerMessageId -> {m, folder}: mail Betterbird just told us about
const CAPS = ["compose-v5"];   // tells the app this add-on opens the write window (and cannot send); others are never handed anything to open

const store = {
  get: async keys => messenger.storage.local.get(keys),
  set: async obj => messenger.storage.local.set(obj),
};

// Every call is signed (see sign.js); the pairing code stays in this add-on and is never sent.
const api = (base, code, path, body) => SIGN.call(base, code, path, body);

async function findApp() {
  const { lastBase } = await store.get("lastBase");
  const candidates = [...(/^http:\/\/127\.0\.0\.1:\d{4,5}$/.test(lastBase || "") ? [lastBase] : []), ...PORTS.map(p => `http://127.0.0.1:${p}`)];
  for (const base of candidates) {
    try {
      const ctl = new AbortController(); const t = setTimeout(() => ctl.abort(), 700);
      const r = await fetch(base + "/api/ingest/hello", { signal: ctl.signal }); clearTimeout(t);
      const j = await r.json();
      if (j.app === "email-sorter") { await store.set({ lastBase: base }); appBase = base; return base; }
    } catch (e) { /* not this port */ }
  }
  return null;
}

function toBase64(bytes) {
  let s = ""; const CH = 0x8000;
  for (let i = 0; i < bytes.length; i += CH) s += String.fromCharCode.apply(null, bytes.subarray(i, i + CH));
  return btoa(s);
}
async function rawBytes(id) {
  const r = await messenger.messages.getRaw(id);
  if (typeof r === "string") {
    // older versions return a binary string; fall back to UTF-8 if it holds wide characters
    let wide = false; for (let i = 0; i < r.length; i++) if (r.charCodeAt(i) > 255) { wide = true; break; }
    if (wide) return new TextEncoder().encode(r);
    const out = new Uint8Array(r.length); for (let i = 0; i < r.length; i++) out[i] = r.charCodeAt(i); return out;
  }
  return new Uint8Array(await r.arrayBuffer());
}

async function foldersOf(account) {
  let list = account.folders;
  if (!list && messenger.folders && messenger.folders.getSubFolders) list = await messenger.folders.getSubFolders(account, true);
  const flat = [];
  const walk = fs => (fs || []).forEach(f => { flat.push(f); if (f.subFolders) walk(f.subFolders); });
  walk(list);
  return flat;
}

async function listHeaders(account) {
  const found = new Map();
  for (const folder of await foldersOf(account)) {
    const type = (folder.type || "").toLowerCase();
    if (SKIP_FOLDERS.has(type)) continue;
    let page = await messenger.messages.list(folder);
    while (true) {
      for (const m of page.messages) {
        const id = m.headerMessageId; if (!id) continue;
        const prio = PRIORITY[type] ?? 5, have = found.get(id);
        if (!have || prio < have.prio) found.set(id, { prio, id, localId: m.id, read: m.read, flagged: m.flagged, tags: m.tags || [], folder_type: type, folder_path: folder.path || folder.name || "" });
      }
      if (!page.id) break;
      page = await messenger.messages.continueList(page.id);
      if (!page.messages.length && !page.id) break;
    }
  }
  return [...found.values()];
}

// Cheap listing for the scheduled check: only mail dated after `sinceMs` in each folder (no walk through the whole mailbox).
async function listRecent(account, sinceMs) {
  const found = new Map();
  for (const folder of await foldersOf(account)) {
    const type = (folder.type || "").toLowerCase();
    if (SKIP_FOLDERS.has(type)) continue;
    let page = await messenger.messages.query({ folder, fromDate: new Date(sinceMs) });
    while (true) {
      for (const m of page.messages) {
        const id = m.headerMessageId; if (!id) continue;
        const prio = PRIORITY[type] ?? 5, have = found.get(id);
        if (!have || prio < have.prio) found.set(id, { prio, id, localId: m.id, read: m.read, flagged: m.flagged, tags: m.tags || [], folder_type: type, folder_path: folder.path || folder.name || "" });
      }
      if (!page.id) break;
      page = await messenger.messages.continueList(page.id);
      if (!page.messages.length && !page.id) break;
    }
  }
  return [...found.values()];
}

async function syncAccount(base, token, account, progress, sinceMs) {
  const idents = (account.identities || []).map(i => i.email).filter(Boolean);
  if (!idents.length) return { skipped: true };
  let headers;
  if (sinceMs) { try { headers = await listRecent(account, sinceMs); } catch (e) { headers = await listHeaders(account); } }
  else headers = await listHeaders(account);
  if (sinceMs) headers = headers.filter(h => !seen.has(sk(h.id, h.folder_type)));   // quick check: only what we have not already dealt with
  const byId = new Map(headers.map(h => [h.id, h]));
  let profile = null; const missing = [];
  const ids = [...byId.keys()];
  if (sinceMs && !ids.length) return { checked: 0, new: 0, failed: 0 };   // nothing new: no call to the app at all
  for (let i = 0; i < ids.length || i === 0; i += HAVE_CHUNK) {
    const r = await api(base, token, "/api/ingest/have", { account: { name: account.name, type: account.type, identities: idents }, ids: ids.slice(i, i + HAVE_CHUNK), kinds: Object.fromEntries(ids.slice(i, i + HAVE_CHUNK).map(x => [x, byId.get(x).folder_type])) });
    if (!r.profile) return { skipped: true, message: r.message };
    profile = r.profile; missing.push(...r.missing);
    if (!ids.length) break;
  }
  let batch = [], bytes = 0, sent = 0, failed = 0;
  const flush = async () => { if (!batch.length) return; const r = await api(base, token, "/api/ingest/push", { profile, messages: batch }); failed += r.failed || 0; sent += r.new || 0; batch = []; bytes = 0; progress(`${account.name}: ${sent} of ${missing.length} new`); };
  for (const id of missing) {
    const h = byId.get(id); if (!h) continue;
    try {
      const raw = await rawBytes(h.localId);
      batch.push({ id, raw: toBase64(raw), read: h.read, flagged: h.flagged, tags: h.tags, folder_type: h.folder_type, folder_path: h.folder_path });
      bytes += raw.length;
    } catch (e) { failed++; }
    if (bytes >= BATCH_BYTES || batch.length >= BATCH_COUNT) await flush();
  }
  await flush();
  if (!failed) for (const id of ids) seen.add(sk(id, byId.get(id).folder_type));
  if (seen.size > 20000) seen.clear();
  if (sinceMs && !sent) return { profile, checked: ids.length, new: 0, failed };
  const done = await api(base, token, "/api/ingest/done", { profile, quick: !!sinceMs });
  return { profile, checked: ids.length, new: sent, failed, sorted: done.sorted };
}

async function syncAll(reason, recent) {
  if (syncing) return { busy: true };
  syncing = true;
  const status = async (text, extra = {}) => { await store.set({ status: { text, at: new Date().toISOString(), ...extra } }); try { messenger.browserAction.setBadgeText({ text: extra.badge ?? "" }); } catch (e) {} };
  try {
    const { token } = await store.get("token");
    if (!token) { await status("Add the pairing code in the add-on options first.", { error: true }); return { error: "no token" }; }
    const base = await findApp();
    if (!base) { await status("Email Sorter is not running. It will sync when the app starts.", { error: true }); return { error: "app not running" }; }
    await api(base, token, "/api/ingest/ack", {});
    if (!recent) await status("Syncing…", { badge: "…" });
    const startedAt = Date.now();
    let recentSince = 0;
    if (recent) { const { lastOk } = await store.get("lastOk"); const { deepAt } = await store.get("deepAt"); const deep = !deepAt || startedAt - deepAt > 3600000;   // once an hour look 3 days back (mail with an old Date header), otherwise 2 hours
      recentSince = Math.max(0, (lastOk || startedAt - 7 * 86400000) - (deep ? 3 * 86400000 : 2 * 3600000)); if (deep) await store.set({ deepAt: startedAt }); if (!lastOk) recent = false; }
    let total = 0, failed = 0, skipped = 0;
    for (const account of await messenger.accounts.list(true)) {
      const r = await syncAccount(base, token, account, t => status("Syncing… " + t, { badge: "…" }), recent ? recentSince : 0);
      if (r.skipped) skipped++; else { total += r.new || 0; failed += r.failed || 0; }
    }
    lastAutoSync = Date.now(); diag.last_check = lastAutoSync; diag.checks++; if (total) diag.last_new = lastAutoSync;
    // Nothing failed: remember it. A full sync switches on the fast new-mail push; the schedule keeps running as a safety net.
    if (failed === 0) await store.set({ lastOk: startedAt, ...(recent ? {} : { fullSync: { at: startedAt } }) });
    else if (!recent) await store.set({ fullSync: null });
    if (recent && !total && !failed && (reason === "schedule" || reason === "signal")) { await status(`Checked ${new Date().toLocaleTimeString()}: nothing new.`, { total: 0 }); return { total, failed }; }
    const text = `Done (${reason}). ${total} new email(s)` + (failed ? `, ${failed} failed` : "") + (skipped ? `, ${skipped} account(s) skipped (no address)` : "") + ".";
    await status(text, { total });
    if (reason === "button") try { await messenger.notifications.create({ type: "basic", title: "Email Sorter", message: text, iconUrl: "icon.svg" }); } catch (e) {}
    return { total, failed };
  } catch (e) {
    await status("Sync failed: " + e.message, { error: true });
    return { error: e.message };
  } finally { syncing = false; }
}


// ---- New mail: Betterbird's own "mail received" event hands us the new messages. Once a full sync has finished 100%,
// only those messages are sent (no folder listing, no scheduled polling). Any trouble falls back to a full sync. ----
function queueNewMail(folder, list) {
  diag.events++; diag.last_event = Date.now();
  const arr = Array.isArray(list) ? list : (list && list.messages) || [];
  const type = (folder && folder.type || "").toLowerCase();
  if (!folder || SKIP_FOLDERS.has(type)) return;
  for (const m of arr) if (m && m.headerMessageId && !seen.has(sk(m.headerMessageId, type))) { const k = m.headerMessageId; if (!pendingNew.has(k) || type === "inbox") pendingNew.set(k, { m, folder }); }
  clearTimeout(newMailTimer);
  newMailTimer = setTimeout(pushNew, 1500);   // short wait so a burst of mail goes out as one batch
}

// Other signals Betterbird gives (the new-mail event alone drops messages, and by default hears only about Inbox folders):
// a folder's message count changed, mail was moved/copied (filters), or you sent a message. Each one asks for a quick, cheap check.
let kickTimer = null;
function kick(kind) {
  diag[kind]++; diag.last_signal = Date.now();
  clearTimeout(kickTimer); kickTimer = setTimeout(runKick, 2500);   // wait for a burst to finish
}
async function runKick() {
  if (syncing) { kickTimer = setTimeout(runKick, 3000); return; }
  if (!autoSyncOn) return;
  const { fullSync, token } = await store.get(["fullSync", "token"]);
  if (!fullSync || !token) return;   // not fully synced yet: the full sync will include it
  await syncAll("signal", true);
}

async function needFullSync(why) { lastAutoSync = 0; try { await store.set({ status: { text: "Will do a full sync: " + why, at: new Date().toISOString() } }); } catch (e) {} }

async function pushNew() {
  if (!pendingNew.size) return;
  if (syncing) { newMailTimer = setTimeout(pushNew, 3000); return; }   // a full sync is running; it will pick these up or we send them after
  const { fullSync, token } = await store.get(["fullSync", "token"]);
  if (!autoSyncOn) { pendingNew.clear(); return; }
  if (!fullSync || !token) { pendingNew.clear(); return; }   // not fully synced yet: the full sync will include this mail
  const items = [...pendingNew.values()]; pendingNew.clear();
  syncing = true;
  try {
    const base = appBase || await findApp();
    if (!base) { await needFullSync("the app was not running when mail arrived"); return; }
    const byAccount = new Map();
    for (const { m, folder } of items) {
      if (!byAccount.has(folder.accountId)) byAccount.set(folder.accountId, []);
      byAccount.get(folder.accountId).push({ m, folder });
    }
    let total = 0;
    for (const [accountId, list] of byAccount) {
      const account = await messenger.accounts.get(accountId);
      const idents = ((account && account.identities) || []).map(i => i.email).filter(Boolean);
      if (!account || !idents.length) continue;
      const accInfo = { name: account.name, type: account.type, identities: idents };
      const byId = new Map(list.map(({ m, folder }) => [m.headerMessageId, { m, folder }]));
      const r = await api(base, token, "/api/ingest/have", { account: accInfo, ids: [...byId.keys()], kinds: Object.fromEntries([...byId].map(([k, v]) => [k, (v.folder.type || "").toLowerCase()])) });
      if (!r.profile) continue;
      const batch = [];
      for (const id of r.missing) {
        const it = byId.get(id); if (!it) continue;
        const raw = await rawBytes(it.m.id);
        batch.push({ id, raw: toBase64(raw), read: it.m.read, flagged: it.m.flagged, tags: it.m.tags || [], folder_type: (it.folder.type || "").toLowerCase(), folder_path: it.folder.path || it.folder.name || "" });
      }
      for (const [id, v] of byId) seen.add(sk(id, (v.folder.type || "").toLowerCase()));
      if (batch.length) { const pr = await api(base, token, "/api/ingest/push", { profile: r.profile, messages: batch }); total += pr.new || 0; if (pr.failed) throw new Error(pr.failed + " message(s) failed"); }
      await api(base, token, "/api/ingest/done", { profile: r.profile, quick: true });
    }
    await store.set({ status: { text: `New mail: ${total} sent (${new Date().toLocaleTimeString()}).`, at: new Date().toISOString(), total } });
  } catch (e) {
    await needFullSync("a new message could not be sent (" + (e.message || e) + ")");
  } finally { syncing = false; if (pendingNew.size) newMailTimer = setTimeout(pushNew, 1500); }
}

// ---- New message, reply, reply all and forward asked for by the app. ----
// It opens Betterbird's own write window, dressed in the app's colours and put where the app is. You write and press Send there.
// This add-on cannot send mail: it does not have that permission.
const esc = t => String(t).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

async function findLocalMessage(headerId) {
  const want = String(headerId || "").replace(/^<|>$/g, "").trim();
  if (!want) return null;   // an empty id would match every message
  const page = await messenger.messages.query({ headerMessageId: want });
  // Only a message whose id is exactly the one asked for counts (an older Betterbird may ignore the search and list everything).
  const same = m => m && typeof m.headerMessageId === "string" && m.headerMessageId.replace(/^<|>$/g, "").trim().toLowerCase() === want.toLowerCase();
  const list = ((page && page.messages) || []).filter(same);
  return list.find(m => !(m.folder && /trash|junk|spam/i.test(m.folder.type || ""))) || list[0] || null;
}

async function identityFor(email) {
  const want = (email || "").toLowerCase(); if (!want) return null;
  for (const a of await messenger.accounts.list(false)) for (const i of a.identities || []) if ((i.email || "").toLowerCase() === want) return i.id;
  return null;
}
// The addresses Betterbird can send from, for the From list in the app.
let idCache = null, idAt = 0;
async function identities() {
  if (!idCache || Date.now() - idAt > 60000) {
    const out = [];
    for (const a of await messenger.accounts.list(false)) for (const i of a.identities || []) if (i.email) out.push({ email: i.email, name: i.name || a.name || "" });
    idCache = out; idAt = Date.now();
  }
  return idCache;
}

async function addText(tabId, text, richHtml) {
  const d = await messenger.compose.getComposeDetails(tabId);
  if (d.isPlainText) { await messenger.compose.setComposeDetails(tabId, { plainTextBody: text + "\n\n" + (d.plainTextBody || "") }); return; }
  // richHtml was cleaned by the app (bold, italic, underline, lists, quotes, links only); plain text is escaped here
  const html = richHtml ? richHtml + "<br>" : "<p>" + esc(text).replace(/\n/g, "<br>") + "</p>", b = d.body || "", m = /<body[^>]*>/i.exec(b);
  await messenger.compose.setComposeDetails(tabId, { body: m ? b.slice(0, m.index + m[0].length) + html + b.slice(m.index + m[0].length) : html + b });
}

async function progress(req, step) {
  try { const { token } = await store.get("token"); if (appBase && token) await api(appBase, token, "/api/ingest/progress", { id: req.id, step }); } catch (e) { /* only a timeline note */ }
}

// Attachments are fetched from the app one at a time (signed, like everything else) and added to the write window.
async function addFiles(tabId, req, notes) {
  let bad = 0;
  for (const f of req.files || []) {
    try {
      const { token } = await store.get("token");
      const r = await api(appBase, token, "/api/ingest/attachment", { id: req.id, n: f.n });
      if (!r.ok) throw new Error("the app no longer has it");
      const bin = atob(r.b64), bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      await messenger.compose.addAttachment(tabId, { file: new File([bytes], r.name, { type: r.type || "application/octet-stream" }), name: r.name });
    } catch (e) { bad++; notes.push(`could not attach ${f.name}`); }
  }
  return bad;
}

// ---- The look: only the window opened for the app is changed, never your other Betterbird windows. ----
const HEX = /^#[0-9a-f]{6}$/i;
function themeFor(look) {
  const c = look && look.colors; if (!c || Object.values(c).some(v => !HEX.test(v))) return null;
  const ink = c.ink, line = c.rule, soft = c["accent-soft"], scheme = look.dark ? "dark" : "light";
  return { colors: {
    frame: c.ground, frame_inactive: c.ground, tab_background_text: ink, tab_selected: c.panel, tab_text: ink, tab_line: c.accent, tab_background_separator: line,
    toolbar: c.panel, toolbar_text: ink, bookmark_text: ink, icons: ink, icons_attention: c.accent,
    toolbar_field: c.panel, toolbar_field_text: ink, toolbar_field_border: line, toolbar_field_focus: c.panel, toolbar_field_text_focus: ink, toolbar_field_border_focus: c.accent,
    toolbar_field_highlight: c.accent, toolbar_field_highlight_text: c["accent-ink"], toolbar_top_separator: line, toolbar_bottom_separator: line, toolbar_vertical_separator: line,
    button_background_hover: soft, button_background_active: soft,
    popup: c.panel, popup_text: ink, popup_border: line, popup_highlight: soft, popup_highlight_text: ink,
    sidebar: c.panel, sidebar_text: ink, sidebar_border: line, sidebar_highlight: soft, sidebar_highlight_text: ink,
  }, properties: { color_scheme: scheme, content_color_scheme: scheme } };
}
async function dress(windowId, look) {
  if (windowId == null || !look) return;
  const theme = themeFor(look), r = look.rect;
  if (theme && messenger.theme) try { await messenger.theme.update(windowId, theme); } catch (e) { /* only cosmetic */ }
  if (r && messenger.windows) try {
    await messenger.windows.update(windowId, { state: "normal" });   // a window that opens maximised cannot be placed
    await messenger.windows.update(windowId, { left: r.left, top: r.top, width: r.width, height: r.height });
  } catch (e) { /* only cosmetic */ }
}
// The text area. This styles what you see while writing; it is not part of the message.
async function dressText(tabId, look) {
  const c = look && look.colors; if (!themeFor(look) || !messenger.tabs || !messenger.tabs.insertCSS) return;
  const code = `html{background:${c.panel}!important}body{background:${c.panel}!important;color:${c.ink};margin:0!important;padding:14px 18px!important}a{color:${c.accent}}::selection{background:${c["accent-soft"]}}`;
  try { await messenger.tabs.insertCSS(tabId, { code }); } catch (e) { /* only cosmetic */ }
}
let nextLook = null;   // set while the app's window is being opened, so it is dressed as soon as it exists and not after a flash of Betterbird's own colours
function onWindowCreated(w) { if (nextLook && w && w.type === "messageCompose") { const look = nextLook; nextLook = null; dress(w.id, look); } }

const OPEN_WAIT = globalThis.__SORTER_TEST__ ? 150 : 30000;
async function openCompose(req) {
  if (!["new", "reply", "replyAll", "forward"].includes(req.kind)) throw new Error("Unknown request from the app.");
  let msg = null;
  if (req.kind !== "new") {
    msg = await findLocalMessage(req.msgid);
    if (!msg) throw new Error("Betterbird cannot find this message. Is the mailbox added to Betterbird?");
    const exp = String(req.expect_from || "").toLowerCase();
    if (exp && !String(msg.author || "").toLowerCase().includes(exp)) throw new Error("Betterbird found a different message than the one in the app, so nothing was opened.");
    await progress(req, "Found the message in Betterbird");
  }
  const details = {}, notes = [];
  if ((req.kind === "forward" || req.kind === "new") && Array.isArray(req.to) && req.to.length) details.to = req.to.slice(0, 20);
  if (Array.isArray(req.cc) && req.cc.length) details.cc = req.cc.slice(0, 20);
  if (Array.isArray(req.bcc) && req.bcc.length) details.bcc = req.bcc.slice(0, 20);
  if (req.subject && typeof req.subject === "string") details.subject = req.subject.slice(0, 200);
  if (req.from) { const idn = await identityFor(req.from); if (idn) details.identityId = idn; else notes.push(`Betterbird has no address ${req.from}, so check From`); }
  // Betterbird 153 opens nothing, and never answers, when it is asked to forward without being told the sender. So always name one:
  // the first address of the account the message is in, or else the first one there is.
  if (req.kind === "forward" && !details.identityId) {
    const accs = (await messenger.accounts.list(false)).filter(a => (a.identities || []).length), at = msg.folder && msg.folder.accountId;
    const acc = accs.find(a => a.id === at) || accs[0];
    if (acc) details.identityId = acc.identities[0].id;
  }
  let tab;
  nextLook = req.look || null;
  try {
    const opening = req.kind === "new" ? messenger.compose.beginNew(details)
      : req.kind === "forward" ? messenger.compose.beginForward(msg.id, "forwardInline", details)
      : messenger.compose.beginReply(msg.id, req.kind === "replyAll" ? "replyToAll" : "replyToSender", details);
    // never wait for ever: that would also hold up everything you ask for after this
    tab = await Promise.race([opening, new Promise((_, no) => setTimeout(() => no(new Error("Betterbird did not open the write window. Try again, or do it in Betterbird itself.")), OPEN_WAIT))]);
  } finally { nextLook = null; }
  await dress(tab.windowId, req.look);
  await dressText(tab.id, req.look);
  await progress(req, "Write window opened");
  if (req.body || req.html) { try { await addText(tab.id, req.body || "", req.html || ""); } catch (e) { notes.push("could not add your text, please paste it"); } }
  if ((req.files || []).length) await progress(req, (await addFiles(tab.id, req, notes)) ? "Some attachments could not be added" : "Attachments added");
  try { if (messenger.windows) await messenger.windows.update(tab.windowId, { focused: true }); } catch (e) { /* it is open, only not in front */ }
  return "Opened in Betterbird. Press Send there." + (notes.length ? " (" + notes.join("; ") + ")" : "");
}

// Each request is handled once, also across a restart of Betterbird (the ids are kept in the add-on's storage).
async function claimCompose(id) {
  const { doneCompose } = await store.get("doneCompose");
  const list = Array.isArray(doneCompose) ? doneCompose : [];
  if (list.includes(id)) return false;
  list.push(id);
  await store.set({ doneCompose: list.slice(-300) });
  return true;
}

async function processCompose(base, token, list) {
  for (const req of list || []) {
    if (!req || !req.id || !(await claimCompose(req.id))) continue;
    await progress(req, "Received by the add-on");
    let ok = true, message = "";
    try { message = await openCompose(req); } catch (e) { ok = false; message = e.message || String(e); }
    try { await api(base, token, "/api/ingest/composed", { id: req.id, ok, message }); } catch (e) { /* the app shows "not picked up" */ }
  }
}

// Long poll: the app holds this request until a reply is queued (or ~20 s pass), so New message and Reply are picked up at once.
// Older apps without the wait call are polled every 2 seconds instead (they do not hand this add-on anything to open: see CAPS).
let pollRunning = false, pollFails = 0, noWait = false;
const sleep = ms => new Promise(r => setTimeout(r, ms));
async function pollLoop() {
  if (pollRunning) return;
  pollRunning = true;
  try {
    while (true) {
      if (!appBase) { await sleep(2000); continue; }
      try {
        const { token } = await store.get("token"); if (!token) { await sleep(3000); continue; }
        const p = noWait ? await api(appBase, token, "/api/ingest/ping") : await api(appBase, token, "/api/ingest/wait", { seconds: 20, ver: messenger.runtime.getManifest().version, caps: CAPS, ids: await identities(), ev: diag });
        pollFails = 0;
        if (typeof p.auto_sync === "boolean") autoSyncOn = p.auto_sync;
        if (p.compose && p.compose.length) await processCompose(appBase, token, p.compose);
        if (p.want_sync && !syncing) syncAll("app asked");
        if (noWait) await sleep(2000);
      } catch (e) {
        if (!noWait && /App error 404/.test(e.message || "")) { noWait = true; continue; }
        if (++pollFails >= 3) { appBase = null; pollFails = 0; } /* the one-minute tick looks for the app again */
        await sleep(2000);
      }
    }
  } finally { pollRunning = false; }
}


// Count watcher: does not depend on Betterbird's events (which are unreliable). Every few seconds it reads each folder's message
// count (a tiny, local call) and starts a quick check as soon as one changes.
const counts = new Map(); let watchFolders = [], watchListAt = 0, watching = false;
async function watchTick() {
  if (watching || !autoSyncOn || !(messenger.folders && messenger.folders.getFolderInfo)) return;
  watching = true;
  try {
    if (Date.now() - watchListAt > 120000) {
      const list = [];
      for (const acc of await messenger.accounts.list()) for (const f of await foldersOf(acc)) if ((f.type || "").toLowerCase() === "inbox") list.push(f);
      watchFolders = list; watchListAt = Date.now();
    }
    let changed = false;
    for (const f of watchFolders) {
      let n; try { const i = await messenger.folders.getFolderInfo(f); n = i && i.totalMessageCount; } catch (e) { continue; }
      if (typeof n !== "number") continue;
      const key = f.accountId + "|" + (f.path || f.name);
      if (counts.has(key) && counts.get(key) !== n) changed = true;
      counts.set(key, n);
    }
    diag.watch_n = watchFolders.length;
    if (changed) { diag.watch_ev++; diag.last_signal = Date.now(); clearTimeout(kickTimer); kickTimer = setTimeout(runKick, 800); }
  } catch (e) { watchListAt = 0; } finally { watching = false; }
}

const FULL_EVERY = 6 * 3600000;
async function tick() {
  const { token } = await store.get("token"); if (!token) return;
  const base = await findApp(); if (!base) return;
  try {
    const p = await api(base, token, "/api/ingest/wait", { seconds: 0, ver: messenger.runtime.getManifest().version, caps: CAPS, ids: await identities(), ev: diag });
    if (typeof p.auto_sync === "boolean") autoSyncOn = p.auto_sync;
    if (p.compose && p.compose.length) await processCompose(base, token, p.compose);
    if (p.want_sync) { await syncAll("app asked"); return; }
    if (!p.auto_sync || syncing) return;
    const { fullSync } = await store.get("fullSync");
    const mins = p.sync_minutes === 0 ? 0 : (p.sync_minutes || 10);
    const fullAt = fullSync && fullSync.at;
    if (!startupChecked || !fullAt || Date.now() - fullAt > FULL_EVERY) {
      // First run, Betterbird just started (catch up on mail that came while it was closed), or the 6-hour full check.
      if (!startupChecked || Date.now() - lastAutoSync > Math.max(mins, 1) * 60000 - 10000) { startupChecked = true; await syncAll("full check"); }
    } else if (mins && Date.now() - lastAutoSync > mins * 60000 - 10000) {
      await syncAll("schedule", true);   // light check: only recent mail, on your set time
    }
  } catch (e) { /* app busy, locked or code wrong; shown in options */ }
}

if (typeof messenger !== "undefined" && !globalThis.__SORTER_TEST__) {
  messenger.browserAction.onClicked.addListener(() => syncAll("button"));
  messenger.alarms.create("tick", { periodInMinutes: 1, delayInMinutes: 0.1 });
  messenger.alarms.onAlarm.addListener(a => { if (a.name === "tick") tick(); });
  if (messenger.messages.onNewMailReceived) {
    // true = every folder (Thunderbird/Betterbird 121+). Without it only Inbox folders are watched, so mail that a filter moves to a subfolder is missed.
    try { messenger.messages.onNewMailReceived.addListener(queueNewMail, true); } catch (e) { messenger.messages.onNewMailReceived.addListener(queueNewMail); }
    try { if (messenger.folders && messenger.folders.onFolderInfoChanged) messenger.folders.onFolderInfoChanged.addListener((f, info) => { if (info && info.totalMessageCount !== undefined && !SKIP_FOLDERS.has(((f && f.type) || "").toLowerCase())) kick("folder_ev"); }); } catch (e) {}
    try { if (messenger.messages.onMoved) messenger.messages.onMoved.addListener(() => kick("moved_ev")); if (messenger.messages.onCopied) messenger.messages.onCopied.addListener(() => kick("moved_ev")); } catch (e) {}
    try { if (messenger.compose.onAfterSend) messenger.compose.onAfterSend.addListener(() => { setTimeout(() => kick("sent_ev"), 3000); }); } catch (e) {}   // the Sent copy is saved a moment later
  } else { /* very old Betterbird without the event: keep the scheduled full sync */ store.set({ fullSync: null }); }
  try { messenger.windows.onCreated.addListener(onWindowCreated); } catch (e) { /* the window is dressed a moment later instead */ }
  messenger.runtime.onMessage.addListener(msg => msg === "sync-now" ? syncAll("button") : msg === "find-app" ? findApp()
    : msg === "test" ? (async () => { try { const { token } = await store.get("token"); const base = await findApp(); if (!base) return { error: "Email Sorter is not running on this computer." };
        SIGN.forget(); await api(base, token, "/api/ingest/ping"); return { ok: true, base }; } catch (e) { return { error: e.message }; } })() : undefined);
  pollLoop();
  setTimeout(tick, 3000); // at startup
  setInterval(watchTick, 6000);
  setInterval(tick, 30000);   // the alarm is once a minute at best; this keeps a 1-minute schedule from drifting to 2
}
