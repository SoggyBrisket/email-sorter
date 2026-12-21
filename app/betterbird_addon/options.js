const $ = id => document.getElementById(id), out = $("out");
const show = (t, err) => { out.textContent = t; out.className = err ? "err" : ""; };
async function load() {
  const { token, status, allowSend } = await messenger.storage.local.get(["token", "status", "allowSend"]);
  $("token").value = token || ""; $("allowSend").checked = !!allowSend;
  if (status) show(`${status.text} (${new Date(status.at).toLocaleString()})`, status.error);
}
$("save").onclick = async () => { await messenger.storage.local.set({ token: $("token").value.trim(), allowSend: $("allowSend").checked }); show("Saved."); };
$("allowSend").onchange = async () => { await messenger.storage.local.set({ allowSend: $("allowSend").checked }); show($("allowSend").checked ? "Sending from the app is allowed." : "Sending from the app is off."); };
$("test").onclick = async () => {
  await messenger.storage.local.set({ token: $("token").value.trim() });
  const r = await messenger.runtime.sendMessage("test");
  show(r.ok ? `Paired with the app at ${r.base}. Requests are signed; the code was not sent.` : r.error, !r.ok);
};
$("sync").onclick = async () => { show("Syncing…"); const r = await messenger.runtime.sendMessage("sync-now"); await load(); if (r && r.error) show(r.error, true); };
load();
