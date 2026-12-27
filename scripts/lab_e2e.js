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
    const bad1 = await J("/api/send", { confirmed: true, from: "test.one@lab.example", to: "not an address" });
    check(/is not an address/.test(bad1.error || ""), "a bad address is refused");
    const pv = await J("/api/testlab/preview?i=3");
    check(!!pv.subject && typeof pv.text === "string" && pv.text.length > 0, "the fake Betterbird window can show a message (headers and text)");
    await J("/api/settings", { menu: { placement: { rules: "off", archive: "bar" }, order: ["tools", "inbox"], hidden_cats: ["Shopping", "Work > Email"] } });
    const ms = (await J("/api/state")).settings.menu;
    check(ms.placement.rules === "off" && ms.placement.archive === "bar" && ms.order[0] === "tools" && ms.hidden_cats.length === 2, "the menu choices are saved");
    await J("/api/settings", { menu: { placement: { rules: "bar", archive: "more" }, order: [], hidden_cats: [] } });
    const bad3 = await J("/api/send", { confirmed: true, from: "test.one@lab.example", to: "a@b.org", attachments: [{ name: "big", b64: "!!!" }] });
    check(/could not be read/.test(bad3.error || ""), "an unreadable attachment is refused");
  } else {
    const before = (await total("test-one-lab")) + (await total("test-two-lab"));
    await send({ cmd: "start", token: cfg.token, size: 300, reset: false, version: "ci" });
    await sleep(7000);
    const after = (await total("test-one-lab")) + (await total("test-two-lab"));
    check(after === before + 4, `4 emails that arrived while Betterbird was closed were caught up at start (${before} -> ${after})`);
    const rows = (await J("/api/messages?account=test-one-lab&limit=1")).rows;
    const go = async o => { const r = await J("/api/send", { confirmed: true, from: "test.one@lab.example", ...o }); if (!r.id) return r; let st = {}; for (let i = 0; i < 40 && !["done", "failed", "unknown"].includes(st.state); i++) { await sleep(500); st = await J("/api/send/status?id=" + r.id); } return st; };
    check(((await J("/api/state")).betterbird.identities || []).some(x => x.email === "test.one@lab.example"), "the app knows which addresses Betterbird can send from");
    const no = await J("/api/send", { from: "test.one@lab.example", to: "bob@example.org", subject: "x", html: "x" });
    check(/confirmation is missing/.test(no.error || "") && state().sent.length === 0, "nothing is sent without the confirmation");
    const who = await go({ from: "thief@evil.example", to: "bob@example.org" });
    check(/no sender address/.test(who.error || "") && state().sent.length === 0, "an address Betterbird does not have cannot send");
    // a new message with Cc, Bcc, formatting and an attachment, from a saved draft
    const dr = await J("/api/drafts/save", { account: "test-one-lab", kind: "new", to: "bob@example.org", subject: "Hello from the lab", html: "<p>Hi</p>" });
    const ns = await go({ kind: "new", to: [{ addr: "bob@example.org", name: "Bob Example" }, { addr: "carol@example.org" }], cc: "dan@example.org", bcc: "erin@example.org", draft: dr.id,
      subject: "Hello from the lab ä", html: "<p>Hi <b>there</b></p><script>x()</script>", attachments: [{ name: "note.txt", type: "text/plain", b64: Buffer.from("hello attachment").toString("base64") }] });
    const last = state().sent[state().sent.length - 1] || {};
    check(ns.state === "done" && state().sent.length === 1, `a new message is sent (${ns.state}: ${ns.message})`);
    check(last.from === "test.one@lab.example" && last.to === "bob@example.org, carol@example.org" && last.cc === "dan@example.org" && last.bcc === "erin@example.org" && last.subject === "Hello from the lab ä", "from the chosen address, to exactly those people");
    check(/<b>there<\/b>/.test(last.raw) && !/x\(\)/.test(last.raw) && last.raw.includes(Buffer.from("hello attachment").toString("base64")), "with the formatting and the attachment, without scripts");
    check(!(await J("/api/drafts")).drafts.some(d => d.id === dr.id), "its draft is gone");
    // a reply
    const w = await J("/api/write/start?kind=reply&id=" + rows[0].id);
    check(w.from === "test.one@lab.example" && w.to.length === 1 && /^Re: /.test(w.subject) && /blockquote/.test(w.quote), "a reply starts with the sender, the subject and the original quoted");
    const rs = await go({ kind: "reply", ref_id: rows[0].id, to: w.to, subject: w.subject, html: "<p>Thanks, got it.</p>" + w.quote });
    const re = state().sent[1] || {};
    check(rs.state === "done" && re.to === w.to[0].addr && /^In-Reply-To: </m.test(re.raw) && /^References: </m.test(re.raw), "a reply goes to the sender, in the same conversation");
    const rf = await go({ to: "x@refused.example", subject: "no" });
    check(rf.state === "failed" && /No such mailbox/.test(rf.message) && state().sent.length === 2, "a refused message is reported as not sent, with the reason");
    await sleep(4000);
    const back = (await J("/api/messages?account=test-one-lab&folder=sent&limit=10")).rows;
    check(back.some(x => x.subject === "Hello from the lab ä"), "the sent message comes back into the app's Sent");
    // changes in the mailbox: the real add-on and the real app, on the made-up mailbox
    const settled = async r => { let s = r; for (let i = 0; r.id && i < 60; i++) { s = await J("/api/mailbox/status?id=" + r.id); if (!["queued", "claimed"].includes(s.state)) break; await sleep(200); } return s; };
    const change = async o => settled(await J("/api/mailbox/change", o)), undo = async id => settled(await J("/api/mailbox/undo", { id }));
    const inboxOf = async () => (await J("/api/messages?account=test-one-lab&folder=inbox&limit=50")).rows, n = name => state().counts[0].folders.find(f => f.name === name).n;
    const mail = await inboxOf(), had = [n("Inbox"), n("Trash"), n("Archives"), n("Receipts")], now = () => [n("Inbox"), n("Trash"), n("Archives"), n("Receipts")].map((x, i) => x - had[i]).join();
    check(/switched off/.test((await change({ action: "trash", ids: [mail[0].id], confirmed: true })).error || "") && now() === "0,0,0,0", "changes in the mailbox are refused while they are off");
    await J("/api/mailbox/option", { on: true, confirmed: true });
    const t = await change({ action: "trash", ids: [mail[0].id, mail[1].id], confirmed: true });
    check(t.state === "done" && now() === "-2,2,0,0" && !(await inboxOf()).some(x => x.id === mail[0].id), `delete moves to Trash in the mailbox and in the app (${t.state} ${t.message}, ${now()})`);
    const tu = await undo(t.id); check(tu.state === "done" && now() === "0,0,0,0" && (await inboxOf()).some(x => x.id === mail[0].id), `undo brings them back (${tu.state} ${tu.message})`);
    const ar = await change({ action: "archive", ids: [mail[2].id] }); check(ar.state === "done" && now() === "-1,0,1,0", `archive (${ar.state} ${ar.message})`);
    const fs2 = (await J("/api/mailbox/folders", { account: "test-one-lab" })).folders, mv = await change({ action: "move", ids: [mail[3].id], target: fs2.find(f => /Receipts/.test(f.p)) });
    check(mv.state === "done" && now() === "-2,0,1,1", `move to a folder (${mv.state} ${mv.message})`);
    await undo(ar.id); await undo(mv.id); check(now() === "0,0,0,0", "undo of both");
    const un = mail[4].unread, rd = await change({ action: un ? "read" : "unread", ids: [mail[4].id] }); check(rd.state === "done" && (await inboxOf()).find(x => x.id === mail[4].id).unread === (un ? 0 : 1), "mark as read or unread");
    // an invitation: answered, added to the calendar and then moved to Trash and back. The calendar and the answer stay as they are
    const im = await J("/api/testlab/new", { count: 1, invite: "new" });
    await send({ cmd: "arrive", messages: im.messages }); await sleep(5000);
    const inv = (await inboxOf()).find(x => !mail.some(y => y.id === x.id)) || {}, card = async () => ((await J("/api/invite?id=" + inv.id)).items || [])[0] || {};
    const c0 = await card(); check(c0.can_add && c0.can_answer && c0.me === "test.one@lab.example", "a new invitation can be added and answered, for the address that was invited");
    const ia = await go({ kind: "reply", ref_id: inv.id, to: [c0.organizer], subject: "Accepted", html: "<p>Yes</p>", answer: "accepted" }), isent = state().sent[state().sent.length - 1] || {};
    check(ia.state === "done" && isent.to === c0.organizer.addr && /text\/calendar/.test(isent.raw), `the answer goes to the organizer (${ia.state} ${ia.message || ia.error})`);
    await J("/api/invite/add", { id: inv.id, n: 0 });
    const it = await change({ action: "trash", ids: [inv.id], confirmed: true }), c1 = await card(), iu = await undo(it.id), c2 = await card();
    check([c1, c2].every(x => x.in_calendar && x.answer === "accepted") && it.state === "done" && iu.state === "done", `moving the invitation to Trash and back leaves the meeting and the answer alone (${it.state}, ${iu.state})`);
    await J("/api/mailbox/option", { on: false });
    const c = await J("/api/testlab/clear", {});
    check(c.removed.length === 2, "clean-up removed both fake profiles");
  }
  if (fails.length) console.log("--- add-on log (last 40)\n" + lines().slice(-40).join("\n"));
  console.log(fails.length ? `${fails.length} FAILED` : "phase " + phase + ": all checks passed");
  process.exit(fails.length ? 1 : 0);
})().catch(e => { console.error("ERROR", e); process.exit(1); });
