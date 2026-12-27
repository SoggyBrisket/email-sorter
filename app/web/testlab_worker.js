/* Test lab: a pretend Betterbird. It gives the REAL add-on (betterbird_addon/sign.js, changes.js and background.js, unchanged) a fake `messenger`
   API backed by a made-up mailbox, so you can try syncing, new-mail pushes and replies without any real email.
   Nothing here talks to a mail server. "Sending" a reply only adds a message to the fake Sent folder. */
(() => {
"use strict";
// Wrapped so none of these names clash with the add-on's own top-level names (it is loaded into this same worker).
const LAB = { mail: [], accounts: [], folders: [], byId: new Map(), raws: new Map(), tabs: new Map(), nextTab: 1, log: [], sent: [], listeners: {}, store: {}, pages: new Map(), pageN: 1, badge: "" };
const post = m => self.postMessage(m);
const log = (text, level) => { const line = { at: Date.now(), text, level: level || "" }; LAB.log.push(line); if (LAB.log.length > 300) LAB.log.shift(); post({ type: "log", line }); };

/* ---- the add-on talks to the app with fetch: note each call so it shows in the log ---- */
const realFetch = self.fetch.bind(self);
// The add-on uses HTTPS. A page in a browser cannot accept the app's own certificate, so here (test edition only) its calls take this window's signed-in
// connection instead (server.py, _link_binding).
self.fetch = async (url, opt) => {
  const u = String(url).replace(/^https:\/\/127\.0\.0\.1(?=:)/, "http://127.0.0.1"), t0 = Date.now();
  const path = u.replace(location.origin, "");
  try {
    const r = await realFetch(u, opt);
    if (path.startsWith("/api/ingest/") && !/\/(hello|wait|ping)$/.test(path)) log(`add-on -> app ${path.replace("/api/ingest/", "")}  ${r.status}  ${Date.now() - t0} ms`, r.ok ? "" : "bad");
    return r;
  } catch (e) { if (!/hello/.test(path)) log(`add-on -> app ${path} failed: ${e.message}`, "bad"); throw e; }
};
self.window = self;   // some add-on code looks for window

/* ---- a tiny event emitter shaped like Betterbird's event objects ---- */
const ev = name => ({ addListener: f => { (LAB.listeners[name] = LAB.listeners[name] || []).push(f); }, removeListener: () => {} });
const fire = (name, ...args) => (LAB.listeners[name] || []).forEach(f => { try { f(...args); } catch (e) { log(`add-on listener ${name} threw: ${e.message}`, "bad"); } });

const headerOf = m => ({ id: m.id, headerMessageId: m.mid, read: !!m.read, flagged: false, tags: [], author: m.from, subject: m.subject, date: new Date(m.ts), folder: folderObj(m.a, m.f) });
const folderObj = (a, f) => LAB.accounts[a].folderObjs[f];
const inFolder = (folder) => LAB.mail.filter(m => LAB.accounts[m.a].id === folder.accountId && folderObj(m.a, m.f).path === folder.path);

function page(list) {   // Betterbird returns messages in pages of 100 with a continuation id
  const PAGE = 100, chunk = list.slice(0, PAGE).map(headerOf);
  let id; if (list.length > PAGE) { id = "p" + LAB.pageN++; LAB.pages.set(id, list.slice(PAGE)); }
  return { id, messages: chunk };
}

self.messenger = {
  storage: { local: {
    get: async keys => { if (typeof keys === "string") keys = [keys]; const o = {}; for (const k of (keys || Object.keys(LAB.store))) if (k in LAB.store) o[k] = LAB.store[k]; return o; },
    set: async obj => { Object.assign(LAB.store, JSON.parse(JSON.stringify(obj))); if (obj.status) post({ type: "state", state: snapshot() }); } } },
  runtime: { getManifest: () => ({ version: LAB.version || "test" }), onMessage: ev("runtime.onMessage"), sendMessage: async m => { for (const f of LAB.listeners["runtime.onMessage"] || []) { const r = f(m); if (r !== undefined) return r; } } },
  alarms: { create: (name, info) => { setInterval(() => fire("alarms.onAlarm", { name }), 60000); }, onAlarm: ev("alarms.onAlarm") },
  notifications: { create: async o => { log(`notification: ${o.message}`); } },
  browserAction: { setBadgeText: o => { LAB.badge = o.text || ""; }, onClicked: ev("browserAction.onClicked") },
  accounts: {
    list: async () => LAB.accounts, get: async id => LAB.accounts.find(a => a.id === id) || null },
  folders: {
    getSubFolders: async (acc) => (LAB.accounts.find(a => a.id === acc.id) || acc).folders || [],
    getFolderInfo: async folder => { const l = inFolder(folder); return { totalMessageCount: l.length, unreadMessageCount: l.filter(m => !m.read).length }; },
    onFolderInfoChanged: ev("folders.onFolderInfoChanged") },
  messages: {
    list: async folder => page(inFolder(folder).sort((a, b) => b.ts - a.ts)),
    continueList: async id => { const rest = LAB.pages.get(id) || []; LAB.pages.delete(id); return page(rest); },
    query: async q => {
      let list = LAB.mail;
      if (q.folder) list = inFolder(q.folder);
      if (q.fromDate) list = list.filter(m => m.ts >= q.fromDate.getTime());
      if (q.headerMessageId) list = list.filter(m => m.mid === q.headerMessageId);
      return page(list.slice().sort((a, b) => b.ts - a.ts));
    },
    getRaw: async id => {
      const m = LAB.byId.get(id); if (!m) throw new Error("no such message " + id);
      if (m.raw == null) {
        const r = await realFetch(`/api/testlab/raw?i=${m.i}`); if (!r.ok) throw new Error("the test lab could not make message " + m.i);
        m.raw = (await r.json()).raw;
      }
      return new Blob([new TextEncoder().encode(m.raw)], { type: "message/rfc822" });   // a File in the real thing
    },
    // Changes you made in the app. Only this made-up mailbox changes.
    update: async (id, p) => { const m = LAB.byId.get(id); if (!m) throw new Error("no such message"); if (typeof p.read === "boolean") m.read = p.read ? 1 : 0; log(`marked as ${m.read ? "read" : "unread"}: ${m.subject}`); post({ type: "state", state: snapshot() }); },
    move: async (ids, folder) => shift(ids, folder),
    archive: async ids => { for (const id of ids) { const m = LAB.byId.get(id); await shift([id], LAB.accounts[m.a].folderObjs.find(f => f.type === "archives")); } },
    onNewMailReceived: ev("messages.onNewMailReceived"), onMoved: ev("messages.onMoved"), onCopied: ev("messages.onCopied") },
  // the add-on's own part (send_api.js in the real thing): takes a finished email and "sends" it. Nothing leaves this computer.
  sorterLink: { look: async port => port === Number(location.port) ? { fp: "test-lab" } : null, accept: async () => true, forget: async () => {} },
  sorterSend: { sendFinished: async (mail, bytes) => {
    const raw = new TextDecoder("latin1").decode(bytes), top = raw.slice(0, raw.indexOf("\r\n\r\n")).replace(/\r\n /g, " ");
    const head = k => { const m = top.match(new RegExp("^" + k + ": (.*)$", "im")); return m ? m[1].replace(/=\?utf-8\?([bq])\?([^?]*)\?=\s?/gi, (x, k, v) => new TextDecoder().decode(Uint8Array.from(k.toLowerCase() === "b" ? atob(v) : v.replace(/_/g, " ").replace(/=([0-9A-F]{2})/g, (y, h) => String.fromCharCode(parseInt(h, 16))), c => c.charCodeAt(0)))) : ""; };
    const acc = LAB.accounts.find(a => a.identities.some(i => i.id === mail.identityId)); if (!acc) throw new Error("no such sender");
    if (!!head("Bcc") !== mail.bcc.length > 0) throw new Error("The message and its recipients do not match.");
    if (mail.to.concat(mail.cc, mail.bcc).some(a => /@refused\./.test(a))) throw new Error("Betterbird could not send it. No such mailbox (fake).");
    addMail({ i: 900000000 + LAB.mail.length, a: LAB.accounts.indexOf(acc), f: LAB.folders.findIndex(f => f.type === "sent"), ts: Date.now(), read: 1, from: mail.from, subject: head("Subject"), mid: mail.messageId.replace(/[<>]/g, ""), raw });
    LAB.sent.push({ at: Date.now(), from: mail.from, to: L(mail.to), cc: L(mail.cc), bcc: L(mail.bcc), subject: head("Subject"), raw: raw.slice(0, 60000) });
    log(`FAKE SEND: "${head("Subject")}" to ${L([...mail.to, ...mail.cc, ...mail.bcc])}. Nothing left this computer.`, "warn");
    post({ type: "state", state: snapshot() }); post({ type: "sent" });
    return { sent: true };
  } },
};

function shift(ids, folder) {
  for (const id of ids) {
    const m = LAB.byId.get(id), f = folder && LAB.accounts[m.a].folderObjs.findIndex(x => x.path === folder.path); if (!m || !(f >= 0)) throw new Error("no such message or folder");
    LAB.byId.delete(id); m.id = nextLocal++; m.f = f; LAB.byId.set(m.id, m);   // a moved message gets a new number, as in the real thing
    log(`moved to ${folder.name}: ${m.subject}`);
  }
  fire("messages.onMoved"); post({ type: "state", state: snapshot() });
}

function fakeOpenCompose(id, prefix, details) {
  const m = id == null ? null : LAB.byId.get(id); if (id != null && !m) throw new Error("no such message");
  const tab = LAB.nextTab++;
  LAB.tabs.set(tab, { id: tab, src: m, files: [], details: { subject: details.subject || (m ? prefix + m.subject : ""), to: details.to || (m ? [m.from] : []), cc: details.cc || [], bcc: details.bcc || [], identityId: details.identityId },
    body: m ? "<html><head></head><body><br><blockquote>quoted message</blockquote></body></html>" : "<html><head></head><body><br></body></html>" });
  log(m ? `fake Betterbird opened a compose window for: ${m.subject}` : "fake Betterbird opened a new, empty compose window");
  tabSync(LAB.tabs.get(tab), "open");
  return Promise.resolve({ id: tab, windowId: tab });
}

/* The page shows each compose tab as a "Write" window. It gets the tab's fields whenever the add-on changes them. */
const L = v => [].concat(v || []).join(", ");
function tabSync(t, op) {
  if (!t) return;
  post({ type: "compose", op, tab: { id: t.id, subject: t.details.subject || "", to: L(t.details.to), cc: L(t.details.cc), bcc: L(t.details.bcc), from: (LAB.accounts.find(a => a.identities.some(i => i.id === t.details.identityId)) || LAB.accounts[0] || { identities: [{ email: "" }] }).identities[0].email,
    body: t.body, files: t.files.slice(), replyTo: t.src ? t.src.subject : "" } });
}
const split = v => (Array.isArray(v) ? v : String(v || "").split(/[,;]/)).map(x => String(x).trim()).filter(Boolean);

async function fakeSend(tabId) {
  const t = LAB.tabs.get(tabId);
  const acc = LAB.accounts.find(a => a.identities.some(i => i.id === t.details.identityId)) || LAB.accounts[0];
  const sentIdx = LAB.folders.findIndex(f => f.type === "sent");
  const text = t.body.replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim();
  const mid = `<fake-sent-${Date.now()}@lab.example>`, i = 900000000 + LAB.mail.length;
  const raw = `From: ${acc.identities[0].email}\r\nTo: ${[].concat(t.details.to).join(", ")}\r\nSubject: ${t.details.subject}\r\nDate: ${new Date().toUTCString()}\r\nMessage-ID: ${mid}\r\nContent-Type: text/html; charset=utf-8\r\n\r\n${t.body}\r\n`;
  addMail({ i, a: LAB.accounts.indexOf(acc), f: sentIdx, ts: Date.now(), read: 1, from: acc.identities[0].email, subject: t.details.subject, mid, raw });
  LAB.sent.push({ at: Date.now(), from: acc.identities[0].email, to: L(t.details.to), cc: L(t.details.cc), bcc: L(t.details.bcc), subject: t.details.subject, text: text.slice(0, 300), files: t.files.slice() });
  log(`FAKE SEND: "${t.details.subject}" to ${L(t.details.to)}${t.files.length ? ` with ${t.files.length} attachment(s)` : ""}. Nothing left this computer.`, "warn");
  post({ type: "state", state: snapshot() });
  post({ type: "compose", op: "close", tab: { id: tabId }, sent: true });
  LAB.tabs.delete(tabId);
}

let nextLocal = 1;
function addMail(m) { m.id = nextLocal++; LAB.mail.push(m); LAB.byId.set(m.id, m); return m; }

function build(man) {
  LAB.mail = []; LAB.byId.clear(); nextLocal = 1;
  LAB.folders = man.folders.map(f => ({ ...f }));
  LAB.accounts = man.accounts.map((a, ai) => {
    const acc = { id: a.id, name: a.name, type: a.type, identities: [{ id: a.id + "-id", email: a.email, name: "Test User" }] };
    acc.folderObjs = man.folders.map(f => ({ accountId: a.id, name: f.name, path: "/" + f.name, type: f.type, subFolders: [] }));
    acc.folders = acc.folderObjs;
    return acc;
  });
  for (const x of man.messages) addMail({ i: x.i, a: x.a, f: x.f, ts: x.ts, read: x.read, from: x.from, subject: x.subject, mid: x.mid, raw: null });
}

function snapshot() {
  const counts = LAB.accounts.map(a => ({ id: a.id, name: a.name, email: a.identities[0].email, folders: a.folderObjs.map(f => { const l = inFolder(f); return { name: f.name, type: f.type, n: l.length, unread: l.filter(m => !m.read).length }; }) }));
  const d = typeof diag !== "undefined" ? diag : null;
  return { running: true, total: LAB.mail.length, counts, status: LAB.store.status || null, hasToken: !!LAB.store.token, fullSync: !!LAB.store.fullSync, badge: LAB.badge,
    diag: d, syncing: typeof syncing !== "undefined" ? syncing : null, sent: LAB.sent.slice(-20), version: LAB.version };
}

async function start(cfg) {
  const m = await (await realFetch(`/api/testlab/manifest?size=${cfg.size}${cfg.reset ? "&reset=1" : ""}`)).json();
  build(m);
  LAB.version = cfg.version || "test";
  LAB.store = { token: cfg.token, lastBase: `https://127.0.0.1:${location.port}` };
  log(`fake Betterbird started with ${LAB.mail.length} messages in ${LAB.accounts.length} accounts`);
  importScripts("/addon-files/sign.js", "/addon-files/changes.js", "/addon-files/background.js");   // the real add-on, exactly as shipped
  log("the real add-on is loaded and running");
  setInterval(() => post({ type: "state", state: snapshot() }), 1500);
  post({ type: "state", state: snapshot() });
}

function arrive(list) {
  const touched = new Set();
  for (const x of list) {
    const m = addMail({ i: x.i, a: x.a, f: x.f, ts: x.ts, read: 0, from: x.from, subject: x.subject, mid: x.mid, raw: x.raw });
    touched.add(m);
  }
  log(`${list.length} new message(s) arrived in the fake Inbox`);
  const byFolder = new Map();
  for (const m of touched) { const f = folderObj(m.a, m.f); if (!byFolder.has(f)) byFolder.set(f, []); byFolder.get(f).push(headerOf(m)); }
  for (const [folder, msgs] of byFolder) fire("messages.onNewMailReceived", folder, { messages: msgs });
  post({ type: "state", state: snapshot() });
}

self.onmessage = async e => {
  const c = e.data;
  try {
    if (c.cmd === "start") await start(c);
    else if (c.cmd === "arrive") arrive(c.messages);
    else if (c.cmd === "syncNow") { log("you pressed Sync now in the add-on"); const r = await messenger.runtime.sendMessage("sync-now"); log("sync finished: " + JSON.stringify(r)); }
    else if (c.cmd === "test") { const r = await messenger.runtime.sendMessage("test"); log(r && r.ok ? `pairing works (${r.base})` : "pairing failed: " + (r && r.error), r && r.ok ? "" : "bad"); }
    else if (c.cmd === "dump") post({ type: "log-all", lines: LAB.log });
    else if (c.cmd === "list") {   // the message list of one folder, newest first (the page shows the first part)
      const f = LAB.accounts[c.a] && LAB.accounts[c.a].folderObjs[c.f];
      const rows = f ? inFolder(f).sort((x, y) => y.ts - x.ts).slice(0, c.limit || 400).map(m => ({ id: m.id, i: m.i, from: m.from, subject: m.subject, ts: m.ts, read: !!m.read })) : [];
      post({ type: "rpc", id: c.rid, result: rows });
    }
    else if (c.cmd === "write") {   // you pressed Write / Reply / Forward in the fake program
      const src = c.id != null ? LAB.byId.get(c.id) : null, acc = LAB.accounts[src ? src.a : (c.acct || 0)] || LAB.accounts[0], det = { identityId: acc.identities[0].id };
      if (c.kind === "reply") await fakeOpenCompose(c.id, "Re: ", det);
      else if (c.kind === "forward") await fakeOpenCompose(c.id, "Fwd: ", det);
      else await fakeOpenCompose(null, "", det);
    }
    else if (c.cmd === "markRead") { const m = LAB.byId.get(c.id); if (m) m.read = 1; }
    else if (c.cmd === "composeSend") {   // you pressed Send in the fake Write window
      const t = LAB.tabs.get(c.tab); if (!t) throw new Error("that compose window is gone");
      t.details.to = split(c.to); t.details.cc = split(c.cc); t.details.bcc = split(c.bcc); t.details.subject = c.subject != null ? c.subject : t.details.subject;
      if (c.body != null) t.body = c.body;
      await fakeSend(c.tab);
    }
    else if (c.cmd === "composeDiscard") { LAB.tabs.delete(c.tab); log("you closed a Write window without sending"); post({ type: "compose", op: "close", tab: { id: c.tab } }); }
    post({ type: "state", state: snapshot() });
  } catch (err) { log("test lab error: " + (err && err.message || err), "bad"); }
};
})();
