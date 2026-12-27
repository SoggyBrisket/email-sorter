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
$("save").onclick = async () => { await messenger.storage.local.set({ token: $("token").value.trim() }); show("Saved."); };
$("test").onclick = async () => {
  await messenger.storage.local.set({ token: $("token").value.trim() });
  const r = await messenger.runtime.sendMessage("test");
  await ask();
  show(r.ok ? `Paired with the app at ${r.base}. The connection is encrypted (HTTPS) and signed; the code was not sent.` : r.error, !r.ok);
};
$("sync").onclick = async () => { show("Syncing…"); const r = await messenger.runtime.sendMessage("sync-now"); await load(); if (r && r.error) show(r.error, true); };
load();
ask();
