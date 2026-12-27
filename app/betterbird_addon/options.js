const $ = id => document.getElementById(id), out = $("out");
const show = (t, err) => { out.textContent = t; out.className = err ? "err" : ""; };
async function load() {
  const { token, status, trustCert } = await messenger.storage.local.get(["token", "status", "trustCert"]);
  $("trust").checked = trustCert !== false;
  $("token").value = token || "";
  if (status) show(`${status.text} (${new Date(status.at).toLocaleString()})`, status.error);
}
async function ask() {   // the app's certificate waits for a yes (only with "without asking" off)
  const { certAsk, trustCert } = await messenger.storage.local.get(["certAsk", "trustCert"]);
  $("ask").hidden = !certAsk || trustCert !== false;
  if (certAsk) { $("askport").textContent = certAsk.port; $("askfp").textContent = certAsk.fp.replace(/(..)(?=.)/g, "$1:").toUpperCase(); $("yes").dataset.fp = certAsk.fp; }
}
$("trust").onchange = async () => { await messenger.runtime.sendMessage({ trust: $("trust").checked }); await ask(); show($("trust").checked ? "The app's certificate is accepted without asking." : "You will be asked about the app's certificate."); };
$("yes").onclick = async () => { const r = await messenger.runtime.sendMessage({ cert: $("yes").dataset.fp }); $("ask").hidden = true; show(r.ok ? "Accepted." : r.error, !r.ok); };
$("no").onclick = () => { $("ask").hidden = true; show("Not accepted. Nothing syncs until you accept it: press Test connection to see it again."); };
messenger.storage.onChanged.addListener(c => { if (c.certAsk) ask(); });
async function test() {
  show("Testing…");
  await messenger.storage.local.set({ token: $("token").value.trim() });
  const r = await messenger.runtime.sendMessage("test");
  await ask(); await state();
  show(r.ok ? `Linked with the app at ${r.base}. The connection is encrypted (HTTPS) and signed.` : r.error, !r.ok);
}
$("save").onclick = $("test").onclick = test;

// The link, always up to date while this page is open.
let ended = null;
async function state() {
  const s = await messenger.runtime.sendMessage("link-state").catch(() => null); if (!s) return;
  const l = s.linking, open = !!(l && l.digits && !l.end);
  $("state").className = s.why ? "" : "ok";
  $("state").textContent = s.why ? "Not linked. " + s.why : "✓ Linked with Email Sorter.";
  $("link").textContent = s.why ? "Link with Email Sorter" : "Link again";
  $("link").disabled = open; $("digits").hidden = !open;
  if (open) $("num").textContent = l.digits.replace(/(...)/, "$1 ");
  if (l && l.end && ended === false) { ended = true; show(l.end, !l.ok); if (l.ok) $("token").value = (await messenger.storage.local.get("token")).token || ""; }
}
$("link").onclick = async () => { ended = false; show(""); $("link").disabled = true; await messenger.runtime.sendMessage("link"); await ask(); await state(); };
$("stop").onclick = async () => { await messenger.runtime.sendMessage("link-stop"); await state(); };
setInterval(state, 1000);
$("sync").onclick = async () => { show("Syncing…"); const r = await messenger.runtime.sendMessage("sync-now"); await load(); if (r && r.error) show(r.error, true); };
load();
ask();
state();
