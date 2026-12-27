/* Checks how the add-on changes the mailbox (changes.js), with a pretend Betterbird and a pretend app:
     node scripts/test_changes.js
   What must hold: only what the app said go to is changed, only the email that is meant, nothing is ever deleted, undo puts it back, and after an interruption it only looks. */
"use strict";
const fs = require("fs"), path = require("path"), vm = require("vm");
const ADDON = path.join(__dirname, "..", "app", "betterbird_addon");
let fails = 0;
const check = (cond, msg) => { console.log((cond ? "ok    " : "FAIL  ") + msg); if (!cond) fails++; };

function world(mail, order, opts = {}) {
  const F = (a, p, type) => ({ accountId: a, path: p, name: p.split("/").pop(), type });
  const accounts = [
    { id: "a1", identities: [{ email: "me@example.com" }], folders: [F("a1", "/INBOX", "inbox"), F("a1", "/Trash", "trash"), F("a1", "/Archives", "archives"), F("a1", "/Work", ""), F("a1", "/Work/Old", ""), F("a1", "/[Gmail]/All Mail", "")] },
    { id: "a2", identities: [{ email: "other@example.com" }], folders: [F("a2", "/INBOX", "inbox"), F("a2", "/Trash", "trash")] }];
  if (opts.noTrash) accounts[0].folders = accounts[0].folders.filter(f => f.type !== "trash");
  let next = 1; const box = mail.map(([mid, a, p, read]) => ({ id: next++, headerMessageId: mid, a, p, read: !!read })), did = [], posts = [];
  const move = (ids, a, p) => { for (const id of ids) { const m = box.find(x => x.id === id); m.id = next++; m.a = a; m.p = p; } };
  const messenger = {
    storage: { local: { get: async () => ({}), set: async () => {} } }, accounts: { list: async () => accounts },
    messages: {
      query: async q => ({ id: null, messages: box.filter(m => m.a === q.folder.accountId && m.p === q.folder.path && m.headerMessageId === q.headerMessageId).map(m => ({ ...m })) }),
      update: async (id, p) => { did.push("update"); box.find(x => x.id === id).read = p.read; },
      move: async (ids, f) => { did.push("move"); if (opts.refuse) throw new Error("server says no"); move(ids, f.accountId, f.path); },
      archive: async ids => { did.push("archive"); if (!opts.archiveOff) move(ids, "a1", "/Archives"); },
      delete: async () => { did.push("DELETE"); } } };
  const ctx = vm.createContext({ messenger, __SORTER_TEST__: true, console, setTimeout: (f, ms) => setTimeout(f, Math.min(ms, 5)), clearTimeout, URL, AbortController });
  vm.runInContext(fs.readFileSync(path.join(ADDON, "changes.js"), "utf8") + fs.readFileSync(path.join(ADDON, "background.js"), "utf8") + "\n;globalThis.C = CHANGES;", ctx);
  const items = order.items.map((x, i) => ({ i, path: "/INBOX", inbox: true, ...x }));
  const call = async (p, b) => {
    p = p.split("/").pop(); posts.push([p, b]);
    if (p === "mailbox-claim") return opts.noClaim ? { ok: false } : { ok: true, addresses: ["me@example.com"], target: null, ...order, items };
    if (p === "mailbox-plan") { if (opts.noGo) return { ok: false }; return { ok: true, go: b.items.filter(x => !x.err && !x.same && !(opts.hold || []).includes(x.i)).map(x => x.i) }; }
    return { ok: true };
  };
  const go = async look => { await ctx.C.process(call, { changes: [{ id: "c1", look: !!look }] }); };
  return { go, did, posts, call, C: ctx.C, where: mid => box.filter(m => m.headerMessageId === mid).map(m => m.a + m.p + (m.read ? "" : "*")).join(), last: p => (posts.filter(x => x[0] === p).pop() || [0, { items: [{}] }])[1].items };
}

(async () => {
  const T = { a: "a1", p: "/Trash", t: "trash" }, I = { a: "a1", p: "/INBOX", t: "inbox" };
  let w = world([["m1", "a1", "/INBOX"], ["m1", "a2", "/INBOX"], ["m2", "a1", "/INBOX"]], { do: "trash", items: [{ mid: "m1" }] }); await w.go();
  check(w.where("m1") === "a1/Trash*,a2/INBOX*" && w.where("m2") === "a1/INBOX*", "delete moves that one email of that one account to Trash");
  check(w.posts.map(x => x[0]).join() === "mailbox-claim,mailbox-plan,mailbox-result", "the app learns where the email is before anything is changed");
  check(w.last("mailbox-result")[0].here === false && w.last("mailbox-result")[0].there.p === "/Trash", "and where it is afterwards");
  w = world([["m1", "a1", "/Trash"]], { do: "back", items: [{ mid: "m1", path: "/Trash", at: T, home: I }] }); await w.go();
  check(w.where("m1") === "a1/INBOX*", "undo puts it back");
  w = world([["m1", "a1", "/Work"]], { do: "back", items: [{ mid: "m1", path: "/Trash", at: T, home: I }] }); await w.go();
  check(w.where("m1") === "a1/Work*" && !w.did.length && /no longer where it was put/.test(w.last("mailbox-plan")[0].err), "an email that was moved again since is left where it is");
  w = world([["m1", "a1", "/INBOX"]], { do: "archive", items: [{ mid: "m1" }] }); await w.go();
  check(w.where("m1") === "a1/Archives*" && w.last("mailbox-result")[0].there.p === "/Archives", "archive uses Betterbird's own archive, and the app learns where that is");
  w = world([["m1", "a1", "/INBOX"], ["m1", "a1", "/[Gmail]/All Mail"]], { do: "archive", items: [{ mid: "m1" }] }, { archiveOff: true }); await w.go();
  check(w.last("mailbox-result")[0].here === true && w.last("mailbox-result")[0].there === null, "archiving that did nothing is noticed (Betterbird reports no error), also with Gmail's All Mail");
  w = world([["m1", "a1", "/INBOX"]], { do: "read", items: [{ mid: "m1" }] }); await w.go();
  check(w.where("m1") === "a1/INBOX" && w.did.join() === "update" && w.last("mailbox-plan")[0].read === false, "mark as read, with how it was before");
  w = world([["m1", "a1", "/INBOX", true]], { do: "read", items: [{ mid: "m1" }] }); await w.go();
  check(!w.did.length && w.last("mailbox-plan")[0].same === true, "already read: nothing is changed");
  w = world([["m1", "a1", "/INBOX"]], { do: "move", target: { a: "a1", p: "/Work/Old" }, items: [{ mid: "m1" }] }); await w.go();
  check(w.where("m1") === "a1/Work/Old*", "move to the folder you picked");
  w = world([["m1", "a1", "/INBOX"]], { do: "move", target: { a: "a1", p: "/Gone" }, items: [{ mid: "m1" }] }); await w.go();
  check(!w.did.length && /no longer exists/.test(w.last("mailbox-plan")[0].err), "a folder that is gone: nothing is changed");
  w = world([["m1", "a1", "/INBOX"]], { do: "trash", items: [{ mid: "m1" }] }, { noTrash: true }); await w.go();
  check(!w.did.length && /no Trash folder/.test(w.last("mailbox-plan")[0].err), "an account without Trash: nothing is changed, and nothing is deleted instead");
  w = world([["m1", "a1", "/Work"], ["m1", "a1", "/Work/Old"]], { do: "trash", items: [{ mid: "m1", inbox: false }] }); await w.go();
  check(!w.did.length && /several folders/.test(w.last("mailbox-plan")[0].err), "when it is not clear which copy is meant, it is left alone");
  w = world([["m1", "a1", "/Work"], ["m1", "a1", "/[Gmail]/All Mail"]], { do: "trash", items: [{ mid: "m1" }] }); await w.go();
  check(w.where("m1") === "a1/Trash*,a1/[Gmail]/All Mail*", "an email you moved in Betterbird meanwhile is found (Gmail's All Mail is not another copy)");
  w = world([["m1", "a2", "/INBOX"]], { do: "trash", items: [{ mid: "m1" }] }); await w.go();
  check(!w.did.length && /no longer in Betterbird/.test(w.last("mailbox-plan")[0].err), "another account's email is never touched");
  w = world([["m1", "a1", "/INBOX"]], { do: "trash", items: [{ mid: "m1" }] }, { noClaim: true }); await w.go();
  check(!w.did.length && w.posts.length === 1, "without the app's yes nothing happens");
  w = world([["m1", "a1", "/INBOX"]], { do: "trash", items: [{ mid: "m1" }] }, { noGo: true }); await w.go();
  check(!w.did.length, "also when the app takes it back at the last moment");
  w = world([["m1", "a1", "/INBOX"], ["m2", "a1", "/INBOX"]], { do: "trash", items: [{ mid: "m1" }, { mid: "m2" }] }, { hold: [1] }); await w.go();
  check(w.where("m1") === "a1/Trash*" && w.where("m2") === "a1/INBOX*", "only the emails the app said go to");
  w = world([["m1", "a1", "/INBOX"]], { do: "trash", items: [{ mid: "m1" }] }, { refuse: true }); await w.go();
  check(/server says no/.test(w.last("mailbox-result")[0].err) && w.last("mailbox-result")[0].here === true, "a refusal comes back with its reason");
  const many = Array.from({ length: 45 }, (_, n) => "x" + n);
  w = world(many.map(m => [m, "a1", "/INBOX"]), { do: "trash", items: many.map(mid => ({ mid })) }); await w.go();
  check(many.every(m => w.where(m) === "a1/Trash*") && w.posts.filter(x => x[0] === "mailbox-result").length === 3, "many emails go in small groups, each reported");
  w = world([["m1", "a1", "/INBOX"], ["m2", "a1", "/Trash"]], { do: "trash", items: [{ mid: "m1", from: I, to: T }, { mid: "m2", from: I, to: T }] }); await w.go(true);
  const r = w.last("mailbox-result");
  check(!w.did.length && r[0].here && !r[0].there && !r[1].here && r[1].there.p === "/Trash" && !r[0].acted, "after an interruption it only looks where the emails are");
  await w.C.process(w.call, { folders: true }); await new Promise(res => setTimeout(res, 20));
  const f = w.posts.filter(x => x[0] === "mailbox-folders")[0][1].accounts;
  check(f.length === 2 && f[0].folders.some(x => x.p === "/Work/Old") && !f[0].folders.some(x => /All Mail/.test(x.p)), "the app can ask for the folders");
  await w.C.process(w.call, undefined); await w.C.process(w.call, { changes: [null, {}] });

  const man = JSON.parse(fs.readFileSync(path.join(ADDON, "manifest.json"), "utf8")), src = ["changes.js", "background.js"].map(x => fs.readFileSync(path.join(ADDON, x), "utf8")).join("");
  check(!man.permissions.includes("messagesDelete") && !/messages\.delete|deletePermanently|folders\.(delete|create|rename)/.test(src), "the add-on has no permission to delete, and no code for it");
  console.log(fails ? `\n${fails} check(s) FAILED` : "\nmailbox change checks: all good");
  process.exit(fails ? 1 : 0);
})();
