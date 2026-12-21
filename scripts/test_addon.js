/* Checks the Betterbird add-on's sending safety with a pretend Betterbird (no app, no mail):
     node scripts/test_addon.js
   The first case is the real failure seen with add-on 1.9: a new message was treated as a reply to "the message with no id",
   Betterbird's search ignored the empty id and listed every message, and the reply went to the first one (a shop's newsletter). */
"use strict";
const fs = require("fs"), path = require("path"), vm = require("vm");
const ADDON = path.join(__dirname, "..", "app", "betterbird_addon");
let fails = 0;
const check = (cond, msg) => { console.log((cond ? "ok    " : "FAIL  ") + msg); if (!cond) fails++; };

function makeBetterbird(opts = {}) {
  const store = { allowSend: true, ...(opts.store || {}) };
  const mail = opts.mail || [
    { id: 1, headerMessageId: "promo-1@dominos.example", author: "Domino's <offers@dominos.example>", folder: { type: "inbox" } },
    { id: 2, headerMessageId: "hello-2@friend.example", author: "Friend <friend@friend.example>", folder: { type: "inbox" } },
  ];
  const tabs = new Map(); let next = 1; const sent = [];
  const open = (src, det) => {
    const id = next++;
    if (opts.onOpen) opts.onOpen(id);
    // like Betterbird: a reply is addressed to the sender of the message being answered
    const to = opts.forceTo || det.to || (src ? [src.author] : []);
    tabs.set(id, { to: [].concat(to), cc: det.cc || [], bcc: det.bcc || [], body: "<html><body></body></html>" });
    return { id, windowId: id };
  };
  const messenger = {
    storage: { local: { get: async k => { const o = {}; for (const x of [].concat(k)) if (x in store) o[x] = store[x]; return o; }, set: async o => { Object.assign(store, JSON.parse(JSON.stringify(o))); } } },
    runtime: { getManifest: () => ({ version: "test" }) },
    accounts: { list: async () => [{ id: "a1", identities: [{ id: "i1", email: "me@example.com" }] }] },
    messages: {
      // opts.ignoreFilter = an older Betterbird that ignores the search and lists everything
      query: async q => ({ messages: opts.ignoreFilter || !q.headerMessageId ? mail.slice() : mail.filter(m => m.headerMessageId === q.headerMessageId) }),
    },
    compose: {
      beginNew: async det => open(null, det || {}),
      beginReply: async (id, how, det) => open(mail.find(m => m.id === id), det || {}),
      beginForward: async (id, how, det) => open(null, det || {}),
      getComposeDetails: async id => ({ ...tabs.get(id), isPlainText: false }),
      setComposeDetails: async (id, d) => Object.assign(tabs.get(id), d),
      getComposeState: opts.neverReady ? async () => ({ canSendNow: false }) : async () => ({ canSendNow: true }),
      sendMessage: async id => { sent.push(tabs.get(id)); },
      addAttachment: async () => ({}),
      listAttachments: async () => [],
    },
    windows: { update: async () => ({}) },
    tabs: { remove: async id => { if (!tabs.delete(id)) throw new Error("gone"); } },
  };
  const ctx = vm.createContext({ messenger, __SORTER_TEST__: true, console, setTimeout, clearTimeout, TextEncoder, crypto: globalThis.crypto, fetch: async () => { throw new Error("no app in this test"); }, atob, btoa, URL, AbortController, File: globalThis.File || class {} });
  vm.runInContext(fs.readFileSync(path.join(ADDON, "sign.js"), "utf8"), ctx);
  vm.runInContext(fs.readFileSync(path.join(ADDON, "background.js"), "utf8") + "\n;globalThis.T = { openCompose, claimCompose, recipientsOf, findLocalMessage, decide };", ctx);
  return { T: ctx.T, sent, store, tabs };
}

const req = o => ({ id: "r" + Math.random(), body: "test", html: "", subject: "test", from: "", cc: [], bcc: [], files: [], ...o });
async function outcome(bb, r) { try { return await bb.T.openCompose(r); } catch (e) { return "ERROR: " + e.message; } }
const blocked = (out, re) => out && out.review && out.review.blocked && out.review.problems.some(p => re.test(p));

(async () => {
  // 1. the old failure: an empty id must never match a message
  let bb = makeBetterbird({ ignoreFilter: true });
  let out = await outcome(bb, req({ kind: "reply", msgid: "", send: true, allowed: ["me@example.com"] }));
  check(bb.sent.length === 0 && /cannot find/.test(out), "a reply with no message id is refused, nothing sent (" + out + ")");

  // 2. Betterbird ignores the search and lists other mail: the add-on must not take the first one
  bb = makeBetterbird({ ignoreFilter: true });
  out = await outcome(bb, req({ kind: "reply", msgid: "not-here@x.example", send: true, allowed: ["friend@friend.example"], expect_from: "friend@friend.example" }));
  check(bb.sent.length === 0 && /cannot find/.test(out), "a search that lists everything does not pick some other message");

  // 3. the right id but a different sender than the app expects
  bb = makeBetterbird();
  out = await outcome(bb, req({ kind: "reply", msgid: "promo-1@dominos.example", send: true, allowed: ["friend@friend.example"], expect_from: "friend@friend.example" }));
  check(bb.sent.length === 0 && /different message/.test(out), "a message from another sender than expected is refused");

  // 4. Send now prepares, shows Betterbird's message, and sends only after you confirm it
  bb = makeBetterbird();
  let r = req({ kind: "new", msgid: "", to: ["me@example.com"], send: true, allowed: ["me@example.com"] });
  out = await outcome(bb, r);
  check(out.review && !out.review.blocked && out.review.to.join() === "me@example.com" && bb.sent.length === 0, "Send now stops with Betterbird's message for you to confirm; nothing sent yet");
  let d = await bb.T.decide({ id: r.id, decision: "send", fp: out.review.fp });
  check(d.ok && /^Sent/.test(d.message) && bb.sent.length === 1 && bb.sent[0].to.join() === "me@example.com", "after you confirm it is sent to you only");

  // 5. Betterbird's window ends up addressed to someone else: shown as blocked, and even a "send" answer cannot send it
  bb = makeBetterbird({ forceTo: ["Domino's <offers@dominos.example>"] });
  r = req({ kind: "new", msgid: "", to: ["me@example.com"], send: true, allowed: ["me@example.com"] });
  out = await outcome(bb, r);
  check(blocked(out, /dominos/), "a window addressed to someone you did not choose is shown as not sendable");
  check(out.review.to[0].includes("dominos"), "the confirmation shows Betterbird's real recipient");

  // 6. replies
  bb = makeBetterbird();
  r = req({ kind: "reply", msgid: "hello-2@friend.example", send: true, allowed: ["friend@friend.example"], expect_from: "friend@friend.example" });
  out = await outcome(bb, r);
  d = await bb.T.decide({ id: r.id, decision: "send", fp: out.review.fp });
  check(!out.review.blocked && d.ok && bb.sent.length === 1, "a reply to the confirmed sender is sent after you confirm");
  bb = makeBetterbird();
  out = await outcome(bb, req({ kind: "reply", msgid: "hello-2@friend.example", send: true, allowed: ["someone@else.example"], expect_from: "friend@friend.example" }));
  check(blocked(out, /friend@friend/) && bb.sent.length === 0, "a reply whose real recipient differs from the chosen one is not sendable");

  // 7. no list of allowed recipients (an older app): never sendable
  bb = makeBetterbird();
  out = await outcome(bb, req({ kind: "new", msgid: "", to: ["me@example.com"], send: true }));
  check(blocked(out, /did not say/), "without a recipient list from the app it is not sendable");

  // 8. the add-on's own switch is off: opened only
  bb = makeBetterbird({ store: { allowSend: false } });
  out = await outcome(bb, req({ kind: "new", msgid: "", to: ["me@example.com"], send: true, allowed: ["me@example.com"] }));
  check(bb.sent.length === 0 && typeof out === "string" && /off in this add-on/.test(out), "with the add-on's sending option off it only opens");

  // 9. an address book entry in the window cannot be checked
  bb = makeBetterbird({ forceTo: [{ id: "contact-1", type: "contact" }] });
  out = await outcome(bb, req({ kind: "new", msgid: "", to: ["me@example.com"], send: true, allowed: ["me@example.com"] }));
  check(blocked(out, /address book/), "an address book entry is not sendable blindly");

  // 10. a request is handled once, also after a restart (kept in storage)
  bb = makeBetterbird();
  const first = await bb.T.claimCompose("same-id"), again = await bb.T.claimCompose("same-id");
  check(first === true && again === false, "the same request is never handled twice");

  // 11. a sender identity Betterbird does not have: a warning that shows the real sender, not a silent swap
  bb = makeBetterbird();
  out = await outcome(bb, req({ kind: "new", msgid: "", to: ["me@example.com"], from: "other@example.com", send: true, allowed: ["me@example.com"] }));
  check(!out.review.blocked && out.review.problems.some(p => /no identity for other@example.com/.test(p)), "an unknown sender address is pointed out in the confirmation");

  // 12. a forward that lost a recipient
  bb = makeBetterbird({ forceTo: ["a@x.example"] });
  out = await outcome(bb, req({ kind: "forward", msgid: "hello-2@friend.example", to: ["a@x.example", "b@x.example"], send: true, allowed: ["a@x.example", "b@x.example"], expect_from: "friend@friend.example" }));
  check(blocked(out, /not the one you typed/), "a forward that lost a recipient is not sendable");

  // 13. the window never becomes ready
  bb = makeBetterbird({ neverReady: true });
  out = await outcome(bb, req({ kind: "new", msgid: "", to: ["me@example.com"], send: true, allowed: ["me@example.com"] }));
  check(blocked(out, /did not finish loading/), "a window that is not ready is not sendable");

  // 14. the message is changed in Betterbird after you saw it: not sent
  bb = makeBetterbird();
  r = req({ kind: "new", msgid: "", to: ["me@example.com"], send: true, allowed: ["me@example.com"] });
  out = await outcome(bb, r);
  [...bb.tabs.values()][0].to = ["someone@else.example"];
  d = await bb.T.decide({ id: r.id, decision: "send", fp: out.review.fp });
  check(!d.ok && /changed/.test(d.message) && bb.sent.length === 0, "a message changed after you saw it is not sent");

  // 15. cancel closes it; keep leaves it; Betterbird restarted in between: not sent
  bb = makeBetterbird();
  r = req({ kind: "new", msgid: "", to: ["me@example.com"], send: true, allowed: ["me@example.com"] });
  out = await outcome(bb, r);
  d = await bb.T.decide({ id: r.id, decision: "cancel" });
  check(d.ok && /Cancelled/.test(d.message) && bb.tabs.size === 0 && bb.sent.length === 0, "cancel closes the prepared message and sends nothing");
  d = await bb.T.decide({ id: r.id, decision: "send" });
  check(!d.ok && bb.sent.length === 0, "an answer for a message that is no longer prepared sends nothing");

  console.log(fails ? `\n${fails} add-on check(s) FAILED` : "\nadd-on checks: all good");
  process.exit(fails ? 1 : 0);
})();
