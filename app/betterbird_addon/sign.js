/* Pairing and request signing for the Email Sorter app (see ingest.py for the protocol).
   The pairing code never leaves Betterbird: both sides prove they know it, then every request is signed with a
   session key and a rising counter, and every answer has to carry the app's own signature over the same counter. Without that check
   another program could take over the port after the app closes and be handed mail, or tell the add-on to send some.
   Integrity and identity only: the traffic stays on 127.0.0.1 and is not encrypted. */
const SIGN = (() => {
  const enc = new TextEncoder();
  const hex = buf => [...new Uint8Array(buf)].map(x => x.toString(16).padStart(2, "0")).join("");
  const hmac = async (secret, msg) => {
    const k = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
    return hex(await crypto.subtle.sign("HMAC", k, enc.encode(msg)));
  };
  const sha = async bytes => hex(await crypto.subtle.digest("SHA-256", bytes));
  const same = (a, b) => { if (a.length !== b.length) return false; let d = 0; for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i); return d === 0; };
  const sessions = new Map();   // base + code -> { sid, key, seq }

  async function post(base, path, obj) {
    const r = await fetch(base + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(obj) });
    let j = {}; try { j = await r.json(); } catch (e) {}
    return { status: r.status, body: j };
  }

  async function pair(base, code) {
    const cn = hex(crypto.getRandomValues(new Uint8Array(16)));
    const c = await post(base, "/api/ingest/challenge", { cn });
    if (c.status === 423) throw new Error("The app is locked. Open it and enter the PIN.");
    if (c.status === 429) throw new Error("The app is refusing pairing attempts for a moment. Try again shortly.");
    if (c.status !== 200 || !c.body.sn) throw new Error("The app did not accept the pairing request.");
    // the app must prove it knows the code before anything is sent to it
    if (!same(String(c.body.proof || ""), await hmac(code, `srv|${cn}|${c.body.sn}`)))
      throw new Error("Whatever is listening on this port does not know your pairing code, or the code is wrong. Nothing was sent.");
    const s = await post(base, "/api/ingest/session", { cn, sn: c.body.sn, proof: await hmac(code, `cli|${cn}|${c.body.sn}`) });
    if (s.status === 423) throw new Error("The app is locked. Open it and enter the PIN.");
    if (s.status !== 200) throw new Error("The app rejected the pairing code. Copy it again from Settings > Betterbird.");
    const sess = { sid: s.body.sid, key: await hmac(code, `sk|${cn}|${c.body.sn}`), seq: 0 };
    sessions.set(base + "|" + code, sess);
    return sess;
  }

  async function call(base, code, path, body, retried) {
    const sess = sessions.get(base + "|" + code) || await pair(base, code);
    const method = body === undefined ? "GET" : "POST";
    const payload = body === undefined ? "" : JSON.stringify(body);
    const bytes = enc.encode(payload);
    const seq = ++sess.seq;
    const sig = await hmac(sess.key, `${seq}|${method}|${path}|${await sha(bytes)}`);
    const res = await fetch(base + path, { method, body: method === "GET" ? undefined : bytes,
      headers: { "Content-Type": "application/json", "X-Sorter-Sid": sess.sid, "X-Sorter-Seq": String(seq), "X-Sorter-Sig": sig } });
    // These two are said before the app has looked at the signature, so they are not signed. Neither gives anything away: pairing
    // again starts with the other side proving that it knows the code.
    if (res.status === 423) throw new Error("The app is locked. Open it and enter the PIN.");
    if (res.status === 401) {
      sessions.delete(base + "|" + code);
      if (!retried) return call(base, code, path, body, true);
      throw new Error("The app rejected the signature. Check the pairing code in Settings > Betterbird.");
    }
    const answer = new Uint8Array(await res.arrayBuffer());
    if (!same(res.headers.get("X-Sorter-Res") || "", await hmac(sess.key, `res|${seq}|${res.status}|${await sha(answer)}`))) {
      sessions.delete(base + "|" + code);
      throw new Error("The answer did not prove that it came from your Email Sorter app, so it was not used. Update the app to the newest version (Settings > Update). If it is up to date, another program is using its port.");
    }
    if (!res.ok) throw new Error(`App error ${res.status}`);
    return JSON.parse(new TextDecoder().decode(answer));
  }
  return { call, pair, forget: () => sessions.clear() };
})();
