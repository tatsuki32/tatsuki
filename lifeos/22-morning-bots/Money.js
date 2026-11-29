/**
 * Money bot — the third bot in the same Apps Script project as Code.js (2026-11-29).
 *
 * A receipt photo (or a line of text like "street food 30k cash") is read by Claude: date, shop, total, currency,
 * category, card or cash, and what was bought. Then:
 *   1. the photo goes to Google Drive, "Receipts/<yyyy-MM>/<date>_<shop>_<amount><currency>.jpg"
 *      (Telegram's own copy with the long side at most 1600 px, so it is already small);
 *   2. one row goes to the sheet "outcome" of the spreadsheet "Tatsuki Life Dashboard" (DASH_ID): the old four
 *      columns 日付・カテゴリ・店名・金額 (金額 in USD, so the old graph keeps working), a link in 画像, and new
 *      columns on the right (元の金額, 通貨, 払い方, 用途, 品目, 写真, id, saved_at, imported_at, deleted);
 *   3. the reply says what was saved, with Undo. When the card/cash choice, a cafe's use or the category is not
 *      clear, it asks with buttons instead of guessing.
 * The Mac's Desk takes the rows once a day through doGet (op=export / op=ack, in Code.js) into wise/receipts.json.
 *
 * Script Properties: MONEY_TOKEN (set by the owner). DASH_ID defaults to the Life Dashboard below.
 * Card numbers, names and addresses on a receipt are never read or kept.
 */

var DASH_ID_DEFAULT = '1QMz6XGKffooEB8hxRHHqYb53Tmws-Z781_jKLabb1_k';
var OUTCOME = 'outcome';
var RECEIPT_COLS = ['日付', 'カテゴリ', '店名', '金額', '画像', '元の金額', '通貨', '払い方', '用途', '品目', '写真', 'id', 'saved_at', 'imported_at', 'deleted'];
// the Desk's category ids (desk/wise_report.py CATEGORIES) with the words the bot shows
var CATS = [
  ['外食・カフェ', 'Eating out / cafe'], ['コンビニ', 'Convenience store'], ['食料品', 'Groceries'],
  ['交通', 'Ride apps / transport'], ['航空券', 'Flights'], ['宿泊', 'Lodging'],
  ['買い物', 'Shopping'], ['日用品・薬', 'Household / pharmacy'], ['医療', 'Medical'],
  ['通信', 'Phone / internet'], ['娯楽・文化', 'Leisure / culture'], ['学び', 'Learning'],
  ['サブスク・ツール', 'Subscription (monthly)'], ['年払い・ツール', 'Yearly / one-off tools'], ['手続き・手数料', 'Fees / paperwork'], ['未分類', 'Other']
];
var USES = [['food', 'Just food/drink'], ['work', 'Work space'], ['meeting', 'Meeting']];
var PAYS = [['card', 'Card'], ['cash', 'Cash']];

function catLabel(id) { for (var i = 0; i < CATS.length; i++) if (CATS[i][0] === id) return CATS[i][1]; return 'Other'; }
function catId(id) { for (var i = 0; i < CATS.length; i++) if (CATS[i][0] === id) return id; return '未分類'; }

// ---------- the Life Dashboard sheet ----------

function dash() { return SpreadsheetApp.openById(prop('DASH_ID') || DASH_ID_DEFAULT); }
function outcome() {
  var sh = dash().getSheetByName(OUTCOME);
  if (!sh) { sh = dash().insertSheet(OUTCOME); sh.getRange(1, 1, 1, 4).setValues([['日付', 'カテゴリ', '店名', '金額']]); }
  return sh;
}
// the header row; the old sheet has four names and an unnamed fifth column of image links, which gets the name 画像
function outcomeHeader() {
  var sh = outcome(), v = sh.getDataRange().getValues(), head = (v[0] || []).map(function (h) { return h === undefined || h === null ? '' : String(h); });
  if (head.length >= 4 && !head[4]) { sh.getRange(1, 5).setValue('画像'); head[4] = '画像'; }
  while (head.length && !head[head.length - 1]) head.pop();
  var missing = RECEIPT_COLS.filter(function (c) { return head.indexOf(c) < 0; });
  if (missing.length) { sh.getRange(1, head.length + 1, 1, missing.length).setValues([missing]); head = head.concat(missing); }
  return head;
}
function receiptRows() {
  var head = outcomeHeader(), v = outcome().getDataRange().getValues(), out = [];
  for (var i = 1; i < v.length; i++) {
    var r = { _row: i + 1 };
    for (var c = 0; c < head.length; c++) if (head[c]) r[head[c]] = v[i][c] === undefined ? '' : v[i][c];
    if (r.id) out.push(r);
  }
  return out;
}
function setReceiptCell(row, col, value) { outcome().getRange(row, outcomeHeader().indexOf(col) + 1).setValue(value); }

// ---------- USD ----------

// one rate table a day (open.er-api.com, no key; only "USD" is sent). Kept in Script Properties.
function usdRates() {
  var d = localDate();
  try { var c = JSON.parse(prop('FX') || 'null'); if (c && c.day === d) return c.rates; } catch (e) { /* fetch again */ }
  try {
    var res = UrlFetchApp.fetch('https://open.er-api.com/v6/latest/USD', { muteHttpExceptions: true });
    var j = JSON.parse(res.getContentText());
    if (j && j.rates && j.rates.USD === 1) { setProp('FX', JSON.stringify({ day: d, rates: j.rates })); return j.rates; }
  } catch (e) { /* no rate today */ }
  try { return (JSON.parse(prop('FX') || 'null') || {}).rates || null; } catch (e) { return null; }
}
function toUsd(amount, cur) {
  if (cur === 'USD') return round(amount, 2);
  var r = usdRates();
  return r && r[cur] > 0 ? round(amount / r[cur], 2) : null;
}
function money(amount, cur) {
  var dec = ['VND', 'JPY', 'KRW', 'IDR'].indexOf(cur) >= 0 ? 0 : 2;
  return fmt(amount, dec) + ' ' + cur;
}

// ---------- reading ----------

var RECEIPT_SCHEMA = {
  type: 'object', additionalProperties: false, required: ['purchase', 'date', 'shop', 'amount', 'currency', 'category', 'category_sure', 'cafe', 'pay', 'items'],
  properties: {
    purchase: { type: 'boolean' }, date: { type: 'string' }, shop: { type: 'string' }, amount: { type: 'number' },
    currency: { type: 'string' }, category: { type: 'string', enum: CATS.map(function (c) { return c[0]; }) }, category_sure: { type: 'boolean' },
    cafe: { type: 'boolean' }, pay: { type: 'string', enum: ['card', 'cash', 'unknown'] },
    items: { type: 'array', items: { type: 'string' } }
  }
};
function readReceipt(text, image) {
  var t = localDate();
  var system = 'You read one purchase for a spending log: a receipt photo or a short message ("street food 30k cash").\n' +
    'shop: the store or service name as printed, short. amount: the total actually paid (after discounts, with tax and tip). ' +
    'currency: ISO 4217 code; "k" after a number means thousands; with no currency shown use the local one for the shop (Vietnam VND, Japan JPY).\n' +
    'date: the purchase date YYYY-MM-DD; ' + t + ' when none is shown or said.\n' +
    'category: one id from the list. Restaurants, street food, cafes, bars and shisha go to 外食・カフェ; 7-Eleven, Circle K, FamilyMart, Ministop, Lawson go to コンビニ; ' +
    'Grab, taxi, bus, train go to 交通; plane tickets to 航空券; hotels and hostels to 宿泊. category_sure=false when the shop name alone does not tell.\n' +
    'cafe: true when it is a cafe or coffee shop. pay: card when the receipt shows a card payment, cash when it shows cash or the message says so, else unknown.\n' +
    'items: what was bought, short, in English or as printed. Never copy card numbers, names, phone numbers or addresses.\n' +
    'purchase=true for any message or photo about something paid for, typed or photographed ("Highlands coffee 45k cash" is a purchase). purchase=false only when it is not about paying for anything.';
  var content = [];
  if (image) content.push(image);
  content.push({ type: 'text', text: 'Today: ' + t + '.\nMessage: ' + (text || '(photo only)') });
  return claude(system, content, RECEIPT_SCHEMA);
}

// ---------- Drive ----------

function receiptFolder(month) {
  var root = DriveApp.getRootFolder(), it = root.getFoldersByName('Receipts');
  var top = it.hasNext() ? it.next() : root.createFolder('Receipts');
  var m = top.getFoldersByName(month);
  return m.hasNext() ? m.next() : top.createFolder(month);
}
function safeName(s) { return String(s || '').replace(/[\\\/:*?"<>|#%\n\r\t]+/g, ' ').replace(/\s+/g, '_').slice(0, 40) || 'receipt'; }
function saveToDrive(blob, d) {
  var name = d.date + '_' + safeName(d.shop) + '_' + Math.round(d.amount) + d.currency + '.jpg';
  var f = receiptFolder(d.date.slice(0, 7)).createFile(blob.setName(name));
  return { id: f.getId(), url: f.getUrl() };
}

// ---------- the bot ----------

function lastReceipt() { try { return JSON.parse(prop('LAST_RECEIPT') || 'null'); } catch (e) { return null; } }

function onMoney(text, photo) {
  if (!text && !photo) return say('money', 'Send a photo of the receipt, or type it ("street food 30k cash").');
  var r = readReceipt(text, photo ? photo.image : null);
  if (!r.purchase && !(Number(r.amount) > 0)) return say('money', 'That doesn\'t look like a purchase. Send a receipt photo or "what, how much, card or cash".');
  var amount = Number(r.amount), cur = String(r.currency || '').toUpperCase();
  if (!(amount > 0) || amount > 1e10 || !/^[A-Z]{3}$/.test(cur)) return say('money', 'I couldn\'t read the total. Could you type it, like "Highlands 45k card"?');
  var d = { date: okDate(r.date) ? r.date : localDate(), shop: String(r.shop || 'Unknown').slice(0, 60), amount: amount, currency: cur,
    category: catId(r.category), sure: !!r.category_sure, cafe: !!r.cafe, pay: r.pay === 'card' || r.pay === 'cash' ? r.pay : '',
    items: (r.items || []).map(function (s) { return String(s).slice(0, 60); }).slice(0, 30) };
  var usd = toUsd(amount, cur), file = null;
  if (photo && photo.blob) {
    try { file = saveToDrive(photo.blob, d); } catch (e) { file = null; }
  }
  var id = newId(), head = outcomeHeader(), row = {
    '日付': d.date, 'カテゴリ': d.category, '店名': d.shop, '金額': usd === null ? '' : usd,
    '画像': file ? '=HYPERLINK("' + file.url + '","画像を確認")' : '', '元の金額': amount, '通貨': cur, '払い方': d.pay, '用途': '',
    '品目': d.items.join('; '), '写真': '', 'id': id, 'saved_at': now().toISOString(), 'imported_at': '', 'deleted': ''
  };
  outcome().appendRow(head.map(function (c) { var v = row[c]; return v === undefined ? '' : c === '日付' ? dateCell(v) : c === '画像' ? v : plainText(v); }));
  if (file && photo.thumb) {
    try { // a small picture in the cell; a failure leaves the link in 画像
      var img = SpreadsheetApp.newCellImage().setSourceUrl(photo.thumb).setAltTextTitle(d.shop).build();
      setReceiptCell(lastRowOf(id), '写真', img);
    } catch (e) { /* the link is enough */ }
  }
  setProp('LAST_RECEIPT', JSON.stringify({ id: id, file: file ? file.id : '', at: now().getTime() }));
  var lines = ['Saved: ' + d.shop + ' — ' + money(amount, cur) + (usd !== null && cur !== 'USD' ? ' ($' + fmt(usd, 2) + ')' : ''),
    catLabel(d.category) + (d.pay ? ' · ' + d.pay : '') + ' · ' + dayWord(d.date) + (file ? ' · photo in Drive' : '')];
  var month = monthUsd(d.date.slice(0, 7));
  if (month !== null) lines.push('Receipts this month: $' + fmt(month, 2));
  say('money', lines.join('\n'), [['Undo', 'r:undo:' + id]]);
  // ask only what isn't clear, one question at a time
  if (!d.pay) return say('money', 'Card or cash?', PAYS.map(function (p) { return [p[1], 'r:pay:' + id + ':' + p[0]]; }));
  return askNext(id);
}
// words read from a receipt or typed by anyone stay words: a leading ' keeps =, +, - and @ from becoming a formula.
// The 画像 link is the only formula, and the code makes it.
function plainText(v) { return typeof v === 'string' && /^[=+\-@\t\r]/.test(v) ? "'" + v : v; }
function dateCell(iso) { return new Date(iso + 'T12:00:00'); } // a real date, so the old pivot by 日付 keeps working
function lastRowOf(id) { var r = receiptRows().filter(function (x) { return String(x.id) === id; })[0]; return r ? r._row : 0; }
function askNext(id) {
  var r = receiptRows().filter(function (x) { return String(x.id) === id; })[0];
  if (!r) return null;
  if (String(r['カテゴリ']) === '外食・カフェ' && !r['用途'] && /caf|coffee|cà phê|ca phe|highlands|phuc long|starbucks|katinat|cong/i.test(String(r['店名']) + ' ' + String(r['品目'])))
    return say('money', 'What was the cafe for?', USES.map(function (u) { return [u[1], 'r:use:' + id + ':' + u[0]]; }));
  if (String(r['カテゴリ']) === '未分類')
    return say('money', 'What was "' + r['店名'] + '" for?', ['外食・カフェ', '買い物', '交通', '宿泊', '医療'].map(function (c) { return [catLabel(c), 'r:cat:' + id + ':' + c]; }));
  return null;
}
function monthUsd(month) {
  var sum = 0, any = false;
  receiptRows().forEach(function (r) {
    var d = r['日付'] instanceof Date ? Utilities.formatDate(r['日付'], tz(), 'yyyy-MM-dd') : String(r['日付']);
    if (d.slice(0, 7) === month && r.deleted !== true && r.deleted !== 'TRUE' && typeof r['金額'] === 'number') { sum += r['金額']; any = true; }
  });
  return any ? round(sum, 2) : null;
}

function onMoneyButton(q, p) {
  var id = p[2], rec = receiptRows().filter(function (x) { return String(x.id) === id; })[0], done = '';
  if (!rec) return 'That receipt is gone';
  var clear = function () { tg('money', 'editMessageReplyMarkup', { chat_id: q.message.chat.id, message_id: q.message.message_id, reply_markup: { inline_keyboard: [] } }); };
  if (p[1] === 'undo') {
    if (rec.deleted === true || rec.deleted === 'TRUE') return 'Already undone';
    setReceiptCell(rec._row, 'deleted', true);
    setReceiptCell(rec._row, 'imported_at', ''); // the Desk takes the removal on its next import
    var l = lastReceipt();
    if (l && l.id === id && l.file) { try { DriveApp.getFileById(l.file).setTrashed(true); } catch (e) { /* already gone */ } }
    clear(); say('money', 'Undone. That receipt is not counted now.');
    return 'Undone';
  }
  if (p[1] === 'pay' && (p[3] === 'card' || p[3] === 'cash')) { setReceiptCell(rec._row, '払い方', p[3]); done = p[3] === 'card' ? 'Card' : 'Cash'; }
  else if (p[1] === 'use' && USES.some(function (u) { return u[0] === p[3]; })) { setReceiptCell(rec._row, '用途', p[3]); done = 'Noted'; }
  else if (p[1] === 'cat' && catId(p[3]) === p[3]) { setReceiptCell(rec._row, 'カテゴリ', p[3]); done = catLabel(p[3]); }
  else return '';
  setReceiptCell(rec._row, 'imported_at', ''); // a change after the Desk took it goes again
  clear();
  askNext(id);
  return done;
}

// rows for the Desk (op=export) and their marks (op=ack)
function receiptExport() {
  return receiptRows().filter(function (r) { return r.imported_at === '' || r.imported_at === null; }).map(function (r) {
    var link = String(r['画像'] || '').match(/https:\/\/drive\.google\.com\/[^"]+/);
    return { id: String(r.id), date: r['日付'] instanceof Date ? Utilities.formatDate(r['日付'], tz(), 'yyyy-MM-dd') : String(r['日付']),
      category: String(r['カテゴリ'] || ''), shop: String(r['店名'] || ''), usd: typeof r['金額'] === 'number' ? r['金額'] : null,
      amount: Number(r['元の金額']) || null, currency: String(r['通貨'] || ''), pay: String(r['払い方'] || ''), use: String(r['用途'] || ''),
      items: String(r['品目'] || ''), photo: link ? link[0] : '', deleted: r.deleted === true || r.deleted === 'TRUE' };
  });
}
function receiptAck(want, stamp) {
  var n = 0;
  receiptRows().forEach(function (r) { if (want.indexOf(String(r.id)) >= 0 && !r.imported_at) { setReceiptCell(r._row, 'imported_at', stamp); n++; } });
  return n;
}
