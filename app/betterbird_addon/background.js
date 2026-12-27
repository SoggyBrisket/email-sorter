/* Email Sorter sync: sends mail from Betterbird/Thunderbird to the Email Sorter app on this computer.
   It only talks to 127.0.0.1, over HTTPS. Flow per account: hello -> have (which ids are new) -> push (raw mail) -> done. */
const PORTS = Array.from({ length: 40 }, (_, i) => 8765 + i);
const SKIP_FOLDERS = new Set(["templates", "outbox"]);
const PRIORITY = { inbox: 0, sent: 1, drafts: 2, junk: 3, trash: 4 };
const BATCH_BYTES = 3_000_000, BATCH_COUNT = 25, HAVE_CHUNK = 1500;
let syncing = false, lastAutoSync = 0, newMailTimer = null, appBase = null, autoSyncOn = true, startupChecked = false;
const sk = (id, type) => id + (type === "inbox" ? "|i" : "|o");   // an inbox copy and a sent copy of one message (mail to yourself) are different
const seen = new Set(), diag = { events: 0, last_event: 0, last_check: 0, last_new: 0, checks: 0, folder_ev: 0, moved_ev: 0, sent_ev: 0, watch_ev: 0, watch_n: 0, last_signal: 0 };   // seen: mail already sent this session, so a quick check can skip the app when nothing is new
const pendingNew = new Map();   // Betterbird's own number for the message -> {m, folder}: mail Betterbird just told us about
const CAPS = ["send-v1", CHANGES.CAP];   // tells the app what this add-on can do: send a finished message, and make changes you asked for (changes.js)

const store = {
  get: async keys => messenger.storage.local.get(keys),
  set: async obj => messenger.storage.local.set(obj),
};

// Every call is signed (see sign.js); the pairing code stays in this add-on and is never sent.
async function api(base, code, path, body) {
  try { const r = await SIGN.call(base, code, path, body); linkIs(""); return r; }
  catch (e) {
    if (!/^App error/.test(e.message) && !(e instanceof TypeError && LINK.needsYou)) linkIs(e instanceof TypeError ? NOT_RUNNING : e.stranger ? WRONG_CODE : e.message, !!e.stranger);
    if (e.stranger) { appBase = null; await messenger.sorterLink.forget(portOf(base)).catch(() => {}); }   // not our app: Betterbird stops accepting its certificate
    throw e;
  }
}

// ---- Finding the app and its certificate. The app makes a new certificate at every start; link_api.js tells Betterbird to accept that one.
// "Trust the app's certificate without asking" (options, on by default). Off: the options page opens and asks, once per certificate.
const portOf = base => Number(base.split(":").pop());
const NOT_RUNNING = "Email Sorter is not running. It will sync when the app starts.";
const ASKING = "Email Sorter has a new certificate and waits for your yes: see the add-on options.";
const NO_CODE = "This add-on is not linked with Email Sorter yet, so nothing syncs.";
let noApp = NOT_RUNNING;   // why findApp found nothing, in words

// How the link stands, for the options page and the toolbar button. why "" = linked.
const LINK = { why: "Looking for Email Sorter…", needsYou: false, at: 0 };
function linkIs(why, needsYou = false) {
  Object.assign(LINK, { why, needsYou, at: Date.now() });
  try {
    messenger.browserAction.setTitle({ title: why ? "Email Sorter: not linked. " + why : "Email Sorter: linked. Press to sync now." });
    if (needsYou) messenger.browserAction.setBadgeText({ text: "!" });
    else if (LINK.badge) messenger.browserAction.setBadgeText({ text: "" });
  } catch (e) {}
  LINK.badge = needsYou;
}

// The page with the link status and the Link button opens by itself once when there is no code: after a first install, or when the add-on was removed and installed again.
async function notLinked() {
  linkIs(NO_CODE, true);
  const { askedToLink } = await store.get("askedToLink");
  if (askedToLink) return;
  await store.set({ askedToLink: true });
  try { await messenger.runtime.openOptionsPage(); } catch (e) {}
}

// "Link with Email Sorter" on that page (sign.js, addonask.py). One at a time; the page asks for `linking` until it ends.
let linking = null;
async function startLink() {
  if (linking && linking.digits && !linking.end) return linking;
  const mine = linking = { digits: "", end: "", ok: false };
  try {
    const base = await findApp(false, true);
    if (!base) throw new Error(noApp);
    const q = await SIGN.link(base);
    mine.digits = q.digits; mine.cancel = q.cancel;
    (async () => {
      for (const until = Date.now() + 118000; Date.now() < until && !mine.end; await sleep(1000)) {
        const r = await q.done();
        if (r.state === "wait") continue;
        if (r.state !== "yes") throw new Error(r.state === "no" ? "You said no in Email Sorter, so nothing was linked." : "The request ended. Press Link again.");
        await store.set({ token: r.code });
        await api(base, r.code, "/api/ingest/ping");
        mine.ok = true; mine.end = "Linked."; appBase = base;
        tick();
        return;
      }
      if (!mine.end) { q.cancel().catch(() => {}); throw new Error("Nobody answered in Email Sorter. Press Link again."); }
    })().catch(e => { if (!mine.end) mine.end = e instanceof TypeError ? "Lost contact with Email Sorter. Press Link again." : e.message; });
  } catch (e) { mine.end = e.message; }
  return mine;
}
const linkState = () => ({ why: LINK.why, needsYou: LINK.needsYou, linking: linking && { digits: linking.digits, end: linking.end, ok: linking.ok } });

async function mayAccept(port, fp) {
  const { trustCert, certOk, certAsk } = await store.get(["trustCert", "certOk", "certAsk"]);
  if (trustCert !== false || certOk === fp) return true;
  if (!certAsk || certAsk.fp !== fp) {
    await store.set({ certAsk: { port, fp }, status: { text: ASKING, at: new Date().toISOString(), error: true } });
    try { await messenger.runtime.openOptionsPage(); } catch (e) {}
  }
  return false;
}

async function trustChanged(trustCert) {
  await store.set({ trustCert, certOk: null, certAsk: null });
  if (!trustCert && appBase) { await messenger.sorterLink.forget(portOf(appBase)); SIGN.forget(); appBase = null; }   // from now on it needs your yes
  await findApp();
}

async function connect(port, found, anyCode) {
  if (!found || !found.fp) return null;
  if (!(await mayAccept(port, found.fp))) { noApp = ASKING; return null; }
  if (!(await messenger.sorterLink.accept(port, found.fp))) return null;
  const base = `https://127.0.0.1:${port}`, ctl = new AbortController(), t = setTimeout(() => ctl.abort(), 3000);
  try {
    const j = await (await fetch(base + "/api/ingest/hello", { signal: ctl.signal })).json();
    if (j.app !== "email-sorter") return null;
  } catch (e) { return null; } finally { clearTimeout(t); }
  SIGN.use(base, found.fp);
  // Two copies of the app can run. The one that does not know the code is not ours, so the search goes on.
  const { token } = await store.get("token");
  if (token && !anyCode && !SIGN.paired(base, token)) {
    try { await SIGN.pair(base, token); }
    catch (e) { if (e.stranger) { noApp = WRONG_CODE; await messenger.sorterLink.forget(port).catch(() => {}); return null; } }   // anything else (locked, busy) is said by the next call
  }
  await store.set({ lastBase: base }); appBase = base;
  return base;
}

// quick: only the port where the app was last. Otherwise all ports it can have. anyCode: also an app that does not know our code (to link with it).
const WRONG_CODE = "The Email Sorter app that is running does not know your pairing code, so nothing was sent to it. Link again.";
async function findApp(quick, anyCode) {
  const base = await lookForApp(quick, anyCode);
  if (!base && !quick) linkIs(noApp, noApp !== NOT_RUNNING);
  return base;
}
async function lookForApp(quick, anyCode) {
  if (!messenger.sorterLink) { noApp = "The add-on was updated. Restart Betterbird to finish that."; return null; }
  const look = port => messenger.sorterLink.look(port).catch(() => null);
  noApp = NOT_RUNNING;
  const { lastBase } = await store.get("lastBase"), last = /^https?:\/\/127\.0\.0\.1:\d{4,5}$/.test(lastBase || "") ? portOf(lastBase) : 0;
  const base = last ? await connect(last, await look(last), anyCode) : null;
  if (base || quick) return base;
  const ports = PORTS.filter(p => p !== last), found = await Promise.all(ports.map(look));
  for (let i = 0; i < ports.length; i++) { const b = await connect(ports[i], found[i], anyCode); if (b) return b; }
  if (noApp === NOT_RUNNING && (found.some(x => x && x.old) || ((last && await look(last)) || {}).old))
    noApp = "This Email Sorter app is too old: it cannot use HTTPS, so nothing is sent to it. Update the app (Settings > Update).";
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

// ---- One entry per email. The sender chooses the Message-ID, so different emails can carry the same one: what else the list shows of a
// message (sender, date, subject, size) goes along as its print, and the app asks for a message whose print it does not know.
const OWN = new Set(["sent", "drafts"]);   // only you put mail there, so another copy there is never a stranger's email
function entryOf(m, folder) {
  const date = m.date ? Math.floor(new Date(m.date).getTime() / 1000) : null, cut = s => String(s || "").slice(0, 1000);
  const print = { from: cut(m.author), date: Number.isFinite(date) ? date : null, subject: cut(m.subject), size: typeof m.size === "number" ? m.size : null };
  const type = (folder.type || "").toLowerCase();
  return { id: m.headerMessageId, localId: m.id, prio: PRIORITY[type] ?? 5, look: JSON.stringify(Object.values(print)), print, read: m.read, flagged: m.flagged, tags: m.tags || [], folder_type: type, folder_path: folder.path || folder.name || "" };
}

// list: every copy of one Message-ID. Copies that look the same are one email, and the one in the most important folder stands for them.
// But when one folder holds several that look the same, each of them is named ("1/2", "2/2"): the app then compares the messages themselves.
function distinct(list) {
  if (list.length === 1) return list;
  const sorted = list.slice().sort((a, b) => a.prio - b.prio), groups = new Map();
  for (const e of sorted) { const k = e.folder_path + "\n" + e.look; if (!groups.has(k)) groups.set(k, []); groups.get(k).push(e); }
  const out = [], have = new Set();
  for (const g of groups.values()) {
    if (out.length && OWN.has(g[0].folder_type)) continue;
    const n = OWN.has(g[0].folder_type) ? 1 : g.length, k = n + "\n" + g[0].look;
    if (have.has(k) || (n === 1 && out.some(e => e.look === g[0].look))) continue;
    have.add(k);
    if (n === 1) out.push(g[0]); else g.forEach((e, i) => out.push({ ...e, copy: `${i + 1}/${n}` }));
  }
  return out.length > 1 ? out.map(e => ({ ...e, several: true })) : out;
}
const wire = e => ({ kind: e.folder_type, ...e.print, ...(e.copy ? { copy: e.copy } : {}), ...(e.several ? { several: true } : {}) });
const seenKey = e => sk(e.id, e.folder_type) + "|" + e.look + "|" + (e.copy || "");
const markSeen = list => { for (const e of list) { seen.add(seenKey(e)); seen.add("#" + e.localId); } };

async function collect(account, open) {
  const found = new Map();
  for (const folder of await foldersOf(account)) {
    if (SKIP_FOLDERS.has((folder.type || "").toLowerCase())) continue;
    let page = await open(folder);
    while (true) {
      for (const m of page.messages) {
        const id = m.headerMessageId; if (!id) continue;
        if (found.has(id)) found.get(id).push(entryOf(m, folder)); else found.set(id, [entryOf(m, folder)]);
      }
      if (!page.id) break;
      page = await messenger.messages.continueList(page.id);
      if (!page.messages.length && !page.id) break;
    }
  }
  return [...found.values()].flatMap(distinct);
}
const listHeaders = account => collect(account, folder => messenger.messages.list(folder));
// Cheap listing for the scheduled check: only mail dated after `sinceMs` in each folder (no walk through the whole mailbox).
const listRecent = (account, sinceMs) => collect(account, folder => messenger.messages.query({ folder, fromDate: new Date(sinceMs) }));

// Which of these the app wants. An app from before prints answers with ids; it gets the first message of each.
async function askApp(base, token, account, list, fresh) {
  const ids = list.map(e => e.id), kinds = {};
  for (const e of list) if (!(e.id in kinds)) kinds[e.id] = e.folder_type;
  const r = await api(base, token, "/api/ingest/have", { account, ids, kinds, prints: list.map(wire), ...(fresh ? { fresh: true } : {}) });
  if (!r.profile) return { message: r.message };
  const want = r.missing_at ? r.missing_at.map(n => list[n]).filter(Boolean) : [...new Set(r.missing)].map(id => list.find(e => e.id === id)).filter(Boolean);
  return { profile: r.profile, want };
}
const parcel = (e, raw) => ({ id: e.id, raw: toBase64(raw), read: e.read, flagged: e.flagged, tags: e.tags, folder_type: e.folder_type, folder_path: e.folder_path, print: wire(e) });

async function syncAccount(base, token, account, progress, sinceMs) {
  const idents = (account.identities || []).map(i => i.email).filter(Boolean);
  if (!idents.length) return { skipped: true };
  let headers;
  if (sinceMs) { try { headers = await listRecent(account, sinceMs); } catch (e) { headers = await listHeaders(account); } }
  else headers = await listHeaders(account);
  if (sinceMs) headers = headers.filter(h => !seen.has(seenKey(h)));   // quick check: only what we have not already dealt with
  let profile = null; const missing = [];
  if (sinceMs && !headers.length) return { checked: 0, new: 0, failed: 0 };   // nothing new: no call to the app at all
  for (let i = 0; i < headers.length || i === 0; i += HAVE_CHUNK) {
    const r = await askApp(base, token, { name: account.name, type: account.type, identities: idents }, headers.slice(i, i + HAVE_CHUNK));
    if (!r.profile) return { skipped: true, message: r.message };
    profile = r.profile; missing.push(...r.want);
  }
  let batch = [], bytes = 0, sent = 0, failed = 0;
  const flush = async () => { if (!batch.length) return; const r = await api(base, token, "/api/ingest/push", { profile, messages: batch }); failed += r.failed || 0; sent += r.new || 0; batch = []; bytes = 0; progress(`${account.name}: ${sent} of ${missing.length} new`); };
  for (const h of missing) {
    try {
      const raw = await rawBytes(h.localId);
      batch.push(parcel(h, raw));
      bytes += raw.length;
    } catch (e) { failed++; }
    if (bytes >= BATCH_BYTES || batch.length >= BATCH_COUNT) await flush();
  }
  await flush();
  if (!failed) markSeen(headers);
  if (seen.size > 20000) seen.clear();
  if (sinceMs && !sent) return { profile, checked: headers.length, new: 0, failed };
  const done = await api(base, token, "/api/ingest/done", { profile, quick: !!sinceMs });
  return { profile, checked: headers.length, new: sent, failed, sorted: done.sorted };
}

async function syncAll(reason, recent) {
  if (syncing) return { busy: true };
  syncing = true;
  const status = async (text, extra = {}) => { await store.set({ status: { text, at: new Date().toISOString(), ...extra } }); try { messenger.browserAction.setBadgeText({ text: extra.badge ?? "" }); } catch (e) {} };
  try {
    const { token } = await store.get("token");
    if (!token) { await status(NO_CODE, { error: true }); return { error: NO_CODE }; }
    const base = await findApp();
    if (!base) { await status(noApp, { error: true }); return { error: noApp }; }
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
  for (const m of arr) if (m && m.headerMessageId && !seen.has("#" + m.id)) pendingNew.set(m.id, { m, folder });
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
      const byId = new Map();
      for (const { m, folder } of list) byId.set(m.headerMessageId, [...(byId.get(m.headerMessageId) || []), entryOf(m, folder)]);
      const entries = [...byId.values()].flatMap(distinct);
      const r = await askApp(base, token, accInfo, entries, true);   // true: just arrived, so a known id is looked at again
      if (!r.profile) continue;
      const batch = [];
      for (const e of r.want) batch.push(parcel(e, await rawBytes(e.localId)));
      markSeen(entries);
      if (batch.length) { const pr = await api(base, token, "/api/ingest/push", { profile: r.profile, messages: batch }); total += pr.new || 0; if (pr.failed) throw new Error(pr.failed + " message(s) failed"); }
      await api(base, token, "/api/ingest/done", { profile: r.profile, quick: true });
    }
    await store.set({ status: { text: `New mail: ${total} sent (${new Date().toLocaleTimeString()}).`, at: new Date().toISOString(), total } });
  } catch (e) {
    await needFullSync("a new message could not be sent (" + (e.message || e) + ")");
  } finally { syncing = false; if (pendingNew.size) newMailTimer = setTimeout(pushNew, 1500); }
}

// ---- Sending. The app hands over one finished email after you pressed Send there and confirmed it. ----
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

async function identityFor(email) {
  const want = String(email || "").toLowerCase();
  for (const a of await messenger.accounts.list(false)) for (const i of a.identities || []) if (want && (i.email || "").toLowerCase() === want) return i.id;
  return null;
}

// Each message is taken on once, also across a restart of Betterbird (the ids are kept in the add-on's storage).
async function takeOnce(id) {
  const { sentIds } = await store.get("sentIds"), list = Array.isArray(sentIds) ? sentIds : [];
  if (list.includes(id)) return false;
  list.push(id);
  await store.set({ sentIds: list.slice(-300) });
  return true;
}

async function sendOne(base, token, req) {
  if (!messenger.sorterSend) throw new Error("The add-on was updated. Restart Betterbird, then send again.");
  const id = await identityFor(req.from);
  if (!id) throw new Error(`Betterbird has no sender address ${req.from}, so nothing was sent.`);
  const bytes = new Uint8Array(req.size); let at = 0;
  for (let n = 0; n < req.parts; n++) {
    const r = await api(base, token, "/api/ingest/send-part", { id: req.id, n });
    if (!r.ok) throw new Error("The app took the message back, so nothing was sent.");
    const bin = atob(r.b64); if (at + bin.length > bytes.length) throw new Error("The message did not arrive whole, so nothing was sent.");
    for (let i = 0; i < bin.length; i++) bytes[at++] = bin.charCodeAt(i);
  }
  const sum = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)), b => b.toString(16).padStart(2, "0")).join("");
  if (at !== req.size || sum !== req.sha256) throw new Error("The message did not arrive whole, so nothing was sent.");
  // The last question to the app. It says yes once, and only shortly after your click: nothing old is ever sent by surprise.
  if (!(await api(base, token, "/api/ingest/send-claim", { id: req.id })).ok) throw new Error("It took too long, so nothing was sent.");
  await messenger.sorterSend.sendFinished({ identityId: id, from: req.from, to: req.to, cc: req.cc, bcc: req.bcc, messageId: req.msgid, dsn: !!req.dsn }, bytes.buffer);
}

let sending = Promise.resolve();   // one after the other, without holding up the connection to the app (a server can be slow, or ask for a password)
function processSend(base, token, list) {
  for (const req of list || []) sending = sending.then(async () => {
    if (!req || !req.id || !(await takeOnce(req.id))) return;
    let ok = true, message = "Sent.";
    try { await sendOne(base, token, req); } catch (e) { ok = false; message = e.message || String(e); }
    for (let i = 0; i < 5; i++) {   // the answer matters: without it the app can only say "look in Sent"
      try { await api(appBase || base, token, "/api/ingest/send-result", { id: req.id, ok, message }); break; } catch (e) { await sleep(1500); }
    }
    if (ok) kick("sent_ev");
  }).catch(() => {});
  return sending;
}

// Changes in the mailbox (changes.js). The app sends none unless you switched that on there.
const processChanges = (base, token, m) => CHANGES.process((path, body) => api(appBase || base, token, path, body), m);

// Long poll: the app holds this request until a message is queued (or ~20 s pass), so an email you send is picked up at once.
// Older apps without the wait call are polled every 2 seconds instead (they do not hand this add-on anything to send: see CAPS).
let pollRunning = false, pollFails = 0, noWait = false, lostAt = 0;
const RETRY_FOR = 120000;
const sleep = ms => new Promise(r => setTimeout(r, ms));
async function pollLoop() {
  if (pollRunning) return;
  pollRunning = true;
  try {
    while (true) {
      if (!appBase) {   // the app closed or restarts (an update): for two minutes look often, so it is back within seconds. After that tick() looks
        await sleep(2000);
        if (!appBase && Date.now() - lostAt < RETRY_FOR) await findApp(++pollFails % 4 !== 0);
        continue;
      }
      lostAt = Date.now();
      try {
        const { token } = await store.get("token"); if (!token) { await sleep(3000); continue; }
        const p = noWait ? await api(appBase, token, "/api/ingest/ping") : await api(appBase, token, "/api/ingest/wait", { seconds: 20, ver: messenger.runtime.getManifest().version, caps: CAPS, ids: await identities(), ev: diag });
        pollFails = 0;
        if (typeof p.auto_sync === "boolean") autoSyncOn = p.auto_sync;
        processSend(appBase, token, p.send); processChanges(appBase, token, p.mailbox);
        if (p.want_sync && !syncing) syncAll("app asked");
        if (noWait) await sleep(2000);
      } catch (e) {
        if (!noWait && /App error 404/.test(e.message || "")) { noWait = true; continue; }
        // The app was restarted, or closed: its certificate is another one now. Look at the same port at once; the one-minute tick looks everywhere.
        if (e instanceof TypeError && appBase) { appBase = await findApp(true); if (appBase) { pollFails = 0; continue; } await sleep(2000); continue; }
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
  const { token } = await store.get("token");
  if (!token) { if (!(linking && linking.digits && !linking.end)) { await lookForApp(false, true); await notLinked(); } return; }   // the look tells the app that an add-on is here
  const base = await findApp(); if (!base) return;
  try {
    const p = await api(base, token, "/api/ingest/wait", { seconds: 0, ver: messenger.runtime.getManifest().version, caps: CAPS, ids: await identities(), ev: diag });
    if (typeof p.auto_sync === "boolean") autoSyncOn = p.auto_sync;
    processSend(base, token, p.send); processChanges(base, token, p.mailbox);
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
  messenger.browserAction.onClicked.addListener(async () => {   // it always shows something: a sync, or the page that says why there is none
    const r = await syncAll("button");
    if (r && r.error) { if (LINK.why === "") linkIs(r.error); try { await messenger.runtime.openOptionsPage(); } catch (e) {} }
  });
  messenger.alarms.create("tick", { periodInMinutes: 1, delayInMinutes: 0.1 });
  messenger.alarms.onAlarm.addListener(a => { if (a.name === "tick") tick(); });
  if (messenger.messages.onNewMailReceived) {
    // true = every folder (Thunderbird/Betterbird 121+). Without it only Inbox folders are watched, so mail that a filter moves to a subfolder is missed.
    try { messenger.messages.onNewMailReceived.addListener(queueNewMail, true); } catch (e) { messenger.messages.onNewMailReceived.addListener(queueNewMail); }
    try { if (messenger.folders && messenger.folders.onFolderInfoChanged) messenger.folders.onFolderInfoChanged.addListener((f, info) => { if (info && info.totalMessageCount !== undefined && !SKIP_FOLDERS.has(((f && f.type) || "").toLowerCase())) kick("folder_ev"); }); } catch (e) {}
    try { if (messenger.messages.onMoved) messenger.messages.onMoved.addListener(() => kick("moved_ev")); if (messenger.messages.onCopied) messenger.messages.onCopied.addListener(() => kick("moved_ev")); } catch (e) {}
  } else { /* very old Betterbird without the event: keep the scheduled full sync */ store.set({ fullSync: null }); }
  messenger.runtime.onMessage.addListener(msg => msg === "sync-now" ? syncAll("button") : msg === "find-app" ? findApp()
    : msg === "link" ? startLink().then(linkState) : msg === "link-state" ? Promise.resolve(linkState())
    : msg === "link-stop" ? (async () => { if (linking && !linking.end) { linking.end = "Stopped."; if (linking.cancel) await linking.cancel().catch(() => {}); } return linkState(); })()
    : msg && typeof msg.trust === "boolean" ? trustChanged(msg.trust)
    : msg && msg.cert ? (async () => { const { certAsk } = await store.get("certAsk"); if (!certAsk || certAsk.fp !== msg.cert) return { error: "The app has another certificate by now. Press Test connection." };
        await store.set({ certOk: msg.cert, certAsk: null }); tick(); return { ok: true }; })()
    : msg === "test" ? (async () => { try { const { token } = await store.get("token"); const base = await findApp(); if (!base) return { error: noApp };
        SIGN.forget(); await api(base, token, "/api/ingest/ping"); return { ok: true, base }; } catch (e) { return { error: e.message }; } })() : undefined);
  pollLoop();
  setTimeout(tick, 3000); // at startup
  setInterval(watchTick, 6000);
  setInterval(tick, 30000);   // the alarm is once a minute at best; this keeps a 1-minute schedule from drifting to 2
}
