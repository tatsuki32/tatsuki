/* The master sheet's writer for the Secretary's chat (desk/secretary_chat.py on the Mac sends the rows).
 * Add this file to the same Apps Script project as Code.js and Money.js, then Deploy -> Manage deployments -> the pencil
 * -> Version: New version -> Deploy. The address and the key stay the same (DESK_KEY).
 *
 * POST {key, op: "upsert", tab, rows: [{column name: value}]}  ->  {ok, added, changed}
 * A row is found by its id, or by its day on the tabs that hold one row a day. Only the columns that are sent are written;
 * nothing is ever deleted. Only the tabs below can be written. */

var MASTER = {
  '記録': { key: 'id', head: 1, make: ['id', '日付', '時刻', '種類', '内容', '数値', '体温(℃)', 'kcal', '金額', '通貨', 'USD', 'カテゴリ', '払い方', '品目', 'メモ', '出どころ', '削除'] },
  'sleep': { key: '日付', head: 1 },
  'steps': { key: '日付', head: 1 },
  '体重': { key: '日付', head: 1 },
  'meal_daily': { key: '日付', head: 4 },
  'outcome': { key: 'id', head: 1, dates: true, stamp: 'imported_at' } // stamped, so the Desk does not take its own rows back
};

function doPost(e) {
  var q = {};
  try { q = JSON.parse((e && e.postData && e.postData.contents) || '{}'); } catch (x) { return json({ ok: false, error: 'bad json' }); }
  if (!same(String(q.key || ''), prop('DESK_KEY'))) return json({ ok: false, error: 'key' });
  if (q.op !== 'upsert' || !MASTER.hasOwnProperty(q.tab) || !Array.isArray(q.rows)) return json({ ok: false, error: 'bad request' });
  var lock = LockService.getScriptLock();
  lock.waitLock(25000);
  try { return json(masterUpsert(q.tab, q.rows.slice(0, 200))); } catch (x) { return json({ ok: false, error: String(x && x.message).slice(0, 120) }); } finally { lock.releaseLock(); }
}

/* the day a cell shows, in the sheet's own time zone */
function cellDay(v, zone) {
  if (v instanceof Date) return Utilities.formatDate(v, zone, 'yyyy-MM-dd');
  var s = String(v === null || v === undefined ? '' : v), m = s.match(/^(\d{4})[-\/](\d{1,2})[-\/](\d{1,2})/);
  return m ? m[1] + '-' + ('0' + m[2]).slice(-2) + '-' + ('0' + m[3]).slice(-2) : s;
}

function masterUpsert(tab, rows) {
  var spec = MASTER[tab], ss = dash(), zone = ss.getSpreadsheetTimeZone(), sh = ss.getSheetByName(tab);
  if (!sh) {
    if (!spec.make) return { ok: false, error: 'no tab ' + tab };
    sh = ss.insertSheet(tab);
    sh.getRange(1, 1, 1, spec.make.length).setValues([spec.make]);
    sh.setFrozenRows(1);
  }
  var all = sh.getDataRange().getValues(), head = (all[spec.head - 1] || []).map(function (h) { return String(h).trim(); }), at = head.indexOf(spec.key);
  if (at < 0) return { ok: false, error: 'no column ' + spec.key };
  var found = {}, last = spec.head;
  for (var i = spec.head; i < all.length; i++) {
    var k = spec.key === '日付' ? cellDay(all[i][at], zone) : String(all[i][at] || '');
    if (all[i].some(function (c) { return c !== '' && c !== null; })) last = i + 1;
    if (k) found[k] = i + 1; // a day written twice: the later row
  }
  // noon in the SHEET's time zone: on the script's own clock the cell showed the day before
  var cell = function (c, v) { return c === '日付' && spec.dates && /^\d{4}-\d{2}-\d{2}$/.test(v) ? Utilities.parseDate(v + ' 12:00', zone, 'yyyy-MM-dd HH:mm') : plainText(v); };
  var added = [], changed = 0, stamp = now().toISOString();
  rows.forEach(function (r) {
    var key = String(r[spec.key] || '');
    if (!key) return;
    var row = found[key];
    if (!row) {
      if (spec.stamp) { r[spec.stamp] = stamp; r.saved_at = stamp; }
      added.push(head.map(function (c) { return r.hasOwnProperty(c) ? cell(c, r[c]) : ''; }));
      found[key] = last + added.length;
      return;
    }
    if (row > last) { // twice in one batch
      var line = added[row - last - 1];
      head.forEach(function (c, j) { if (r.hasOwnProperty(c)) line[j] = cell(c, r[c]); });
      return;
    }
    head.forEach(function (c, j) {
      if (c === spec.key || !r.hasOwnProperty(c) || String(all[row - 1][j]) === String(r[c])) return;
      sh.getRange(row, j + 1).setValue(cell(c, r[c]));
      changed++;
    });
  });
  if (added.length) {
    var need = last + added.length - sh.getMaxRows();
    if (need > 0) sh.insertRowsAfter(sh.getMaxRows(), need);
    sh.getRange(last + 1, 1, added.length, head.length).setValues(added);
  }
  return { ok: true, added: added.length, changed: changed };
}
