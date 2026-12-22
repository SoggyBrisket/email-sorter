const $ = id => document.getElementById(id), out = $("out");
const show = (t, err) => { out.textContent = t; out.className = err ? "err" : ""; };
async function load() {
  const { token, status } = await messenger.storage.local.get(["token", "status"]);
  $("token").value = token || "";
  if (status) show(`${status.text} (${new Date(status.at).toLocaleString()})`, status.error);
}
$("save").onclick = async () => { await messenger.storage.local.set({ token: $("token").value.trim() }); show("Saved."); };
$("test").onclick = async () => {
  await messenger.storage.local.set({ token: $("token").value.trim() });
  const r = await messenger.runtime.sendMessage("test");
  show(r.ok ? `Paired with the app at ${r.base}. Requests are signed; the code was not sent.` : r.error, !r.ok);
};
$("sync").onclick = async () => { show("Syncing…"); const r = await messenger.runtime.sendMessage("sync-now"); await load(); if (r && r.error) show(r.error, true); };
load();
