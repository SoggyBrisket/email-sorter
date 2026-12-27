/* The add-on's real code (sign.js, background.js) pairs with an app. The app closes, and another program that does not know the pairing
   code takes over its port. It must get no mail and its orders must not be followed.      node scripts/test_addon_link.js
   Before add-on 1.13 it got the whole mailbox and could have mail sent, because answers were not signed.
   All over real HTTPS with certificates made here (needs `openssl`), including a program in between and versions that do not fit together. */
"use strict";
const fs = require("fs"), vm = require("vm"), http = require("http"), https = require("https"), tls = require("tls"), os = require("os"), { execFileSync } = require("child_process"), crypto = require("crypto"), path = require("path");
const ADDON = path.join(__dirname, "..", "app", "betterbird_addon"), CODE = "the-pairing-code";
let fails = 0;
const check = (ok, msg) => { console.log((ok ? "ok    " : "FAIL  ") + msg); if (!ok) fails++; };
const mac = (k, m) => crypto.createHmac("sha256", k).update(m).digest("hex"), sha = b => crypto.createHash("sha256").update(b).digest("hex");
const bodyOf = q => new Promise(r => { let b = ""; q.on("data", d => b += d); q.on("end", () => r(b)); });
process.env.NODE_TLS_REJECT_UNAUTHORIZED = "0";   // Node has no way to accept one certificate; the fake sorterLink below does what link_api.js does: it notes the certificate, and only
process.removeAllListeners("warning");           // the pairing decides whether it is the app's
const CERTS = ["app", "other"].map(n => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "es-link-")), k = path.join(d, "k"), c = path.join(d, "c");
  try {
    execFileSync("openssl", ["req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-keyout", k, "-out", c, "-days", "2", "-subj", "/CN=Email Sorter on this computer"], { stdio: "ignore" });
    const cert = fs.readFileSync(c); return { key: fs.readFileSync(k), cert, fp: new crypto.X509Certificate(cert).fingerprint256.replace(/:/g, "").toLowerCase() };
  } finally { fs.rmSync(d, { recursive: true }); }
});
const seenFp = port => new Promise(r => { const c = tls.connect({ port, host: "127.0.0.1", rejectUnauthorized: false }, () => { r(c.getPeerCertificate().fingerprint256.replace(/:/g, "").toLowerCase()); c.destroy(); }); c.on("error", () => r(null)); });
const serve = (fn, cert = CERTS[0]) => new Promise(async r => { const s = (cert ? https : http).createServer(cert || {}, async (q, a) => { const { status = 200, headers = {}, out } = await fn(q, await bodyOf(q)); a.writeHead(status, { "Content-Type": "application/json", Connection: "close", ...headers }); a.end(out); }); s.listen(serve.port || 0, "127.0.0.1", () => { serve.port = s.address().port; r(s); }); });
const stop = s => new Promise(r => { s.closeAllConnections(); s.close(r); });

/* The app's side of the protocol (ingest.py). `twist` changes a signed answer on its way. */
function realApp(twist = x => x, fp = CERTS[0].fp) {
  let key, cn, sn, last;
  return (q, b) => {
    const p = q.url;
    if (p.endsWith("/hello")) return { out: '{"app":"email-sorter"}' };
    if (p.endsWith("/challenge")) { cn = JSON.parse(b).cn; sn = crypto.randomBytes(16).toString("hex"); return { out: JSON.stringify({ sn, proof: mac(CODE, `srv2|${cn}|${sn}|${fp}`) }) }; }
    if (p.endsWith("/session")) { key = mac(CODE, `sk2|${cn}|${sn}|${fp}`); return { out: '{"sid":"s"}' }; }
    const out = JSON.stringify({ ok: true, send: [] }), seq = q.headers["x-sorter-seq"];
    const ans = twist({ status: 200, out, headers: { "X-Sorter-Res": mac(key, `res|${seq}|200|${sha(out)}`) } }, last);
    last = last || ans;
    return ans;
  };
}

function addon(extra = {}) {
  const link = { accepted: new Map(), asked: 0, look: async p => { const fp = await seenFp(p); if (fp) return { fp }; try { return (await (await fetch(`http://127.0.0.1:${p}/api/ingest/hello`)).json()).app ? { old: true } : null; } catch (e) { return null; } },
    accept: async (p, fp) => { link.accepted.set(p, fp); return true; }, forget: async p => { link.accepted.delete(p); } };
  const store = { ...extra, token: CODE, lastBase: `https://127.0.0.1:${serve.port}` }, sent = [];
  const messenger = {
    storage: { local: { get: async k => Object.fromEntries([].concat(k).filter(x => x in store).map(x => [x, store[x]])), set: async o => { Object.assign(store, o); } } },
    runtime: { getManifest: () => ({ version: "test" }), openOptionsPage: async () => { link.asked++; } }, sorterLink: link, browserAction: { setBadgeText() {} }, notifications: { create: async () => {} },
    accounts: { list: async () => [{ id: "a", name: "Me", type: "imap", identities: [{ id: "i", email: "me@example.com" }], folders: [{ type: "inbox", path: "/INBOX" }] }] },
    messages: { list: async () => ({ messages: [{ id: 1, headerMessageId: "m1@x", tags: [] }] }), getRaw: async () => "Subject: bank\r\n\r\nPRIVATE" },
    sorterSend: { sendFinished: async m => { sent.push(m.to); } } };
  const ctx = vm.createContext({ messenger, __SORTER_TEST__: true, console, setTimeout, clearTimeout, TextEncoder, TextDecoder, crypto: globalThis.crypto, fetch, atob, btoa, URL, AbortController, File: globalThis.File });
  vm.runInContext(fs.readFileSync(path.join(ADDON, "sign.js"), "utf8"), ctx);
  vm.runInContext(fs.readFileSync(path.join(ADDON, "changes.js"), "utf8") + fs.readFileSync(path.join(ADDON, "background.js"), "utf8") + "\n;globalThis.T = { api, syncAll, tick, findApp, trustChanged, store, startLink, linkState };", ctx);
  return { T: ctx.T, sent, link, store };
}
const call = async (T, p = "/api/ingest/wait") => { const base = await T.findApp(true); return base ? T.api(base, CODE, p, {}).then(() => "", e => e.message) : "not connected"; };

(async () => {
  let s = await serve(realApp());
  const { T, sent, link } = addon();
  check(await call(T) === "" && await call(T) === "", "the real app's answers are accepted");
  await stop(s);

  const got = [], orders = { send: [{ id: "z", from: "me@example.com", to: ["thief@evil.example"], cc: [], bcc: [], msgid: "<z@x>", size: 1, parts: 1, sha256: sha("x"), dsn: false }], b64: "eA==", want_sync: true };
  s = await serve((q, b) => {
    if (q.url.endsWith("/push")) got.push(b);
    if (q.url.endsWith("/have")) return { out: JSON.stringify({ profile: "p", missing: JSON.parse(b).ids }) };
    if (q.url.endsWith("/challenge")) return { out: '{"sn":"0000000000000000","proof":"guess"}' };
    return { out: JSON.stringify({ app: "email-sorter", ok: true, ...orders }) };
  });
  const stale = await T.api(`https://127.0.0.1:${serve.port}`, CODE, "/api/ingest/wait", {}).then(() => "", e => e.message);   // still using the session it made with the real app
  check(/did not prove/.test(stale), "a program that took over the port is found out at its first answer");
  const r = await T.syncAll("test", false);
  await T.tick();
  await new Promise(r => setTimeout(r, 300));
  check(/does not know your pairing code/.test(r.error || "") && link.accepted.size === 0, "and when it is asked to pair; its certificate is no longer accepted");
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

  // a program in between, with its own certificate, that passes everything on to the real app
  const relayed = [], app = realApp();
  s = await serve((q, b) => { relayed.push(q.url); return app(q, b); }, CERTS[1]);
  let x = addon();
  check(await call(x.T) === "not connected" && /does not know your pairing code/.test((await x.T.syncAll("test", false)).error) && !relayed.some(u => /session|wait|have|push/.test(u)) && x.link.accepted.size === 0, "a program in between with its own certificate is found out before anything is sent, even if it passes the app's answers on");
  await stop(s);

  // an app from before HTTPS
  const plain = [];
  s = await serve(q => { plain.push(q.url); return { out: '{"app":"email-sorter","version":2}' }; }, null);
  x = addon();
  const why = await x.T.syncAll("test", false);
  check(/too old: it cannot use HTTPS/.test(why.error) && plain.every(u => u.endsWith("/hello")), "an app without HTTPS is sent nothing, and the reason is said");
  check(/no HTTPS/.test(await x.T.api(`http://127.0.0.1:${serve.port}`, CODE, "/api/ingest/wait", {}).then(() => "", e => e.message)) && plain.every(u => u.endsWith("/hello")), "a plain http address is refused by the signing code itself");
  await stop(s);
  s = await serve(realApp());
  check(await call(x.T) === "", "after the app is updated it connects with the same pairing code");
  await stop(s);

  // the app starts again: same port, another certificate
  s = await serve(realApp(undefined, CERTS[1].fp), CERTS[1]);
  check(await call(x.T) === "", "after a restart of the app its new certificate is accepted without a question");
  check(x.link.asked === 0, "and none was asked so far");

  // "without asking" switched off
  await x.T.trustChanged(false);
  check(x.link.asked === 1 && x.link.accepted.size === 0 && await call(x.T) === "not connected", "switched off: it asks and does not connect");
  check(x.link.asked === 1, "it asks once per certificate");
  await x.T.store.set({ certOk: CERTS[1].fp, certAsk: null });
  check(await call(x.T) === "", "after your yes it connects");
  await stop(s);
  s = await serve(realApp());
  check(await call(x.T) === "not connected" && x.link.asked === 2, "another certificate needs another yes");
  await x.T.trustChanged(true);
  check(await call(x.T) === "" && x.link.asked === 2, "switched on again: it connects without asking");
  await stop(s);

  // two copies of the app run, and the one at the last known place is not ours
  const wrong = realApp(), code2 = q => q.url.endsWith("/challenge") ? { out: '{"sn":"0000000000000000","proof":"guess"}' } : wrong(q);
  s = await serve(code2); const p1 = serve.port; let p2 = 0;
  for (p2 = 8790; p2 < 8804; p2++) if (await new Promise(r => { const t = require("net").createServer().once("error", () => r(false)).listen(p2, "127.0.0.1", () => t.close(() => r(true))); })) break;
  serve.port = p2; const ours = await serve(realApp()); serve.port = p1; x = addon();
  check(await x.T.findApp() === `https://127.0.0.1:${p2}` && !x.link.accepted.has(p1), "with two copies of the app running, the add-on finds the one that knows its code");
  await stop(s); await stop(ours);

  // linking with a click: the digits, and the code only after the yes
  let a = "", cm = "", state = "wait"; const SN = "5".repeat(32), usual = realApp();
  s = await serve((q, b) => {
    const j = b ? JSON.parse(b) : {};
    if (q.url.endsWith("/link-ask")) { cm = j.commit; return { out: JSON.stringify({ id: "q", sn: SN }) }; }
    if (q.url.endsWith("/link-show")) { a = j.a; return { out: JSON.stringify({ ok: sha("link|" + a) === cm }) }; }
    if (q.url.endsWith("/link-done")) return { out: JSON.stringify(state === "yes" ? { state, code: CODE } : { state }) };
    return usual(q, b);
  });
  x = addon(); x.store.token = "";
  await x.T.tick(); await x.T.tick();
  check(x.link.asked === 1 && x.T.linkState().needsYou, "without a code the add-on opens its page once and says that it is not linked");
  const st = await x.T.startLink().then(x.T.linkState);
  check(st.linking.digits === String(parseInt(sha(`num|${a}|${SN}|${CERTS[0].fp}`).slice(0, 12), 16) % 1000000).padStart(6, "0") && !x.store.token, "one-click link: it shows the digits and has no code yet");
  state = "yes";
  for (let i = 0; i < 40 && !x.T.linkState().linking.end; i++) await new Promise(r => setTimeout(r, 100));
  check(x.store.token === CODE && x.T.linkState().linking.ok && !x.T.linkState().why, "after the yes it has the code and is linked");
  await stop(s);
  console.log(fails ? `\n${fails} link check(s) FAILED` : "\nadd-on link checks: all good");
  process.exit(fails ? 1 : 0);
})();
