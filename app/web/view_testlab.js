/* Tools > Test lab (test edition only).
   The fake Betterbird itself is its own window (testlab.html), so it can sit next to this one. This page opens it and has the clean-up
   and the fake Proton / Gmail mail folders. Everything is made up. Nothing is sent to anyone; "sending" a reply only lands in a fake Sent folder. */
window.toolTestlab = async function (page) {
  const btn = (label, fn, cls) => h('button', { class: cls || '', onclick: guard(fn) }, label);
  page.append(
    h('div', { class: 'card col' }, h('h3', {}, 'Test edition'),
      h('div', { class: 'lead', style: 'margin:0' }, 'These tools are only in the test edition, so you can try the app on a virtual machine without any real email. Everything here is made up.')),
    h('div', { class: 'card col' }, h('h3', {}, 'Fake Betterbird'),
      h('div', { class: 'lead', style: 'margin:0' }, 'A second program that looks and acts like Betterbird: folders, a message list, a reading pane, Write / Reply / Forward windows and the Email Sorter add-on button. It runs the real Betterbird add-on, unchanged, against a made-up mailbox with two accounts. It opens in its own window so you can put it beside this one, send replies from here and watch them arrive there.'),
      h('div', { class: 'row' }, btn('Open the fake Betterbird window', openFakeBetterbird, 'primary')),
      h('div', { class: 'small muted' }, 'The window has a test panel at the bottom: make new mail arrive, close and reopen Betterbird, sync, and read the add-on log. Try a reply: open a message from the profile "test.one@lab.example" in Mail, press Reply, then press Send in this app and in the fake Write window. Sending needs Settings > Writing mail > allow sending here, and the option in the fake window\'s test panel.')),
    h('div', { class: 'card col' }, h('h3', {}, 'Clean up'),
      h('div', { class: 'lead', style: 'margin:0' }, 'Removes the two fake Betterbird profiles, their emails and the stored copies from this app. Your other profiles are not touched.'),
      h('div', {}, btn('Remove fake Betterbird mail from the app', async () => confirmModal('Remove the fake Betterbird mail?', ['This deletes the profiles for test.one@lab.example and test.two@lab.example and everything in them.'], 'Real profiles are not touched.', async () => { const r = await api('testlab/clear', { body: {} }); await refresh(false); toast(r.removed.length ? 'Removed ' + r.removed.join(', ') : 'Nothing to remove'); }, 'Remove')))),
    h('div', { class: 'card col' }, h('h3', {}, 'Fake mail folders (Proton and Gmail exports)'),
      h('div', { class: 'lead', style: 'margin:0' }, 'Creates about 16,000 made-up Proton emails (plus about 11,000 across two Gmail accounts) in data/demo and points the Proton and Gmail profiles at them. Replaces your current folder settings.'),
      h('div', {}, h('button', { onclick: () => modal('Use demo data?', 'Your Proton and Gmail folder settings will point at fake mail. Your real exports are not touched.', [{ label: 'Cancel' }, { label: 'Create demo data', cls: 'primary', run: async () => { await api('demo', { body: {} }); await refresh(false); toast('Demo data ready. Use Quick run on the Proton and Gmail tabs.'); } }]) }, 'Create demo data'))));
  };
