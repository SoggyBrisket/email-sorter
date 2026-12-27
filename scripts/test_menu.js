/* The menu: a menu nobody changed gets the Advanced tab, a menu the user arranged stays as it was after an update.
   Runs NAV and menuPlace() from app/web/app.js as they are.   node scripts/test_menu.js */
const fs = require('fs'), path = require('path'), assert = require('assert');
const src = fs.readFileSync(path.join(__dirname, '../app/web/app.js'), 'utf8').replace(/\r\n/g, '\n');
const pick = re => { const m = re.exec(src); assert(m, re + ' is in app.js'); return m[0]; };
const { NAV, menuPlace } = new Function(pick(/\nconst FOLDER_NAV = .*\n/) + pick(/\nconst NAV = \[\n[\s\S]*?\n\];\n/) + pick(/\nfunction menuPlace\([\s\S]*?\n\}\n/) + 'return { NAV, menuPlace };')();
const places = menu => Object.fromEntries(NAV.map(it => [it.id, menuPlace(menu, it, NAV)]));
const list = (menu, where) => NAV.filter(it => menuPlace(menu, it, NAV) === where).map(it => it.id);

const DEEP = ['unsorted', 'linked', 'addresses', 'profiles', 'rules', 'reports', 'links', 'tools'];
const OLD = { inbox: 'bar', archive: 'more', sent: 'bar', drafts: 'bar', spam: 'more', trash: 'more', all: 'more', urgent: 'side', unsorted: 'more', linked: 'more',
  categories: 'side', addresses: 'more', calendar: 'bar', profiles: 'more', rules: 'bar', reports: 'bar', links: 'more', tools: 'bar' };   // the standard menu up to 2026.12.26.1
const fresh = { placement: {}, order: [], hidden_cats: [] };

// never changed: the new standard menu
assert.deepStrictEqual(list(fresh, 'bar'), ['inbox', 'sent', 'drafts', 'calendar']);
assert.deepStrictEqual(list(fresh, 'more'), ['archive', 'spam', 'trash', 'all']);
assert.deepStrictEqual(list(fresh, 'advanced'), DEEP);
assert.deepStrictEqual(places(undefined), places(fresh));
assert.deepStrictEqual(places({ ...fresh, hidden_cats: ['Shopping'] }), places(fresh), 'choosing categories is not arranging the menu');
const { calendar, ...reset } = OLD;   // "Back to the standard menu" used to write every place out, before there was a calendar
assert.deepStrictEqual(places({ ...fresh, placement: reset }), places(fresh), 'the old standard menu, written out, is still the standard menu');

// arranged before the update: nothing moves
assert.deepStrictEqual(places({ ...fresh, placement: { ...reset, rules: 'off' } }), { ...OLD, rules: 'off' });
assert.deepStrictEqual(places({ ...fresh, placement: { profiles: 'bar' } }), { ...OLD, profiles: 'bar' }, 'items it does not name keep their old place');
assert.deepStrictEqual(places({ ...fresh, order: ['tools', 'inbox'] }), OLD, 'only reordered');
assert.deepStrictEqual(places({ ...fresh, placement: { urgent: 'off' } }), { ...OLD, urgent: 'off' });

// saved by this version: exactly what it says, also when that is the old standard menu
assert.deepStrictEqual(places({ ...fresh, layout: 2, placement: OLD }), OLD);
assert.deepStrictEqual(places({ ...fresh, layout: 2, placement: { ...places(fresh), rules: 'bar' } }), { ...places(fresh), rules: 'bar' });
assert.strictEqual(places({ ...fresh, layout: 2, placement: { rules: 'nonsense' } }).rules, 'advanced', 'an unknown place falls back');
console.log('Menu: all checks passed.');
