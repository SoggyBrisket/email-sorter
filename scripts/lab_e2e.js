// Run by test_lab.py. Loads app/web/testlab_worker.js (the fake Betterbird) under Node; it loads the real add-on itself.
// usage: node lab_e2e.js <base url> <cookie> <worker.js> <add-on folder> <phase a|b>
// Phase a: first start, sync, new mail by event. Phase b (a new process = Betterbird opened again): catch-up, reply, clean-up.
const fs = require("fs"), vm = require("vm");
const [, , base, cookie, workerPath, addonDir, phase] = process.argv;
const posted = [], g = globalThis;
g.self = g; g.location = new URL(base); g.postMessage = m => posted.push(m);
const nf = g.fetch.bind(g);
g.fetch = (u, o = {}) => nf(String(u).startsWith("/") ? base + u : u, { ...o, headers: { ...(o.headers || {}), Cookie: cookie, "X-Requested-With": "sorter", Origin: base } });
g.importScripts = (...u) => u.forEach(p => vm.runInThisContext(fs.readFileSync(addonDir + "/" + p.split("/").pop(), "utf8"), { filename: p }));
vm.runInThisContext(fs.readFileSync(workerPath, "utf8"), { filename: "worker" });
const send = d => g.onmessage({ data: d }), sleep = ms => new Promise(r => setTimeout(r, ms));
const state = () => [...posted].reverse().find(m => m.type === "state")?.state;
const J = async (u, body) => (await g.fetch(u, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })).json();
const fails = [];
const lines = () => posted.filter(m => m.type === "log").map(m => new Date(m.line.at).toISOString().slice(14, 23) + " " + m.line.text);
const check = (ok, what) => { console.log((ok ? "ok    " : "FAIL  ") + what); if (!ok) fails.push(what); };
const total = async acct => (await J(`/api/messages?account=${acct}&limit=1`)).total;

(async () => {
  const cfg = await J("/api/testlab/config");
  if (phase === "a") {
    await J("/api/testlab/clear", {});
    await send({ cmd: "start", token: cfg.token, size: 300, reset: true, version: "ci" });
    await send({ cmd: "test" });
    await send({ cmd: "syncNow" });
    check(state().fullSync, "first sync finished and switched on the new-mail push");
    const t1 = await total("test-one-lab"), t2 = await total("test-two-lab");
    check(t1 > 0 && t2 > 0, `both fake accounts got their own profile (${t1} + ${t2} emails shown)`);
    const nm = await J("/api/testlab/new", { count: 3 });
    await send({ cmd: "arrive", messages: nm.messages });
    await sleep(5000);
    const n = (await total("test-one-lab")) + (await total("test-two-lab"));
    check(n === t1 + t2 + 3, `3 new emails reached the app through the event (${t1 + t2} -> ${n})`);
    // conversations: the fake mailbox contains replies with real In-Reply-To / References headers
    const flat = await J("/api/messages?account=test-one-lab&all=1&limit=200");
    const grouped = await J("/api/messages?account=test-one-lab&all=1&limit=200&threads=1");
    check(grouped.threads === true && grouped.total < flat.total, `conversation view groups messages (${flat.total} messages -> ${grouped.total} conversations)`);
    const multi = grouped.rows.find(r => r.tcount >= 2);
    check(!!multi, "a conversation row says how many messages it holds");
    if (multi) {
      const th = await J("/api/thread?id=" + multi.id);
      check(th.messages.length === multi.tcount && th.messages.some(m => m.folder === "sent"), `the conversation lists all ${multi.tcount} messages, including your reply` + (th.messages.length === multi.tcount && th.messages.some(m => m.folder === "sent") ? "" : " " + JSON.stringify({ tcount: multi.tcount, row: multi.subject, folders: th.messages.map(m => m.folder + ":" + m.subject) })));
    }
    // address suggestions, drafts and bad input
    const someone = flat.rows.find(r => r.from_addr && r.from_addr.includes("@"));
    const cs = await J("/api/contacts?account=test-one-lab&q=" + encodeURIComponent(someone.from_addr.slice(0, 4)));
    check(Array.isArray(cs.contacts), "address suggestions answer");
    const dr = await J("/api/drafts/save", { account: "test-one-lab", kind: "new", to: "x@example.org", subject: "Draft one", html: "<p>Hello <b>there</b><script>alert(1)</script></p>", attachments: [{ name: "a.txt", type: "text/plain", b64: Buffer.from("abc").toString("base64") }] });
    const got = await J("/api/draft?id=" + dr.id);
    check(got.subject === "Draft one" && got.files.length === 1 && got.files[0].b64 && !/script/i.test(got.html), "a draft is saved with its attachment and unsafe html is removed");
    await J("/api/drafts/save", { id: dr.id, account: "test-one-lab", kind: "new", to: "y@example.org", subject: "Draft one b", body: "text" });   // no attachments key: they are kept
    const got2 = await J("/api/draft?id=" + dr.id);
    check(got2.to === "y@example.org" && got2.files.length === 1, "saving again without attachments keeps the stored ones");
    const del = await (await g.fetch("/api/drafts/" + dr.id, { method: "DELETE" })).json();
    check(del.ok && !(await J("/api/drafts")).drafts.some(d => d.id === dr.id), "a draft can be deleted");
    const bad1 = await J("/api/compose", { account: "test-one-lab", to: "not an address", send: false });
    check(/not a valid address/.test(bad1.error || ""), "a bad address is refused");
    const pv = await J("/api/testlab/preview?i=3");
    check(!!pv.subject && typeof pv.text === "string" && pv.text.length > 0, "the fake Betterbird window can show a message (headers and text)");
    await J("/api/settings", { menu: { placement: { rules: "off", archive: "bar" }, order: ["tools", "inbox"], hidden_cats: ["Shopping", "Work > Email"] } });
    const ms = (await J("/api/state")).settings.menu;
    check(ms.placement.rules === "off" && ms.placement.archive === "bar" && ms.order[0] === "tools" && ms.hidden_cats.length === 2, "the menu choices are saved");
    await J("/api/settings", { menu: { placement: { rules: "bar", archive: "more" }, order: [], hidden_cats: [] } });
    const bad2 = await J("/api/compose", { account: "test-one-lab", to: "", send: true, subject: "x" });
    check(/at least one recipient/i.test(bad2.error || ""), "sending with nobody to send to is refused");
    const bad3 = await J("/api/compose", { account: "test-one-lab", to: "a@b.org", attachments: [{ name: "big", b64: "!!!" }] });
    check(/could not be read/.test(bad3.error || ""), "an unreadable attachment is refused");
  } else {
    const before = (await total("test-one-lab")) + (await total("test-two-lab"));
    await send({ cmd: "start", token: cfg.token, size: 300, reset: false, version: "ci" });
    await sleep(7000);
    const after = (await total("test-one-lab")) + (await total("test-two-lab"));
    check(after === before + 4, `4 emails that arrived while Betterbird was closed were caught up at start (${before} -> ${after})`);
    await send({ cmd: "allowSend", value: true });
    const rows = (await J("/api/messages?account=test-one-lab&limit=1")).rows;
    // Send now stops at "review": the app shows Betterbird's own message, and nothing is sent until you answer.
    const waitFor = async (id, want) => { let st = {}; for (let i = 0; i < 25 && !want.includes(st.state); i++) { await sleep(1000); st = await J("/api/reply/status?id=" + id); } return st; };
    const r = await J("/api/reply", { id: rows[0].id, kind: "reply", body: "Thanks, got it.", send: true });
    let rs = await waitFor(r.id, ["review", "done", "failed"]);
    check(rs.state === "review" && rs.preview && !rs.preview.blocked && rs.preview.to.length === 1 && /Thanks, got it/.test(rs.preview.html + rs.preview.text), "Send now stops with Betterbird's own message for you to confirm" + (rs.preview ? "" : " " + JSON.stringify(rs)));
    await sleep(2500);
    check(state().sent.length === 0, "nothing is sent before you confirm");
    const twice = await J("/api/reply/decide", { id: r.id, action: "send" }), again = await J("/api/reply/decide", { id: r.id, action: "send" });
    check(twice.ok && /already answered/i.test(again.error || ""), "your answer counts once");
    rs = await waitFor(r.id, ["done", "failed"]);
    check(rs.state === "done", `reply went through the add-on (${rs.state}: ${rs.message})`);
    check(state().sent.length === 1, "the reply was recorded in the fake Sent folder");
    check((rs.events || []).some(e => /^Recipients checked/.test(e.step)), "the add-on checked the recipients before sending");
    // a brand new message with Cc and an attachment
    const sentBefore = state().sent.length;
    const nr = await J("/api/compose", { account: "test-one-lab", from: "test.one@lab.example", to: "Bob Example <bob@example.org>, carol@example.org", cc: "dan@example.org", bcc: "erin@example.org",
      subject: "Hello from the lab", body: "Hi there", html: "<p>Hi <b>there</b></p>", send: true, attachments: [{ name: "note.txt", type: "text/plain", b64: Buffer.from("hello attachment").toString("base64") }] });
    let ns = await waitFor(nr.id, ["review", "done", "failed"]);
    check(ns.state === "review" && ns.preview.attachments.length === 1 && ns.preview.cc.join() === "dan@example.org", "the confirmation shows Betterbird's recipients and attachment");
    await J("/api/reply/decide", { id: nr.id, action: "send" });
    ns = await waitFor(nr.id, ["done", "failed"]);
    check(ns.state === "done", `a new message went through the add-on (${ns.state}: ${ns.message})`);
    const last = state().sent[state().sent.length - 1] || {};
    check(state().sent.length === sentBefore + 1 && last.subject === "Hello from the lab" && last.from === "test.one@lab.example", "it was sent from the chosen address with the subject");
    check(/bob@example.org/.test(last.to) && /carol@example.org/.test(last.to) && /dan@example.org/.test(last.cc) && /erin@example.org/.test(last.bcc), "To, Cc and Bcc arrived as typed");
    check(last.files && last.files.length === 1 && last.files[0].name === "note.txt" && last.files[0].size === 16, "the attachment arrived with its name and size");
    // Cancel: Betterbird's prepared message is closed and nothing is sent
    const sentNow = state().sent.length;
    const cr = await J("/api/compose", { account: "test-one-lab", to: "zed@example.org", subject: "Do not send", body: "x", send: true });
    let cs = await waitFor(cr.id, ["review", "done", "failed"]);
    await J("/api/reply/decide", { id: cr.id, action: "cancel" });
    cs = await waitFor(cr.id, ["done", "failed"]);
    await sleep(1500);
    check(cs.state === "done" && /Cancelled/.test(cs.message) && state().sent.length === sentNow, `cancel sends nothing (${cs.state}: ${cs.message})`);
    const c = await J("/api/testlab/clear", {});
    check(c.removed.length === 2, "clean-up removed both fake profiles");
  }
  if (fails.length) console.log("--- add-on log (last 40)\n" + lines().slice(-40).join("\n"));
  console.log(fails.length ? `${fails.length} FAILED` : "phase " + phase + ": all checks passed");
  process.exit(fails.length ? 1 : 0);
})().catch(e => { console.error("ERROR", e); process.exit(1); });
