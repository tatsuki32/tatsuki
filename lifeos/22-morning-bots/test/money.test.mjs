// The money bot (Money.js) in a fake Apps Script: the Life Dashboard's outcome sheet in memory, Drive as a list,
// Telegram and Claude answered by the test. node --test lifeos/22-morning-bots/test/
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const CODE = fs.readFileSync(path.join(here, '..', 'Code.js'), 'utf8') + '\n' + fs.readFileSync(path.join(here, '..', 'Money.js'), 'utf8');
const OWNER = 111;
const OLD = [['日付', 'カテゴリ', '店名', '金額'], [new Date('2026-08-09T12:00:00Z'), '食費', 'Woolworths', 4.2, '画像を確認']];

function world({ at = '2026-11-29T05:00:00Z' } = {}) {
  const props = new Map([['SLEEP_TOKEN', 'S'], ['MEALS_TOKEN', 'M'], ['MONEY_TOKEN', 'Y'], ['ANTHROPIC_KEY', 'k'], ['DESK_KEY', 'desk-secret'], ['TZ', 'Asia/Ho_Chi_Minh'], ['OWNER', String(OWNER)]]);
  const sheets = new Map([['outcome', OLD.map(r => r.slice())]]);
  const drive = [];             // {name, folder, trashed}
  const sent = [];
  const updates = { S: [], M: [], Y: [] };
  const claudeAnswers = [];
  let uid = 1, upd = 1, clock = new Date(at), fxCalls = 0;
  const fmt = (d, zone, f) => {
    const p = Object.fromEntries(new Intl.DateTimeFormat('en-CA', { timeZone: zone, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
      .formatToParts(d).map(x => [x.type, x.value]));
    if (f === 'yyyy-MM-dd') return `${p.year}-${p.month}-${p.day}`;
    if (f === 'HH:mm') return `${p.hour}:${p.minute}`;
    throw new Error('format ' + f);
  };
  const sheetObj = name => {
    const data = sheets.get(name);
    return {
      getRange: (r, c, nr = 1, nc = 1) => ({
        setValues: vals => vals.forEach((row, i) => row.forEach((v, j) => { (data[r - 1 + i] ||= [])[c - 1 + j] = v; })),
        setValue: v => { (data[r - 1] ||= [])[c - 1] = v; },
      }),
      setFrozenRows() {},
      appendRow: row => data.push(row.map(v => typeof v === 'string' && v.startsWith("'") ? v.slice(1) : v)),
      getDataRange: () => ({ getValues: () => data.map(r => r.slice()) }),
    };
  };
  const book = { getSheetByName: n => (sheets.has(n) ? sheetObj(n) : null), insertSheet: n => { sheets.set(n, []); return sheetObj(n); } };
  const folder = name => ({
    name,
    getFoldersByName: n => { const f = folder(name + '/' + n); return { hasNext: () => drive.some(x => x.folder === f.name || x.dir === f.name), next: () => f }; },
    createFolder: n => { drive.push({ dir: name + '/' + n }); return folder(name + '/' + n); },
    createFile: blob => { const f = { name: blob.name, folder: name, trashed: false, id: 'F' + drive.length }; drive.push(f); return { getId: () => f.id, getUrl: () => 'https://drive.google.com/file/d/' + f.id + '/view' }; },
  });
  const reply = (code, obj) => ({ getResponseCode: () => code, getContentText: () => JSON.stringify(obj), getBlob: () => { const b = { name: '', getBytes: () => [1, 2, 3], setName: n => { b.name = n; return b; } }; return b; } });
  const ctx = {
    console,
    PropertiesService: { getScriptProperties: () => ({ getProperty: k => props.get(k) ?? null, setProperty: (k, v) => props.set(k, v), deleteProperty: k => props.delete(k) }) },
    SpreadsheetApp: {
      getActiveSpreadsheet: () => book, openById: () => book,
      newCellImage: () => ({ setSourceUrl() { return this; }, setAltTextTitle() { return this; }, build: () => ({ cellImage: true }) }),
    },
    DriveApp: { getRootFolder: () => folder('root'), getFileById: id => ({ setTrashed: t => { drive.find(f => f.id === id).trashed = t; } }) },
    Utilities: {
      formatDate: (d, zone, f) => fmt(d, zone, f),
      getUuid: () => String(uid++).padStart(8, '0') + '-bbbb-cccc-dddd-eeeeeeeeeeee',
      base64Encode: () => 'AQID',
    },
    LockService: { getScriptLock: () => ({ tryLock: () => true, waitLock() {}, releaseLock() {} }) },
    ContentService: { createTextOutput: t => ({ text: t, setMimeType() { return this; } }), MimeType: { JSON: 'json' } },
    Logger: { log() {} },
    ScriptApp: { getProjectTriggers: () => [], deleteTrigger() {}, newTrigger: () => ({ timeBased: () => ({ everyMinutes: () => ({ create() {} }) }) }) },
    UrlFetchApp: {
      fetch(url, opt = {}) {
        if (url.startsWith('https://api.anthropic.com')) {
          const a = claudeAnswers.shift();
          if (!a) throw new Error('no claude answer queued');
          return reply(200, { stop_reason: 'end_turn', content: [{ type: 'text', text: JSON.stringify(a) }] });
        }
        if (url.startsWith('https://open.er-api.com/')) { fxCalls++; return reply(200, { rates: { USD: 1, VND: 25700, JPY: 155 } }); }
        const m = url.match(/^https:\/\/api\.telegram\.org\/bot(\w+)\/(\w+)$/);
        if (m) {
          const payload = JSON.parse(opt.payload || '{}');
          if (m[2] === 'getUpdates') { const u = updates[m[1]].filter(x => x.update_id >= (payload.offset || 0)); return reply(200, { ok: true, result: u }); }
          sent.push({ bot: { S: 'sleep', M: 'meals', Y: 'money' }[m[1]], method: m[2], payload });
          if (m[2] === 'getFile') return reply(200, { ok: true, result: { file_path: 'p/1.jpg' } });
          return reply(200, { ok: true, result: {} });
        }
        if (url.startsWith('https://api.telegram.org/file/')) return reply(200, {});
        throw new Error('unexpected fetch ' + url);
      },
    },
  };
  vm.createContext(ctx);
  vm.runInContext(CODE, ctx);
  ctx.now = () => new Date(clock);
  return {
    ctx, props, sheets, drive, sent, claudeAnswers, fx: () => fxCalls,
    send(message) { updates.Y.push({ update_id: upd++, message: { message_id: upd, chat: { id: OWNER, type: 'private' }, from: { id: OWNER }, ...message } }); },
    press(data) { updates.Y.push({ update_id: upd++, callback_query: { id: 'q' + upd, data, from: { id: OWNER }, message: { message_id: 9, chat: { id: OWNER, type: 'private' } } } }); },
    tick: () => ctx.tick(),
    said: () => sent.filter(s => s.method === 'sendMessage' && s.bot === 'money'),
    table: () => { const d = sheets.get('outcome'); const h = d[0]; return d.slice(1).map(r => Object.fromEntries(h.map((k, i) => [k, r[i]]))); },
  };
}
const PHOTO = { photo: [{ file_id: 'small', width: 90, height: 120 }, { file_id: 'big', width: 1200, height: 1600 }] };
const HANSUM = { purchase: true, date: '2026-11-27', shop: 'Hansum Saigon', amount: 675584, currency: 'VND', category: '外食・カフェ', category_sure: true, cafe: false, pay: 'card', items: ['Shisha', 'Tea'] };

test('a receipt photo goes to Drive and the outcome sheet, in USD, keeping the old rows and columns', () => {
  const w = world();
  w.claudeAnswers.push(HANSUM);
  w.send(PHOTO);
  w.tick();
  const t = w.table();
  assert.equal(t.length, 2);
  assert.equal(t[0]['店名'], 'Woolworths');               // the old row is untouched
  assert.equal(t[0]['画像'], '画像を確認');               // the unnamed fifth column got the name 画像
  const r = t[1];
  assert.equal(r['店名'], 'Hansum Saigon');
  assert.equal(r['金額'], 26.29);
  assert.equal(r['元の金額'], 675584);
  assert.equal(r['通貨'], 'VND');
  assert.equal(r['払い方'], 'card');
  assert.match(r['画像'], /HYPERLINK\("https:\/\/drive\.google\.com\/file\/d\/F\d+\/view","画像を確認"\)/);
  assert.equal(typeof r['日付'].getTime, 'function');        // a real date (from the script's own realm)
  const file = w.drive.find(f => f.name);
  assert.equal(file.name, '2026-11-27_Hansum_Saigon_675584VND.jpg');
  assert.equal(file.folder, 'root/Receipts/2026-11');
  assert.match(w.said()[0].payload.text, /Saved: Hansum Saigon — 675,584 VND \(\$26\.29\)/);
  assert.equal(w.said().length, 1);                        // card and category known, not a cafe: nothing to ask
});

test('asks card or cash, then what a cafe was for, with buttons; the answers land in the row', () => {
  const w = world();
  w.claudeAnswers.push({ ...HANSUM, shop: 'Highlands Coffee', amount: 45000, pay: 'unknown', cafe: true });
  w.send(PHOTO);
  w.tick();
  assert.equal(w.said()[1].payload.text, 'Card or cash?');
  const id = w.table()[1].id;
  w.press('r:pay:' + id + ':cash');
  w.tick();
  assert.equal(w.table()[1]['払い方'], 'cash');
  assert.equal(w.said().at(-1).payload.text, 'What was the cafe for?');
  w.press('r:use:' + id + ':work');
  w.tick();
  assert.equal(w.table()[1]['用途'], 'work');
});

test('an unknown shop is asked about, not guessed', () => {
  const w = world();
  w.claudeAnswers.push({ ...HANSUM, shop: 'Ab World', category: '未分類', category_sure: false });
  w.send({ text: 'Ab World 500k card' });
  w.tick();
  assert.match(w.said().at(-1).payload.text, /What was "Ab World" for\?/);
  w.press('r:cat:' + w.table()[1].id + ':医療');
  w.tick();
  assert.equal(w.table()[1]['カテゴリ'], '医療');
  assert.equal(w.drive.filter(f => f.name).length, 0);    // typed: no photo, no file
});

test('Undo marks the row deleted and trashes the photo', () => {
  const w = world();
  w.claudeAnswers.push(HANSUM);
  w.send(PHOTO);
  w.tick();
  w.press('r:undo:' + w.table()[1].id);
  w.tick();
  assert.equal(w.table()[1].deleted, true);
  assert.equal(w.drive.find(f => f.name).trashed, true);
});

test('the Desk gets the receipt rows through export and marks them through ack', () => {
  const w = world();
  w.claudeAnswers.push(HANSUM);
  w.send(PHOTO);
  w.tick();
  const out = JSON.parse(w.ctx.doGet({ parameter: { key: 'desk-secret', op: 'export' } }).text);
  assert.equal(out.receipts.length, 1);
  assert.equal(out.receipts[0].date, '2026-11-27');
  assert.equal(out.receipts[0].currency, 'VND');
  assert.match(out.receipts[0].photo, /^https:\/\/drive\.google\.com\/file\/d\//);
  w.ctx.doGet({ parameter: { key: 'desk-secret', op: 'ack', ids: out.receipts[0].id } });
  assert.equal(JSON.parse(w.ctx.doGet({ parameter: { key: 'desk-secret', op: 'export' } }).text).receipts.length, 0);
});

test('one rate table a day; not a purchase gets a plain answer and saves nothing', () => {
  const w = world();
  w.claudeAnswers.push(HANSUM, HANSUM, { ...HANSUM, purchase: false, amount: 0 });
  w.send(PHOTO); w.send(PHOTO); w.send({ text: 'hello' });
  w.tick();
  assert.equal(w.fx(), 1);
  assert.equal(w.table().length, 3);
  assert.match(w.said().at(-1).payload.text, /doesn't look like a purchase/);
});

test('the money bot never asks the 4:00 question', () => {
  const w = world({ at: '2026-11-28T21:00:00Z' }); // 4:00 in Ho Chi Minh City
  w.tick();
  assert.equal(w.said().length, 0);
  assert.ok(w.sent.some(s => s.bot === 'sleep' && s.method === 'sendMessage'));
});

test('words from a receipt never become a formula; only the image link is one', () => {
  const w = world();
  let raw;
  const sh = w.ctx.SpreadsheetApp.openById().getSheetByName('outcome');
  w.claudeAnswers.push({ ...HANSUM, shop: '=IMPORTXML("http://x")', items: ['+1', '@a', 'tea'] });
  const orig = w.ctx.SpreadsheetApp.openById;
  w.ctx.SpreadsheetApp.openById = () => ({ ...orig(), getSheetByName: n => { const s = orig().getSheetByName(n); return { ...s, appendRow: row => { raw = row; s.appendRow(row); } }; } });
  w.send(PHOTO);
  w.tick();
  const head = w.sheets.get('outcome')[0];
  assert.equal(raw[head.indexOf('店名')], `'=IMPORTXML("http://x")`);
  assert.equal(raw[head.indexOf('品目')], "'+1; @a; tea");
  assert.match(raw[head.indexOf('画像')], /^=HYPERLINK\(/);
  void sh;
});

test('a typed purchase is saved even if the model calls it "not a purchase" but read a total', () => {
  const w = world();
  w.claudeAnswers.push({ ...HANSUM, purchase: false, shop: 'Highlands Coffee', amount: 45000, pay: 'cash' });
  w.send({ text: 'Highlands coffee 45k cash' });
  w.tick();
  assert.equal(w.table()[1]['店名'], 'Highlands Coffee');
});
