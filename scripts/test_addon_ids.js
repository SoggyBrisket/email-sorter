/* Checks which emails the Betterbird add-on tells the app about, with a pretend Betterbird and a pretend app:
     node scripts/test_addon_ids.js
   What must hold: different emails with one Message-ID are each named, copies of one email are named once, and an older app gets what it always got. */
"use strict";
const fs = require("fs"), path = require("path"), vm = require("vm");
const ADDON = process.argv[2] || path.join(__dirname, "..", "app", "betterbird_addon");
let fails = 0;
const check = (cond, msg) => { console.log((cond ? "ok    " : "FAIL  ") + msg); if (!cond) fails++; };

// folders: { inbox: [message, ...], ... }. A message is { h: Message-ID, s: subject, n: size }
function world(folders, opts = {}) {
  const have = [], pushed = [], store = { token: "t", fullSync: { at: Date.now() }, lastOk: Date.now() }; let nr = 0;
  const all = Object.entries(folders).map(([type, l]) => ({ folder: { type, path: "/" + type, accountId: "a" }, list: [] }));
  const add = (type, m) => { const f = all.find(x => x.folder.type === type), x = { id: ++nr, headerMessageId: m.h, author: "Ann <ann@example.com>", date: new Date(m.d || 1.8e12), subject: m.s || "Hi", size: m.n || 100, read: true, flagged: false, tags: [] }; f.list.push(x); return { m: x, folder: f.folder }; };
  for (const [type, l] of Object.entries(folders)) l.forEach(m => add(type, m));
  const account = { id: "a", name: "A", type: "imap", identities: [{ email: "me@example.net" }], folders: all.map(f => f.folder) };
  const page = f => ({ messages: all.find(x => x.folder === f).list.slice() });
  const messenger = {
    storage: { local: { get: async k => Object.fromEntries([].concat(k).filter(x => x in store).map(x => [x, store[x]])), set: async o => { Object.assign(store, o); } } },
    runtime: { getManifest: () => ({ version: "test" }) }, browserAction: { setBadgeText() {} }, accounts: { list: async () => [account], get: async () => account },
    messages: { list: async f => page(f), query: async q => page(q.folder), getRaw: async id => "raw " + id },
  };
  const ctx = vm.createContext({ messenger, __SORTER_TEST__: true, console, setTimeout: (f, ms) => setTimeout(f, Math.min(ms, 5)), clearTimeout, TextEncoder, crypto: globalThis.crypto, atob, btoa, URL, AbortController });
  vm.runInContext(fs.readFileSync(path.join(ADDON, "sign.js"), "utf8"), ctx);
  vm.runInContext(fs.readFileSync(path.join(ADDON, "changes.js"), "utf8") + fs.readFileSync(path.join(ADDON, "background.js"), "utf8") + "\n;appBase = 'x'; findApp = async () => 'x'; globalThis.T = { syncAll, queueNewMail };", ctx);
  vm.runInContext("SIGN", ctx).call = async (base, code, p, b) => {      // the app
    if (p.endsWith("have")) { have.push(b); return { profile: "p", ...(opts.oldApp || !b.prints ? { missing: b.ids.filter(i => !(opts.known || []).includes(i)) } : { missing_at: b.ids.map((_, n) => n) }) }; }
    if (p.endsWith("push")) { pushed.push(...b.messages); return { new: b.messages.length, failed: 0 }; }
    return { ok: true, sorted: true };
  };
  const wait = () => new Promise(r => setTimeout(r, 60));
  return { have, pushed, add, full: () => ctx.T.syncAll("button"), quick: () => ctx.T.syncAll("signal", true), arrive: async (...l) => { for (const x of l) ctx.T.queueNewMail(x.folder, { messages: [x.m] }); await wait(); } };
}
const kinds = l => l.map(m => m.folder_type).join(), raws = l => l.map(m => Buffer.from(m.raw, "base64").toString()).join();

(async () => {
  let w = world({ archives: [{ h: "1" }], inbox: [{ h: "1" }, { h: "2" }], sent: [{ h: "2", n: 90 }] });
  await w.full();
  check(w.have[0].ids.join() === "1,2" && kinds(w.pushed) === "inbox,inbox", "copies in several folders are one email, and the Inbox copy stands for them");
  check((w.have[0].prints || []).length === 2 && w.have[0].prints.every(p => p.from === "Ann <ann@example.com>" && p.date === 1.8e9 && p.subject === "Hi" && p.size === 100 && !p.several && !p.copy), "each id comes with sender, date, subject and size");
  check(w.have[0].prints && w.pushed.every((m, i) => JSON.stringify(m.print) === JSON.stringify((w.have[0].prints || [0, 0])[i])), "and the message itself with the same");

  w = world({ inbox: [{ h: "1" }], junk: [{ h: "1", s: "Other" }], archives: [{ h: "1", n: 120 }] });
  await w.full();
  check(w.have[0].ids.join() === "1,1,1" && kinds(w.pushed) === "inbox,junk,archives" && w.have[0].prints.every(p => p.several), "messages with one id that look different are each named, the Inbox first");

  w = world({ inbox: [{ h: "1" }, { h: "1" }], archives: [{ h: "1" }, { h: "1" }] });
  await w.full();
  check(raws(w.pushed) === "raw 1,raw 2" && w.have[0].prints.map(p => p.copy).join() === "1/2,2/2", "two that look the same in one folder are both named");
  w = world({ drafts: [{ h: "1" }, { h: "1", n: 7 }], sent: [{ h: "1", n: 9 }, { h: "1", n: 9 }] });
  await w.full();
  check(kinds(w.pushed) === "sent", "drafts and sent mail are named once");

  w = world({ inbox: [{ h: "1" }] });
  await w.full(); await w.quick();
  check(w.have.length === 1, "a quick check with nothing new does not bother the app");
  w.add("inbox", { h: "1", s: "Other" }); await w.quick();
  check(w.have.length === 2 && raws(w.pushed.slice(1)).includes("raw 2"), "a different email with a known id is found by the quick check");
  await w.arrive(w.add("inbox", { h: "1" }));
  check(raws(w.pushed).endsWith("raw 3") && w.have[w.have.length - 1].fresh === true, "one that looks the same is named when it arrives, as a new one");
  const n = w.have.length; await w.quick(); const m = w.have.length; await w.quick();
  check(m <= n + 1 && w.have.length === m, "after that the quick check is quiet again");
  const x = w.add("inbox", { h: "5" }), y = w.add("inbox", { h: "6" });
  await w.arrive(x, x, y);
  check(raws(w.pushed).endsWith("raw 4,raw 5"), "a message announced twice is sent once");

  w = world({ inbox: [{ h: "1" }, { h: "2" }, { h: "1", s: "Other" }], sent: [{ h: "3" }] }, { oldApp: true, known: ["2"] });
  await w.full();
  check(w.have[0].kinds["1"] === "inbox" && w.have[0].kinds["3"] === "sent" && raws(w.pushed) === "raw 1,raw 4", "an older app still gets one message for each id it does not have");
  console.log(fails ? `\n${fails} check(s) FAILED` : "\nadd-on ids: all good");
  process.exit(fails ? 1 : 0);
})();
