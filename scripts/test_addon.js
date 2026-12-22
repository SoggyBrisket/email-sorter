/* Checks what the Betterbird add-on opens, with a pretend Betterbird (no app, no mail). It must never send:
     node scripts/test_addon.js
   The first case is the real failure seen with add-on 1.9: a new message was treated as a reply to "the message with no id",
   Betterbird's search ignored the empty id and listed every message, and the reply went to the first one (a shop's newsletter). */
"use strict";
const fs = require("fs"), path = require("path"), vm = require("vm");
const ADDON = path.join(__dirname, "..", "app", "betterbird_addon");
let fails = 0;
const check = (cond, msg) => { console.log((cond ? "ok    " : "FAIL  ") + msg); if (!cond) fails++; };

function makeBetterbird(opts = {}) {
  const store = { ...(opts.store || {}) }, seen = [];
  const mail = opts.mail || [
    { id: 1, headerMessageId: "promo-1@dominos.example", author: "Domino's <offers@dominos.example>", folder: { type: "inbox" } },
    { id: 2, headerMessageId: "hello-2@friend.example", author: "Friend <friend@friend.example>", folder: { type: "inbox" } },
  ];
  const tabs = new Map(); let next = 1; const sent = [];
  const open = (src, det) => {
    const id = next++;
    if (opts.onOpen) opts.onOpen(id, ctx.T);
    // like Betterbird: a reply is addressed to the sender of the message being answered
    const to = opts.forceTo || det.to || (src ? [src.author] : []);
    tabs.set(id, { det, to: [].concat(to), cc: det.cc || [], bcc: det.bcc || [], body: "<html><body></body></html>" });
    return { id, windowId: id };
  };
  const messenger = {
    storage: { local: { get: async k => { const o = {}; for (const x of [].concat(k)) if (x in store) o[x] = store[x]; return o; }, set: async o => { Object.assign(store, JSON.parse(JSON.stringify(o))); } } },
    runtime: { getManifest: () => ({ version: "test" }) },
    accounts: { list: async () => [{ id: "a1", name: "A", identities: opts.noIdentity ? [] : [{ id: "i1", email: "me@example.com", name: "Me" }, { id: "i2", email: "second@example.com" }] }] },
    messages: {
      // opts.ignoreFilter = an older Betterbird that ignores the search and lists everything
      query: async q => ({ messages: opts.ignoreFilter || !q.headerMessageId ? mail.slice() : mail.filter(m => m.headerMessageId === q.headerMessageId) }),
    },
    compose: {
      beginNew: async det => open(null, det || {}),
      beginReply: async (id, how, det) => open(mail.find(m => m.id === id), det || {}),
      beginForward: (id, how, det) => (det && det.identityId ? Promise.resolve(open(null, det)) : new Promise(() => {})),   // the real one never answers without a sender
      getComposeDetails: async id => ({ ...tabs.get(id), isPlainText: false }),
      setComposeDetails: async (id, d) => Object.assign(tabs.get(id), d),
      sendMessage: async id => { sent.push(tabs.get(id)); },
      addAttachment: async () => ({}),
    },
    windows: { update: async (id, o) => { if (opts.noLook) throw new Error("not here"); seen.push(["window", id, o]); return {}; } },
    theme: { update: async (id, th) => { if (opts.noLook) throw new Error("not here"); seen.push(["theme", id, th]); } },
    tabs: { insertCSS: async (id, o) => { if (opts.noLook) throw new Error("not here"); seen.push(["css", id, o.code]); } },
  };
  const ctx = vm.createContext({ messenger, __SORTER_TEST__: true, console, setTimeout, clearTimeout, TextEncoder, crypto: globalThis.crypto, fetch: async () => { throw new Error("no app in this test"); }, atob, btoa, URL, AbortController, File: globalThis.File || class {} });
  vm.runInContext(fs.readFileSync(path.join(ADDON, "sign.js"), "utf8"), ctx);
  vm.runInContext(fs.readFileSync(path.join(ADDON, "background.js"), "utf8") + "\n;globalThis.T = { openCompose, claimCompose, findLocalMessage, onWindowCreated, identities };", ctx);
  return { T: ctx.T, sent, store, tabs, seen };
}

const req = o => ({ id: "r" + Math.random(), body: "test", html: "", subject: "test", from: "", cc: [], bcc: [], files: [], ...o });
async function outcome(bb, r) { try { return await bb.T.openCompose(r); } catch (e) { return "ERROR: " + e.message; } }
const LOOK = { dark: true, rect: { left: 10, top: 20, width: 900, height: 600 }, colors: { ground: "#11151b", panel: "#181e26", panel2: "#1f2630", ink: "#e4e9ef", muted: "#92a0b0", rule: "#2c3643", accent: "#6d9bff", "accent-ink": "#0b1220", "accent-soft": "#22324f" } };
const only = bb => [...bb.tabs.values()][0];

(async () => {
  // 1. the old failure: an empty id must never match a message
  let bb = makeBetterbird({ ignoreFilter: true });
  let out = await outcome(bb, req({ kind: "reply", msgid: "" }));
  check(bb.tabs.size === 0 && /cannot find/.test(out), "a reply with no message id is refused, nothing opened (" + out + ")");
  // 2. Betterbird ignores the search and lists other mail: the add-on must not take the first one
  out = await outcome(bb, req({ kind: "reply", msgid: "not-here@x.example", expect_from: "friend@friend.example" }));
  check(bb.tabs.size === 0 && /cannot find/.test(out), "a search that lists everything does not pick some other message");
  // 3. the right id but a different sender than the app expects
  bb = makeBetterbird();
  out = await outcome(bb, req({ kind: "reply", msgid: "promo-1@dominos.example", expect_from: "friend@friend.example" }));
  check(bb.tabs.size === 0 && /different message/.test(out), "a message from another sender than expected is refused");

  // 4. a new message
  bb = makeBetterbird();
  out = await outcome(bb, req({ kind: "new", msgid: "", to: ["bob@example.org"], cc: ["c@example.org"], from: "second@example.com", send: true, allowed: ["bob@example.org"] }));
  check(out === "Opened in Betterbird. Press Send there." && only(bb).to.join() === "bob@example.org" && only(bb).cc.join() === "c@example.org", "a new message opens addressed to who you typed");
  check(only(bb).det.identityId === "i2", "it is sent from the address you chose");
  check(/<p>test<\/p>/.test(only(bb).body), "your text is in it");
  // 5. a reply
  bb = makeBetterbird();
  out = await outcome(bb, req({ kind: "reply", msgid: "hello-2@friend.example", expect_from: "friend@friend.example", send: true }));
  check(/^Opened/.test(out) && /friend@friend/.test(only(bb).to[0]), "a reply opens to the sender of that message");
  check(bb.sent.length === 0, "nothing is sent, whatever the app asks");
  // 6. the add-on cannot send at all
  const man = JSON.parse(fs.readFileSync(path.join(ADDON, "manifest.json"), "utf8")), src = fs.readFileSync(path.join(ADDON, "background.js"), "utf8");
  check(!man.permissions.includes("compose.send") && !/sendMessage\s*\(\s*(tab|p\.)|sendNow|compose\.sendMessage/.test(src), "the add-on has no permission to send and no code that does");
  // 7. an address Betterbird does not have is said, not swapped silently
  bb = makeBetterbird();
  out = await outcome(bb, req({ kind: "new", msgid: "", to: ["bob@example.org"], from: "other@example.com" }));
  check(/no address other@example.com/.test(out), "a sender address Betterbird does not have is pointed out");
  // forwarding always names a sender, and a Betterbird that does not answer does not hold up the next request
  for (const [from, want] of [["second@example.com", "i2"], ["", "i1"], ["alias@example.com", "i1"]]) {
    bb = makeBetterbird();
    out = await outcome(bb, req({ kind: "forward", msgid: "hello-2@friend.example", to: ["bob@example.org"], from }));
    check(/^Opened/.test(out) && only(bb).det.identityId === want, `forward from "${from}" opens, with ${want} as the sender`);
  }
  bb = makeBetterbird({ noIdentity: true });
  out = await outcome(bb, req({ kind: "forward", msgid: "hello-2@friend.example", to: ["bob@example.org"] }));
  check(/did not open the write window/.test(out), "if Betterbird never answers, the app is told so");
  bb = makeBetterbird();
  // 8. handled once, also after a restart (kept in storage)
  const first = await bb.T.claimCompose("same-id"), again = await bb.T.claimCompose("same-id");
  check(first === true && again === false, "the same request is never handled twice");
  check(JSON.stringify(await bb.T.identities()) === '[{"email":"me@example.com","name":"Me"},{"email":"second@example.com","name":"A"}]', "the app is told which addresses Betterbird can send from");

  // 9. the look
  bb = makeBetterbird({ onOpen: (id, T) => { T.onWindowCreated({ id: 77, type: "normal" }); T.onWindowCreated({ id, type: "messageCompose" }); } });
  await outcome(bb, req({ kind: "new", msgid: "", to: ["bob@example.org"], look: LOOK }));
  const themes = bb.seen.filter(x => x[0] === "theme"), sizes = bb.seen.filter(x => x[0] === "window" && x[2].width);
  check(themes.length && themes.every(x => x[1] === 1) && sizes.every(x => x[1] === 1), "only the window opened for the app is changed, never another Betterbird window");
  check(themes[0][2].colors.toolbar === "#181e26" && themes[0][2].properties.color_scheme === "dark" && sizes[0][2].width === 900 && sizes[0][2].left === 10, "it gets the app's colours, size and place");
  bb.seen.length = 0; bb.T.onWindowCreated({ id: 5, type: "messageCompose" }); await new Promise(r => setTimeout(r, 20));
  check(bb.seen.length === 0, "a write window you open yourself in Betterbird is left alone");
  check(!/181e26/.test(only(bb).body), "the colours are not part of the message");
  bb = makeBetterbird();
  await outcome(bb, req({ kind: "new", msgid: "", to: ["bob@example.org"], look: { colors: { ...LOOK.colors, panel: "red;} body{background:url(http://x)" } } }));
  check(!bb.seen.some(x => x[0] === "theme" || x[0] === "css"), "anything that is not a plain colour is not used");
  bb = makeBetterbird({ noLook: true });
  out = await outcome(bb, req({ kind: "new", msgid: "", to: ["bob@example.org"], look: LOOK }));
  check(/^Opened/.test(out), "if Betterbird refuses the look, the window still opens");

  console.log(fails ? `\n${fails} add-on check(s) FAILED` : "\nadd-on checks: all good");
  process.exit(fails ? 1 : 0);
})();
