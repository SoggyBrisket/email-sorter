/* Checks how the Betterbird add-on sends, with a pretend Betterbird and a pretend app (no mail leaves this script):
     node scripts/test_addon.js
   What must hold: a message is sent once or not at all, whole, from the address you chose, to exactly the people it says, and only after the app said yes.
   (Add-on 1.9 once turned a new message into a reply to some other email. Since 1.15 the app builds the message itself, so there is nothing left to mix up.) */
"use strict";
const fs = require("fs"), path = require("path"), vm = require("vm"), crypto = require("crypto");
const ADDON = path.join(__dirname, "..", "app", "betterbird_addon");
let fails = 0;
const check = (cond, msg) => { console.log((cond ? "ok    " : "FAIL  ") + msg); if (!cond) fails++; };
const RAW = Buffer.from("Message-ID: <i1@x>\r\nTo: bob@example.org\r\nBcc: secret@example.org\r\n\r\n" + "x".repeat(5000));

function world(opts = {}) {
  const store = opts.store || {}, sent = [], calls = [], results = [];
  const messenger = {
    storage: { local: { get: async k => Object.fromEntries([].concat(k).filter(x => x in store).map(x => [x, store[x]])), set: async o => { Object.assign(store, JSON.parse(JSON.stringify(o))); } } },
    runtime: { getManifest: () => ({ version: "test" }) }, browserAction: { setBadgeText() {} },
    accounts: { list: async () => [{ id: "a1", name: "A", identities: [{ id: "i1", email: "me@example.com", name: "Me" }, { id: "i2", email: "second@example.com" }] }] },
    sorterSend: opts.noApi ? undefined : { sendFinished: async (mail, bytes) => { calls.push("send"); if (opts.refuse) throw new Error("Betterbird could not send it. No such mailbox."); sent.push({ ...mail, raw: Buffer.from(bytes) }); return { sent: true }; } },
  };
  const ctx = vm.createContext({ messenger, __SORTER_TEST__: true, console, setTimeout: (f, ms) => setTimeout(f, Math.min(ms, 5)), clearTimeout, TextEncoder, crypto: globalThis.crypto, fetch: async () => { throw new Error("no app"); }, atob, btoa, URL, AbortController });
  vm.runInContext(fs.readFileSync(path.join(ADDON, "sign.js"), "utf8"), ctx);
  vm.runInContext(fs.readFileSync(path.join(ADDON, "changes.js"), "utf8") + fs.readFileSync(path.join(ADDON, "background.js"), "utf8") + "\n;globalThis.T = { processSend, identities };", ctx);
  let lost = opts.loseResults || 0;
  vm.runInContext("SIGN", ctx).call = async (base, code, p, body) => {      // the app
    calls.push(p.split("/").pop());
    if (p.endsWith("send-part")) { const b = opts.changed ? Buffer.from(RAW).fill(65, 90, 91) : RAW; return opts.takenBack ? { ok: false } : { ok: true, b64: b.subarray(body.n * 3000, (body.n + 1) * 3000).toString("base64") }; }
    if (p.endsWith("send-claim")) return { ok: !opts.noClaim };
    if (p.endsWith("send-result")) { if (lost-- > 0) throw new Error("busy"); results.push(body); return { ok: true }; }
    return { ok: true };
  };
  return { T: ctx.T, sent, calls, results, store, go: async (...l) => { await ctx.T.processSend("http://127.0.0.1:1", "code", l); } };
}
const req = o => ({ id: "r1", from: "second@example.com", to: ["bob@example.org"], cc: [], bcc: ["secret@example.org"], dsn: false, msgid: "<i1@x>", size: RAW.length, parts: 2, sha256: crypto.createHash("sha256").update(RAW).digest("hex"), ...o });

(async () => {
  let w = world(); await w.go(req());
  check(w.sent.length === 1 && w.sent[0].raw.equals(RAW) && w.results[0].ok === true, "a message is sent, byte for byte as the app made it");
  check(w.sent[0].identityId === "i2" && w.sent[0].to.join() === "bob@example.org" && w.sent[0].bcc.join() === "secret@example.org", "from the address you chose, to the people it says");
  check(w.calls.join() === "send-part,send-part,send-claim,send,send-result", "it asks the app for permission right before it sends");
  await w.go(req()); check(w.sent.length === 1, "the same message a second time is ignored");
  const again = world({ store: w.store }); await again.go(req()); check(again.sent.length === 0, "also after Betterbird was restarted");
  w = world({ noClaim: true }); await w.go(req()); check(w.sent.length === 0 && w.results[0].ok === false, "without the app's yes nothing is sent");
  w = world({ changed: true }); await w.go(req()); check(w.sent.length === 0 && !w.calls.includes("send-claim") && /whole/.test(w.results[0].message), "a message that was changed on the way is not sent");
  w = world({ takenBack: true }); await w.go(req()); check(w.sent.length === 0 && w.results[0].ok === false, "a message the app took back is not sent");
  w = world(); await w.go(req({ size: 100 })); check(w.sent.length === 0, "a message that is longer than announced is not sent");
  w = world(); await w.go(req({ from: "other@example.com" })); check(w.sent.length === 0 && /no sender address/.test(w.results[0].message), "an address Betterbird does not have is refused, not swapped for another");
  w = world(); await w.go(req({ from: "" })); check(w.sent.length === 0, "no address at all is refused");
  w = world({ refuse: true }); await w.go(req()); check(w.results[0].ok === false && /No such mailbox/.test(w.results[0].message), "if the mail server refuses, the app gets the reason");
  w = world({ noApi: true }); await w.go(req()); check(/Restart Betterbird/.test(w.results[0].message), "if the sending part is not loaded yet, it says to restart Betterbird");
  w = world({ loseResults: 2 }); await w.go(req()); check(w.sent.length === 1 && w.results.length === 1, "the answer is repeated until the app has it; the message is not");
  w = world(); await w.go(req(), req({ id: "r2" }), null, {}); check(w.sent.length === 2, "two messages go one after the other; rubbish is skipped");
  check(JSON.stringify(await w.T.identities()) === '[{"email":"me@example.com","name":"Me"},{"email":"second@example.com","name":"A"}]', "the app is told which addresses Betterbird can send from");

  // ----- the part inside Betterbird (send_api.js), with pretend Betterbird services -----
  const inside = (opts = {}) => {
    const log = {};
    class ExtensionError extends Error {}
    const sender = { sendReport: { errMessage: "No such mailbox." }, sendMessageFile: (id, acc, fields, file, del, dig, mode, rep, listener) => { log.fields = fields; log.id = id.key; log.acc = acc; log.del = del; setTimeout(() => listener.onStopSending("x", opts.status || 0), 1); } };
    const box = vm.createContext({ setTimeout, Uint8Array, String, Promise, ExtensionCommon: { ExtensionAPI: class {} }, ExtensionUtils: { ExtensionError }, Services: { io: { offline: !!opts.offline }, dirsvc: { get: () => ({ path: "/tmp/x", append() {}, createUnique() {} }) } },
      IOUtils: { write: async (p, d) => { log.data = d; } }, Components: { isSuccessCode: s => s === 0 }, Ci: { nsIFile: {}, nsIMsgCompFields: {}, nsIMsgSend: { nsMsgDeliverNow: 0 } }, Cc: new Proxy({}, { get: (_, k) => ({ createInstance: () => (String(k).includes("compfields") || String(k).includes("composefields") ? {} : sender) }) }),
      ChromeUtils: { generateQI: () => 0, importESModule: p => (p.includes("Timer") ? { setTimeout } : { MailServices: { accounts: { allIdentities: [{ key: "i1", email: "Me@example.com" }], accounts: [{ key: "account1", identities: [{ key: "i1" }] }] } } }) } });
    vm.runInContext(fs.readFileSync(path.join(ADDON, "send_api.js"), "utf8"), box);
    const api = vm.runInContext("new sorterSend()", box).getAPI().sorterSend;
    return { log, run: (m, raw = RAW) => api.sendFinished({ identityId: "i1", from: "me@example.com", to: ["bob@example.org"], cc: [], bcc: ["secret@example.org"], messageId: "<i1@x>", dsn: true, ...m }, new Uint8Array(raw).buffer).then(() => "sent", e => e.message) };
  };
  let x = inside();
  check(await x.run() === "sent" && Buffer.from(x.log.data).equals(RAW) && x.log.fields.to === "bob@example.org" && x.log.fields.bcc === "secret@example.org" && x.log.fields.messageId === "<i1@x>" && x.log.id === "i1" && x.log.del === true, "inside Betterbird: the finished message and its recipients go to Betterbird's own sender");
  check(/do not match/.test(await inside().run({ bcc: [] })), "inside Betterbird: a Bcc line without Bcc recipients is refused (it would be visible to the others)");
  check(/do not match/.test(await inside().run({}, Buffer.from(RAW.toString().replace("Bcc: secret@example.org\r\n", "")))), "inside Betterbird: Bcc recipients without a Bcc line are refused");
  check(/do not match/.test(await inside().run({}, Buffer.from(RAW.toString().replace("Bcc:", "BCC:")))), "inside Betterbird: a Bcc line Betterbird would not take out is refused");
  check(/not the one/.test(await inside().run({ messageId: "<other@x>" })), "inside Betterbird: another message than the announced one is refused");
  check(/no sender/.test(await inside().run({ from: "second@example.com" })) && /no sender/.test(await inside().run({ identityId: "i9" })), "inside Betterbird: the sender has to be one of its own");
  check(/plain address/.test(await inside().run({ to: ["a@x.org, thief@evil.example"] })) && /plain address/.test(await inside().run({ to: [], bcc: [] })), "inside Betterbird: one recipient is one address");
  check(/offline/.test(await inside({ offline: true }).run()), "inside Betterbird: offline mode is said");
  check(/No such mailbox/.test(await inside({ status: 5 }).run()), "inside Betterbird: a refused message gives the reason");

  const man = JSON.parse(fs.readFileSync(path.join(ADDON, "manifest.json"), "utf8")), src = fs.readFileSync(path.join(ADDON, "background.js"), "utf8");
  check(!man.permissions.some(p => /compose|theme|tabs/.test(p)) && !/beginNew|beginReply|beginForward/.test(src), "the add-on opens no write window in Betterbird");
  console.log(fails ? `\n${fails} add-on check(s) FAILED` : "\nadd-on checks: all good");
  process.exit(fails ? 1 : 0);
})();
