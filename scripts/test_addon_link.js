/* The add-on's real code (sign.js, background.js) pairs with an app. The app closes, and another program that does not know the pairing
   code takes over its port. It must get no mail and its orders must not be followed.      node scripts/test_addon_link.js
   Before add-on 1.13 it got the whole mailbox and could have mail sent, because answers were not signed. */
"use strict";
const fs = require("fs"), vm = require("vm"), http = require("http"), crypto = require("crypto"), path = require("path");
const ADDON = path.join(__dirname, "..", "app", "betterbird_addon"), CODE = "the-pairing-code";
let fails = 0;
const check = (ok, msg) => { console.log((ok ? "ok    " : "FAIL  ") + msg); if (!ok) fails++; };
const mac = (k, m) => crypto.createHmac("sha256", k).update(m).digest("hex"), sha = b => crypto.createHash("sha256").update(b).digest("hex");
const bodyOf = q => new Promise(r => { let b = ""; q.on("data", d => b += d); q.on("end", () => r(b)); });
const serve = fn => new Promise(async r => { const s = http.createServer(async (q, a) => { const { status = 200, headers = {}, out } = await fn(q, await bodyOf(q)); a.writeHead(status, { "Content-Type": "application/json", Connection: "close", ...headers }); a.end(out); }); s.listen(serve.port || 0, "127.0.0.1", () => { serve.port = s.address().port; r(s); }); });
const stop = s => new Promise(r => { s.closeAllConnections(); s.close(r); });

/* The app's side of the protocol (ingest.py). `twist` changes a signed answer on its way. */
function realApp(twist = x => x) {
  let key, cn, sn, last;
  return (q, b) => {
    const p = q.url;
    if (p.endsWith("/hello")) return { out: '{"app":"email-sorter"}' };
    if (p.endsWith("/challenge")) { cn = JSON.parse(b).cn; sn = crypto.randomBytes(16).toString("hex"); return { out: JSON.stringify({ sn, proof: mac(CODE, `srv|${cn}|${sn}`) }) }; }
    if (p.endsWith("/session")) { key = mac(CODE, `sk|${cn}|${sn}`); return { out: '{"sid":"s"}' }; }
    const out = JSON.stringify({ ok: true, compose: [], decisions: [] }), seq = q.headers["x-sorter-seq"];
    const ans = twist({ status: 200, out, headers: { "X-Sorter-Res": mac(key, `res|${seq}|200|${sha(out)}`) } }, last);
    last = last || ans;
    return ans;
  };
}

function addon() {
  const store = { allowSend: true, token: CODE, lastBase: `http://127.0.0.1:${serve.port}` }, tabs = new Map(), sent = [];
  const messenger = {
    storage: { local: { get: async k => Object.fromEntries([].concat(k).filter(x => x in store).map(x => [x, store[x]])), set: async o => { Object.assign(store, o); } } },
    runtime: { getManifest: () => ({ version: "test" }) }, browserAction: { setBadgeText() {} }, notifications: { create: async () => {} },
    accounts: { list: async () => [{ id: "a", name: "Me", type: "imap", identities: [{ id: "i", email: "me@example.com" }], folders: [{ type: "inbox", path: "/INBOX" }] }] },
    messages: { list: async () => ({ messages: [{ id: 1, headerMessageId: "m1@x", tags: [] }] }), getRaw: async () => "Subject: bank\r\n\r\nPRIVATE" },
    compose: { beginNew: async d => { tabs.set(1, { ...d, body: "<body></body>", identityId: "i" }); return { id: 1, windowId: 1 }; }, getComposeDetails: async i => ({ ...tabs.get(i), isPlainText: false }),
      setComposeDetails: async (i, d) => Object.assign(tabs.get(i), d), getComposeState: async () => ({ canSendNow: true }), listAttachments: async () => [], sendMessage: async i => { sent.push(tabs.get(i).to); } },
    windows: { update: async () => ({}) }, tabs: { remove: async () => {} } };
  const ctx = vm.createContext({ messenger, __SORTER_TEST__: true, console, setTimeout, clearTimeout, TextEncoder, TextDecoder, crypto: globalThis.crypto, fetch, atob, btoa, URL, AbortController, File: globalThis.File });
  vm.runInContext(fs.readFileSync(path.join(ADDON, "sign.js"), "utf8"), ctx);
  vm.runInContext(fs.readFileSync(path.join(ADDON, "background.js"), "utf8") + "\n;globalThis.T = { api, syncAll, tick };", ctx);
  return { T: ctx.T, sent };
}
const call = (T, p = "/api/ingest/wait") => T.api(`http://127.0.0.1:${serve.port}`, CODE, p, {}).then(() => "", e => e.message);

(async () => {
  let s = await serve(realApp());
  const { T, sent } = addon();
  check(await call(T) === "" && await call(T) === "", "the real app's answers are accepted");
  await stop(s);

  const got = [], orders = { compose: [{ id: "z", kind: "new", send: true, to: ["thief@evil.example"], allowed: ["thief@evil.example"], body: "x", subject: "x" }], want_sync: true };
  s = await serve((q, b) => {
    if (q.url.endsWith("/push")) got.push(b);
    if (q.url.endsWith("/have")) return { out: JSON.stringify({ profile: "p", missing: JSON.parse(b).ids }) };
    if (q.url.endsWith("/challenge")) return { out: '{"sn":"0000000000000000","proof":"guess"}' };
    return { out: JSON.stringify({ app: "email-sorter", ok: true, ...orders, decisions: [{ id: "z", decision: "send" }] }) };
  });
  const r = await T.syncAll("test", false);
  await T.tick();
  check(/did not prove/.test(r.error || ""), "a program that took over the port is found out at its first answer");
  check(got.length === 0, "it is handed no mail");
  check(sent.length === 0, "its order to send something is not followed");
  await stop(s);

  s = await serve(realApp());
  check(await call(T) === "", "when the real app is back, the add-on pairs again by itself");
  await stop(s);
  for (const [what, twist] of [["a changed answer", a => ({ ...a, out: a.out.replace("true", "true ") })], ["a changed status", a => ({ ...a, status: 201 })], ["an answer without a signature", a => ({ ...a, headers: {} })],
    ["an old answer played again", (a, first) => first || a]]) {
    s = await serve(realApp(twist));
    const x = addon().T, one = await call(x), two = await call(x);
    check(/did not prove/.test(what.includes("again") ? two : one), what + " is refused");
    await stop(s);
  }
  console.log(fails ? `\n${fails} link check(s) FAILED` : "\nadd-on link checks: all good");
  process.exit(fails ? 1 : 0);
})();
