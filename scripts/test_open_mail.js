/* Clicking through mail quickly: the newest click wins, the ones clicked past are not loaded, and a late answer never replaces a newer message.
   Runs newestOnly() from app/web/app.js as it is.   node scripts/test_open_mail.js */
const fs = require('fs'), path = require('path'), assert = require('assert');
const src = fs.readFileSync(path.join(__dirname, '../app/web/app.js'), 'utf8').replace(/\r\n/g, '\n');
const code = /\nfunction newestOnly\(\) \{\n[\s\S]*?\n\}\n/.exec(src);
assert(code, 'newestOnly() is in app.js');
const toasts = [];
const newestOnly = new Function('toast', code[0] + 'return newestOnly;')(m => toasts.push(m));
const tick = () => new Promise(r => setImmediate(r));

(async () => {
  const setup = () => {
    const open = newestOnly(), asked = [], shown = [], answer = {};
    return { asked, shown, answer, click: id => open(() => { asked.push(id); return new Promise((ok, no) => { answer[id] = { ok: () => ok(id), no: () => no(new Error('failed ' + id)) }; }); }, x => shown.push(x)) };
  };
  let t = setup();
  t.click(1); assert.deepStrictEqual(t.asked, [1], 'a single click loads at once');
  t.answer[1].ok(); await tick(); assert.deepStrictEqual(t.shown, [1]);

  t = setup();
  for (let i = 1; i <= 40; i++) t.click(i);
  assert.deepStrictEqual(t.asked, [1, 2], 'at most two load at once');
  t.answer[1].ok(); await tick();
  assert.deepStrictEqual(t.asked, [1, 2, 40], 'only the last click waits');
  t.answer[40].ok(); await tick(); t.answer[2].ok(); await tick();
  assert.deepStrictEqual(t.shown, [40], 'an older answer that comes late is dropped');

  t = setup();
  t.click(1); t.click(2); t.click(3);
  t.answer[1].no(); await tick();
  assert.deepStrictEqual(toasts, [], 'a message clicked past fails silently');
  t.answer[3].no(); await tick(); t.answer[2].ok(); await tick();
  assert.deepStrictEqual(toasts, ['failed 3'], 'the selected one says why it did not open');
  t.click(4); t.answer[4].ok(); await tick();
  assert.deepStrictEqual(t.shown, [4], 'it works again after a failure');
  console.log('Opening mail: all checks passed.');
})().catch(e => { console.error(e); process.exit(1); });
