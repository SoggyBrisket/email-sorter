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
    // like Betterbird: a reply is addressed to the sender of the message being answered
    const to = opts.forceTo || det.to || (src ? [src.author] : []);
    tabs.set(id, { to: [].concat(to), cc: det.cc || [], bcc: det.bcc || [], body: "<html><body></body></html>" });
    return { id };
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
    },
  };
  const ctx = vm.createContext({ messenger, __SORTER_TEST__: true, console, setTimeout, clearTimeout, TextEncoder, crypto: globalThis.crypto, fetch: async () => { throw new Error("no app in this test"); }, atob, btoa, URL, AbortController, File: globalThis.File || class {} });
  vm.runInContext(fs.readFileSync(path.join(ADDON, "sign.js"), "utf8"), ctx);
  vm.runInContext(fs.readFileSync(path.join(ADDON, "background.js"), "utf8") + "\n;globalThis.T = { openCompose, claimCompose, recipientsOf, findLocalMessage };", ctx);
  return { T: ctx.T, sent, store };
}

const req = o => ({ id: "r" + Math.random(), body: "test", html: "", subject: "test", from: "", cc: [], bcc: [], files: [], ...o });
async function outcome(bb, r) { try { return await bb.T.openCompose(r); } catch (e) { return "ERROR: " + e.message; } }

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

  // 4. a normal new message to yourself is sent, to you only
  bb = makeBetterbird();
  out = await outcome(bb, req({ kind: "new", msgid: "", to: ["me@example.com"], send: true, allowed: ["me@example.com"] }));
  check(bb.sent.length === 1 && bb.sent[0].to.join() === "me@example.com" && /^Sent/.test(out), "a new message to yourself is sent to you (" + out + ")");

  // 5. Betterbird's window ends up addressed to someone else: not sent
  bb = makeBetterbird({ forceTo: ["Domino's <offers@dominos.example>"] });
  out = await outcome(bb, req({ kind: "new", msgid: "", to: ["me@example.com"], send: true, allowed: ["me@example.com"] }));
  check(bb.sent.length === 0 && /NOT sent/.test(out) && /dominos/.test(out), "a window addressed to someone you did not confirm is not sent");

  // 6. a reply goes only to the shown sender
  bb = makeBetterbird();
  out = await outcome(bb, req({ kind: "reply", msgid: "hello-2@friend.example", send: true, allowed: ["friend@friend.example"], expect_from: "friend@friend.example" }));
  check(bb.sent.length === 1 && /^Sent/.test(out), "a reply to the confirmed sender is sent");
  bb = makeBetterbird();
  out = await outcome(bb, req({ kind: "reply", msgid: "hello-2@friend.example", send: true, allowed: ["someone@else.example"], expect_from: "friend@friend.example" }));
  check(bb.sent.length === 0 && /NOT sent/.test(out), "a reply whose real recipient differs from the confirmed one is not sent");

  // 7. no list of allowed recipients (an older app): never sent
  bb = makeBetterbird();
  out = await outcome(bb, req({ kind: "new", msgid: "", to: ["me@example.com"], send: true }));
  check(bb.sent.length === 0 && /NOT sent/.test(out), "without a recipient list from the app nothing is sent");

  // 8. the add-on's own switch is off: opened only
  bb = makeBetterbird({ store: { allowSend: false } });
  out = await outcome(bb, req({ kind: "new", msgid: "", to: ["me@example.com"], send: true, allowed: ["me@example.com"] }));
  check(bb.sent.length === 0 && /Press Send there/.test(out), "with the add-on's sending option off nothing is sent");

  // 9. an address book entry in the window cannot be checked: not sent
  bb = makeBetterbird({ forceTo: [{ id: "contact-1", type: "contact" }] });
  out = await outcome(bb, req({ kind: "new", msgid: "", to: ["me@example.com"], send: true, allowed: ["me@example.com"] }));
  check(bb.sent.length === 0 && /NOT sent/.test(out), "an address book entry is not sent blindly");

  // 10. a request is handled once, also after a restart (kept in storage)
  bb = makeBetterbird();
  const first = await bb.T.claimCompose("same-id"), again = await bb.T.claimCompose("same-id");
  check(first === true && again === false, "the same request is never handled twice");

  // 11. a sender identity Betterbird does not have: not sent from the default one instead
  bb = makeBetterbird();
  out = await outcome(bb, req({ kind: "new", msgid: "", to: ["me@example.com"], from: "other@example.com", send: true, allowed: ["me@example.com"] }));
  check(bb.sent.length === 0 && /no identity/.test(out), "an unknown sender address is not swapped for the default one");

  // 12. a forward goes exactly to the typed people
  bb = makeBetterbird({ forceTo: ["a@x.example"] });
  out = await outcome(bb, req({ kind: "forward", msgid: "hello-2@friend.example", to: ["a@x.example", "b@x.example"], send: true, allowed: ["a@x.example", "b@x.example"], expect_from: "friend@friend.example" }));
  check(bb.sent.length === 0 && /NOT sent/.test(out), "a forward that lost a recipient is not sent");

  // 13. the window never becomes ready: not sent
  bb = makeBetterbird({ neverReady: true });
  out = await outcome(bb, req({ kind: "new", msgid: "", to: ["me@example.com"], send: true, allowed: ["me@example.com"] }));
  check(bb.sent.length === 0 && /not ready/.test(out), "a window that is not ready is not sent");

  console.log(fails ? `\n${fails} add-on check(s) FAILED` : "\nadd-on checks: all good");
  process.exit(fails ? 1 : 0);
})();
