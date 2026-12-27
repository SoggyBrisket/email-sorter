/* Changes in the mailbox that you asked for in the app: mark as read, archive, move to a folder, move to Trash, and undo of those.
   The app only sends them when you switched that on there (Settings > Betterbird). The app's half is changes.py, which explains the steps:
   claim -> plan (where is each email now? the app stores it) -> act on what the app says go to -> look again -> result.
   Nothing here deletes: the add-on has no permission to, and there is no such order. After an interruption it only looks; it never tries again. */
const CHANGES = (() => {
  const CHUNK = 20, MOVE_LIMIT = 150000;
  const typeOf = f => (f.type || "").toLowerCase(), pathOf = f => f.path || f.name || "";
  const place = f => ({ a: f.accountId, p: pathOf(f), t: typeOf(f) });
  const at = (f, w) => !!w && f.accountId === w.a && pathOf(f) === w.p;
  // Gmail shows one email in several folders (All Mail, Important). Those are views of it, not other copies.
  const gmailView = f => /^\/?\[(Gmail|Google Mail)\]\//i.test(pathOf(f)) && !["inbox", "sent", "drafts", "junk", "trash"].includes(typeOf(f));
  const real = f => !["templates", "outbox"].includes(typeOf(f)) && !f.isVirtual && !f.isUnified && !f.isTag && !f.isRoot;

  async function search(folder, mid) {   // this email in this folder
    const out = [];
    let page = await messenger.messages.query({ folder, headerMessageId: mid });
    while (true) {
      out.push(...page.messages.filter(m => m.headerMessageId === mid));
      if (!page.id) return out;
      page = await messenger.messages.continueList(page.id);
    }
  }
  const hits = (folder, mid) => search(folder, mid).catch(() => []);   // when looking through many folders: one that cannot be searched is passed over
  // The folders of the profile's own account(s) first, then every other folder (Betterbird can be set to archive into another account).
  async function world(addresses) {
    const mine = [], others = [], want = new Set((addresses || []).map(a => a.toLowerCase()));
    for (const a of await messenger.accounts.list(true)) {
      const own = (a.identities || []).some(i => want.has((i.email || "").toLowerCase()));
      (own ? mine : others).push(...(await foldersOf(a)).filter(real));
    }
    return { mine, others, all: mine.concat(others) };
  }
  const inArchive = (w, f) => typeOf(f) === "archives" || w.all.some(x => typeOf(x) === "archives" && x.accountId === f.accountId && pathOf(f).startsWith(pathOf(x) + "/"));

  // The one email meant. In doubt it is left alone: an email that sits in several folders is only changed where the app last saw it.
  async function find(w, item) {
    const known = item.at ? w.all.filter(f => at(f, item.at)) : w.mine.filter(f => item.path && pathOf(f) === item.path);
    for (const f of known) { const m = await hits(f, item.mid); if (m.length) return { f, m: m[0] }; }
    const found = [];
    for (const f of w.mine) if (!known.includes(f)) { const m = await hits(f, item.mid); if (m.length) found.push({ f, m: m[0] }); }
    const inbox = item.inbox && found.find(x => typeOf(x.f) === "inbox"); if (inbox) return inbox;
    const main = found.filter(x => !gmailView(x.f)), pick = main.length ? main : found;
    if (pick.length === 1) return pick[0];
    throw new Error(pick.length ? "This email is in several folders in Betterbird now, so it was left alone. Change it there." : "This email is no longer in Betterbird. It may have been deleted for good or moved to another program.");
  }
  // Undo: where the change put it. If it was moved again since (by you, a filter or another device), it stays where it is.
  async function findMoved(w, item) {
    for (let i = 0; ; i++) {   // a mail server can need a few seconds before a moved email shows up in its new folder
      if (item.at && item.at.p) { const f = w.all.find(x => at(x, item.at)), m = f ? await hits(f, item.mid) : []; if (m.length) return { f, m: m[0] }; }
      else { const x = await archived(w, item.mid, item.home); if (x) return x; }
      if (i >= 5) break;
      await sleep(1500);
    }
    const home = w.all.find(x => at(x, item.home)), back = home ? await hits(home, item.mid) : [];
    if (back.length) return { f: home, m: back[0] };   // put back already, in Betterbird
    throw new Error("This email is no longer where it was put" + (item.at && item.at.p ? ` (${item.at.p.replace(/^\//, "")})` : "") + ". Open that folder in Betterbird once and press Undo again. If it is not there, Trash was emptied or the email was moved again.");
  }
  async function archived(w, mid, from) {   // where Betterbird's own Archive put it (that depends on your Betterbird settings)
    for (const group of [w.mine.filter(f => inArchive(w, f)), w.others.filter(f => inArchive(w, f)), w.mine.filter(gmailView)])
      for (const f of group) { if (at(f, from)) continue; const m = await hits(f, mid); if (m.length) return { f, m: m[0] }; }
    return null;
  }

  function goal(w, order, item, f) {   // the folder it goes to; null for Archive, which Betterbird chooses itself
    if (order.do === "archive") return null;
    const own = w.all.filter(x => x.accountId === f.accountId);
    const to = order.do === "trash" ? own.find(x => typeOf(x) === "trash") : w.all.find(x => at(x, order.do === "back" ? item.home : order.target));
    if (!to) throw new Error(order.do === "trash" ? "This account has no Trash folder in Betterbird, so nothing was changed." : "The folder " + String((order.do === "back" ? item.home : order.target || {}).p).replace(/^\//, "") + " no longer exists in Betterbird, so nothing was changed.");
    return to;
  }

  async function look(w, order, item, from, to) {   // where the email is now
    const home = w.all.find(f => at(f, from)), here = home ? await search(home, item.mid) : [];   // if it cannot be searched, that is not "gone"
    let there = null;
    if (order.do === "archive") { const x = await archived(w, item.mid, from); if (x && !(here.length && gmailView(x.f))) there = place(x.f); }
    else if (to && !["read", "unread"].includes(order.do)) { const f = w.all.find(x => at(x, to)); if (f && (await search(f, item.mid)).length) there = place(f); }
    return { here: here.length > 0, there, read: here.length ? here[0].read === true : null };
  }

  const inTime = p => { let t; return Promise.race([p, new Promise((_, no) => { t = setTimeout(() => no(Object.assign(new Error("slow"), { slow: true })), MOVE_LIMIT); })]).finally(() => clearTimeout(t)); };

  async function act(order, list) {   // -> error text per email, or slow: Betterbird is still busy with it
    if (order.do === "read" || order.do === "unread") {
      for (const x of list) try { await messenger.messages.update(x.m.id, { read: order.do === "read" }); } catch (e) { x.err = e.message || String(e); }
      return;
    }
    const groups = new Map();
    for (const x of list) { const k = x.f.accountId + "|" + pathOf(x.f) + "|" + (x.to ? x.to.accountId + "|" + pathOf(x.to) : ""); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(x); }
    for (const g of groups.values()) {
      const ids = g.map(x => x.m.id);
      try { await inTime(order.do === "archive" ? messenger.messages.archive(ids) : messenger.messages.move(ids, g[0].to)); }
      catch (e) { for (const x of g) if (e.slow) x.slow = true; else x.err = "Betterbird could not do this: " + (e.message || e); }
    }
  }

  async function report(call, path, body) {   // the answer matters: without it the app can only say that it does not know
    for (let i = 0; ; i++) try { return await call(path, body); } catch (e) { if (i >= 4) throw e; await sleep(1500); }
  }

  async function run(call, id) {
    const order = await call("/api/ingest/mailbox-claim", { id });
    if (!order.ok) return;
    const w = await world(order.addresses);
    for (let n = 0; n < order.items.length; n += CHUNK) {
      const list = [], plan = [];
      for (const item of order.items.slice(n, n + CHUNK)) {
        try {
          const { f, m } = order.do === "back" ? await findMoved(w, item) : await find(w, item), reading = order.do === "read" || order.do === "unread";
          const to = reading ? null : goal(w, order, item, f);
          const same = reading ? m.read === (order.do === "read") : to ? at(f, place(to)) : inArchive(w, f);
          list.push({ i: item.i, item, f, m, to });
          plan.push({ i: item.i, from: place(f), to: to ? place(to) : same && !reading ? place(f) : null, read: m.read === true, same });
        } catch (e) { plan.push({ i: item.i, err: e.message || String(e) }); }
      }
      const yes = await report(call, "/api/ingest/mailbox-plan", { id, items: plan });
      if (!yes.ok) return;   // the app took it back, or too much time passed: nothing is done
      const go = list.filter(x => yes.go.includes(x.i));
      if (!go.length) continue;
      await act(order, go);
      const items = [], now = order.do === "archive" ? await world(order.addresses) : w;   // Archive can have made a new folder
      for (const x of go) if (!x.slow) try { items.push({ i: x.i, ...(await look(now, order, x.item, place(x.f), x.to && place(x.to))), acted: true, err: x.err }); } catch (e) { /* not known: the app asks again later */ }
      if (items.length) await report(call, "/api/ingest/mailbox-result", { id, items });
      if (go.some(x => x.slow)) return;
    }
  }

  async function check(call, id) {   // after an interruption: only look
    const order = await call("/api/ingest/mailbox-claim", { id, look: true });
    if (!order.ok) return;
    const w = await world(order.addresses);
    for (let n = 0; n < order.items.length; n += CHUNK) {
      const items = [];
      for (const x of order.items.slice(n, n + CHUNK)) try { items.push({ i: x.i, ...(await look(w, order, x, x.from, x.to)) }); } catch (e) { /* still not known */ }
      await report(call, "/api/ingest/mailbox-result", { id, items });
    }
  }

  async function folders(call) {
    const accounts = [];
    for (const a of await messenger.accounts.list(true)) accounts.push({ identities: (a.identities || []).map(i => i.email).filter(Boolean), folders: (await foldersOf(a)).filter(f => real(f) && !gmailView(f)).map(place) });
    await call("/api/ingest/mailbox-folders", { accounts });
  }

  let queue = Promise.resolve(); const busy = new Set();   // one after the other, without holding up the connection to the app or the sending
  function process(call, m) {
    if (!m) return queue;
    if (m.folders) folders(call).catch(() => {});
    for (const c of m.changes || []) {
      if (!c || !c.id || busy.has(c.id)) continue;
      busy.add(c.id);
      queue = queue.then(() => (c.look ? check : run)(call, c.id)).catch(() => {}).then(() => { busy.delete(c.id); });
    }
    return queue;
  }
  return { process, CAP: "mailbox-v1" };
})();
