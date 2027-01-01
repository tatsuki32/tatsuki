// The master sheet's writer, with a made-up sheet whose clock is Los Angeles while the script runs elsewhere.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
const dir = new URL('..', import.meta.url), CODE = ['Code.js', 'Money.js', 'Secretary.js'].map(f => fs.readFileSync(new URL(f, dir), 'utf8')).join('\n');

function world(tabs) {
  const day = (d, z) => d.toLocaleDateString('sv', { timeZone: z });
  const sh = n => { const g = tabs[n]; return {
    getDataRange: () => ({ getValues: () => g.map(r => { const w = Math.max(...g.map(x => x.length)); return [...r, ...Array(w - r.length).fill('')]; }) }),
    getMaxRows: () => 1000, insertRowsAfter() {}, setFrozenRows() {},
    getRange: (r, c) => ({ setValue: v => { g[r - 1][c - 1] = v; }, setValues: vs => vs.forEach((row, i) => { g[r - 1 + i] = [...row]; }) }) }; };
  const book = { getSpreadsheetTimeZone: () => 'America/Los_Angeles', getSheetByName: n => (tabs[n] ? sh(n) : null), insertSheet: n => { tabs[n] = []; return sh(n); } };
  const ctx = vm.createContext({ SpreadsheetApp: { openById: () => book, getActiveSpreadsheet: () => book }, LockService: { getScriptLock: () => ({ waitLock() {}, releaseLock() {} }) },
    PropertiesService: { getScriptProperties: () => ({ getProperty: k => (k === 'DESK_KEY' ? 'secret' : '') }) },
    ContentService: { MimeType: { JSON: 1 }, createTextOutput: t => ({ setMimeType: () => JSON.parse(t) }) },
    Utilities: { formatDate: (d, z) => day(d, z), parseDate: s => new Date(s.replace(' ', 'T') + ':00-08:00') } });
  vm.runInContext(CODE, ctx);
  vm.runInContext('isDate = 1', ctx);
  return { tabs, post: b => ctx.doPost({ postData: { contents: JSON.stringify(b) } }) };
}
const up = (w, tab, rows, key = 'secret') => w.post({ key, op: 'upsert', tab, rows });

test('a wrong key or another tab writes nothing', () => {
  const w = world({ steps: [['日付', '歩数', 'メモ']], other: [['id']] });
  assert.equal(up(w, 'steps', [{ '日付': '2027-01-01', '歩数': 1 }], 'no').ok, false);
  assert.equal(up(w, 'other', [{ id: 'x' }]).ok, false);
  assert.equal(up(w, 'constructor', []).ok, false);
  assert.equal(w.tabs.steps.length, 1);
});
test('one row a day: the day is changed, a new day is added, his note stays', () => {
  const w = world({ steps: [['日付', '歩数', 'メモ'], ['2027-01-01', '100', 'mine']] });
  assert.deepEqual({ ...up(w, 'steps', [{ '日付': '2027-01-01', '歩数': 8000 }, { '日付': '2027-01-02', '歩数': 5 }]) }, { ok: true, added: 1, changed: 1 });
  assert.deepEqual(w.tabs.steps.slice(1).map(r => [...r]), [['2027-01-01', 8000, 'mine'], ['2027-01-02', 5, '']]);
});
test('a purchase lands on its own day on the sheet\'s clock, once, stamped, and words never become formulas', () => {
  const w = world({ outcome: [['日付', 'カテゴリ', '店名', 'id', 'saved_at', 'imported_at', 'deleted']] });
  const row = { id: 'ch-1', '日付': '2027-01-05', '店名': '=EVIL()', deleted: '' };
  up(w, 'outcome', [row]); up(w, 'outcome', [{ ...row, deleted: 'TRUE' }]);
  const [, r] = w.tabs.outcome;
  assert.equal(w.tabs.outcome.length, 2);
  assert.equal(r[0].toLocaleDateString('sv', { timeZone: 'America/Los_Angeles' }), '2027-01-05');
  assert.equal(r[2], "'=EVIL()");
  assert.ok(r[5]);
  assert.equal(r[6], 'TRUE');
});
test('the record tab is made the first time; the food tab starts under its four head rows', () => {
  const w = world({ meal_daily: [['', '項目', 'エネルギー(kcal)'], ['', '目標値', '1850'], ['', '種別', '未満'], ['日付', '完璧度(%)', 'エネルギー(kcal)']] });
  up(w, '記録', [{ id: 'a', '種類': '体温', '体温(℃)': 36.6 }]);
  assert.equal(w.tabs['記録'][1][6], 36.6);
  up(w, 'meal_daily', [{ '日付': '2027-01-01', 'エネルギー(kcal)': 1500 }]);
  assert.equal(w.tabs.meal_daily[4][2], 1500);
  assert.equal(w.tabs.meal_daily[1][2], '1850');
});
