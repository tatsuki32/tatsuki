import { test } from 'node:test';
import assert from 'node:assert/strict';
import { makeEnv } from './helpers.mjs';
import { safeTarget, readMeta, visitorNet } from '../src/app.js';

const PRIV = 'secret plan 2027';
async function setup() {
  const t = makeEnv();
  const tok = await t.signIn();
  const put = (id, lines, extra = {}) => t.call('PUT', '/_/api/page/' + id, { body: { lines, ...extra }, cookie: tok, headers: t.W });
  // a private page with a private picture and a private web link
  await t.env.FILES.put('priv.png', Buffer.from('p'), { httpMetadata: { contentType: 'image/png' } });
  await t.env.FILES.put('pub.png', Buffer.from('q'), { httpMetadata: { contentType: 'image/png' } });
  assert.equal((await put('priv0001', [PRIV, '[/files/priv.png]', 'about [リゾーム]', '[secret site https://secret.example.com/x]'])).status, 200);
  assert.equal((await put('pub00001', ['リゾーム', '[/files/pub.png]', 'links to [' + PRIV + '] and [誤配]', '[wiki https://en.wikipedia.org/wiki/Rhizome]'], { pub: true })).status, 200);
  assert.equal((await put('pub00002', ['誤配', 'back to [リゾーム]'], { pub: true })).status, 200);
  return { ...t, tok, put };
}

test('sign-in: code only to the owner, wrong codes run out, session cookie', async () => {
  const t = makeEnv();
  const r1 = await t.call('POST', '/_/api/login', { body: { email: 'stranger@example.com' }, headers: t.W });
  assert.equal(r1.status, 200);
  assert.equal(t.mails.length, 0, 'no mail for a stranger, same answer');
  const r2 = await t.call('POST', '/_/api/login', { body: { email: 'owner@example.com' }, headers: t.W });
  assert.equal(t.mails.length, 1);
  assert.equal(await r2.text(), await r1.text());
  assert.equal(r2.headers.get('Set-Cookie').replace(/rbq=[0-9a-f]+/, ''), r1.headers.get('Set-Cookie').replace(/rbq=[0-9a-f]+/, ''), 'the cookie looks the same too');
  const code = t.mails[0].subject.match(/(\d{6})/)[1];
  const wrong = code === '000000' ? '111111' : '000000';
  const ask = t.askOf(r2);
  for (let i = 0; i < 5; i++) assert.equal((await t.call('POST', '/_/api/verify', { body: { code: wrong }, ask, headers: t.W })).status, 400);
  const late = await t.call('POST', '/_/api/verify', { body: { code }, ask, headers: t.W });
  assert.equal(late.status, 400, 'the right code no longer works after 5 wrong tries');
  const tok = await t.signIn();
  assert.match(tok, /^[0-9a-f]{64}$/);
  const me = await (await t.call('GET', '/_/api/me', { cookie: tok })).json();
  assert.equal(me.owner, true);
});

test('sign-in: a stranger can neither use, burn nor block the owner\'s code', async () => {
  const t = makeEnv();
  const ip = (n) => ({ ...t.W, 'CF-Connecting-IP': n });
  const a = await t.call('POST', '/_/api/login', { body: { email: 'owner@example.com' }, headers: ip('1.1.1.1') });
  const code = t.mails[0].subject.match(/(\d{6})/)[1];
  const st = await t.call('POST', '/_/api/login', { body: { email: 'x@example.com' }, headers: ip('2.2.2.2') });
  assert.equal((await t.call('POST', '/_/api/verify', { body: { code }, headers: ip('2.2.2.2') })).status, 400, 'no browser mark');
  for (let i = 0; i < 8; i++) assert.equal((await t.call('POST', '/_/api/verify', { body: { code }, ask: t.askOf(st), headers: ip('2.2.2.2') })).status, 400, 'the right code in another browser');
  let last; for (let i = 0; i < 12; i++) last = await t.call('POST', '/_/api/login', { body: { email: `s${i}@example.com` }, headers: ip('2.2.2.2') });
  assert.equal(last.status, 429, 'the stranger is slowed down');
  const ok = await t.call('POST', '/_/api/verify', { body: { code }, ask: t.askOf(a), headers: ip('1.1.1.1') });
  assert.equal(ok.status, 200, 'the owner still gets in');
  assert.equal((await t.call('POST', '/_/api/verify', { body: { code }, ask: t.askOf(a), headers: ip('1.1.1.1') })).status, 400, 'a code works once');
  assert.ok(!JSON.stringify(t.env.DB.raw.prepare('SELECT * FROM limits').all()).includes('2.2.2.2'), 'no address is kept');
});

test('sign-in: an old code runs out; every address meets the same limit', async () => {
  const t = makeEnv();
  const a = await t.call('POST', '/_/api/login', { body: { email: 'owner@example.com' }, headers: t.W });
  const code = t.mails[0].subject.match(/(\d{6})/)[1];
  t.env.DB.raw.prepare('UPDATE codes SET expires = 1').run();
  assert.equal((await t.call('POST', '/_/api/verify', { body: { code }, ask: t.askOf(a), headers: t.W })).status, 400);
  const tries = async (email, ip) => { const o = []; for (let i = 0; i < 6; i++) o.push((await t.call('POST', '/_/api/login', { body: { email }, headers: { ...t.W, 'CF-Connecting-IP': ip } })).status); return o; };
  const want = [200, 200, 200, 200, 200, 429];
  assert.deepEqual(await tries('owner@example.com', '3.3.3.3'), want);
  assert.deepEqual(await tries('nobody@example.com', '4.4.4.4'), want);
});

test('sign-in: tries sent at the same moment all count, and a code opens one session', async () => {
  const t = makeEnv();
  const a = await t.call('POST', '/_/api/login', { body: { email: 'owner@example.com' }, headers: t.W });
  const code = t.mails[0].subject.match(/(\d{6})/)[1], wrong = code === '000000' ? '111111' : '000000', ask = t.askOf(a);
  await Promise.all(Array.from({ length: 40 }, (_, i) => t.call('POST', '/_/api/verify', { body: { code: wrong }, ask, headers: { ...t.W, 'CF-Connecting-IP': '5.5.5.' + i } })));
  assert.equal(t.env.DB.raw.prepare('SELECT tries FROM codes').get().tries, 5);
  assert.equal((await t.call('POST', '/_/api/verify', { body: { code }, ask, headers: t.W })).status, 400);
  const a2 = await t.call('POST', '/_/api/login', { body: { email: 'owner@example.com' }, headers: t.W });
  const c2 = t.mails.at(-1).subject.match(/(\d{6})/)[1];
  const two = await Promise.all([1, 2, 3].map((i) => t.call('POST', '/_/api/verify', { body: { code: c2 }, ask: t.askOf(a2), headers: { ...t.W, 'CF-Connecting-IP': '6.6.6.' + i } })));
  assert.equal(two.filter((r) => r.status === 200).length, 1);
  const many = await Promise.all(Array.from({ length: 20 }, () => t.call('POST', '/_/api/login', { body: { email: 'x@example.com' }, headers: { ...t.W, 'CF-Connecting-IP': '7.7.7.7' } })));
  assert.equal(many.filter((r) => r.status === 200).length, 5, 'the limit holds for requests sent together');
});

test('sign-in: strangers who know the address cannot use up the owner\'s codes', async () => {
  const t = makeEnv();
  const a = await t.call('POST', '/_/api/login', { body: { email: 'owner@example.com' }, headers: t.W });
  const ok = await t.call('POST', '/_/api/verify', { body: { code: t.mails[0].subject.match(/(\d{6})/)[1] }, ask: t.askOf(a), headers: t.W });
  const device = ok.headers.get('Set-Cookie').match(/rbd=([0-9a-f.]+)/)[1];
  for (let i = 0; i < 60; i++) assert.equal((await t.call('POST', '/_/api/login', { body: { email: 'owner@example.com' }, headers: { ...t.W, 'CF-Connecting-IP': '8.8.1.' + i } })).status, 200);
  assert.equal(t.mails.length, 30, 'the mailbox is not flooded');
  const forged = await t.call('POST', '/_/api/login', { body: { email: 'owner@example.com' }, device: 'a'.repeat(32) + '.' + 'b'.repeat(64), headers: { ...t.W, 'CF-Connecting-IP': '8.8.9.1' } });
  assert.equal(forged.status, 200);
  assert.equal(t.mails.length, 30, 'a made-up mark gets no code');
  const mine = await t.call('POST', '/_/api/login', { body: { email: 'owner@example.com' }, device, headers: { ...t.W, 'CF-Connecting-IP': '8.8.9.2' } });
  assert.equal(t.mails.length, 31, 'a browser that signed in before still gets one');
  assert.equal((await t.call('POST', '/_/api/verify', { body: { code: t.mails.at(-1).subject.match(/(\d{6})/)[1] }, ask: t.askOf(mine), device, headers: t.W })).status, 200);
  assert.equal((await (await t.call('GET', '/_/api/me', { device })).json()).owner, false, 'the mark alone opens nothing');
});

test('sign-in: an IPv6 visitor is one /64; addresses typed leave no rows', async () => {
  assert.equal(visitorNet('2001:db8:1:2:aaaa::1'), visitorNet('2001:0db8:1:2:ffff:ffff:ffff:ffff'));
  assert.equal(visitorNet('2001:db8::1'), '2001:db8:0:0::/64');
  assert.notEqual(visitorNet('2001:db8:1:2::1'), visitorNet('2001:db8:1:3::1'));
  assert.equal(visitorNet('::ffff:1.2.3.4'), '1.2.3.4');
  const t = makeEnv();
  for (let i = 0; i < 20; i++) await t.call('POST', '/_/api/login', { body: { email: `p${i}@example.com` }, headers: { ...t.W, 'CF-Connecting-IP': '2001:db8:1:2::' + i } });
  assert.equal(t.env.DB.raw.prepare('SELECT COUNT(*) AS n FROM limits').get().n, 1);
});

test('the way in: a Code link for visitors, not for the owner; the old address moves', async () => {
  const t = makeEnv();
  assert.ok((await (await t.call('GET', '/')).text()).includes('href="/_/code"'));
  const page = await t.call('GET', '/_/code');
  assert.equal(page.status, 200);
  assert.ok((await page.text()).includes('noindex'));
  const old = await t.call('GET', '/_/login');
  assert.equal(old.status, 302);
  assert.ok(old.headers.get('Location').endsWith('/_/code'));
  const tok = await t.signIn();
  assert.ok(!(await (await t.call('GET', '/', { cookie: tok })).text()).includes('href="/_/code"'));
});

test('writes need the header and a session', async () => {
  const t = await setup();
  assert.equal((await t.call('PUT', '/_/api/page/abc12345', { body: { lines: ['x'] }, cookie: t.tok })).status, 403);
  assert.equal((await t.call('PUT', '/_/api/page/abc12345', { body: { lines: ['x'] }, headers: t.W })).status, 401);
  assert.equal((await t.call('DELETE', '/_/api/page/pub00001', { headers: t.W })).status, 401);
  assert.equal((await t.call('POST', '/_/api/files', { body: Buffer.from('x'), raw: true, headers: { ...t.W, 'Content-Type': 'image/png' } })).status, 401);
});

test('a private page never reaches a visitor', async () => {
  const t = await setup();
  const idx = await (await t.call('GET', '/_/api/index')).json();
  assert.deepEqual(idx.pages.map((p) => p.title).sort(), ['リゾーム', '誤配']);
  assert.ok(!JSON.stringify(idx).includes('priv.png'));
  assert.equal((await t.call('GET', '/_/api/page/priv0001')).status, 404);
  assert.deepEqual((await (await t.call('GET', '/_/api/search?q=secret.example')).json()).ids, [], 'words only on the private page are not found');
  assert.deepEqual((await (await t.call('GET', '/_/api/search?q=secret.example', { cookie: t.tok })).json()).ids, ['priv0001']);
  assert.equal((await t.call('GET', '/' + encodeURIComponent(PRIV).replace(/%20/g, '_'))).status, 404);
  const home = await (await t.call('GET', '/')).text();
  assert.ok(!home.includes('secret plan'));
  const page = await (await t.call('GET', '/' + encodeURIComponent('リゾーム'))).text();
  assert.ok(page.includes('secret plan 2027'), 'the words written on a public page are public');
  assert.ok(!page.includes('href="/secret'), 'but they are not a link to the private page');
  assert.ok(!page.includes('priv.png'));
  assert.equal((await t.call('GET', '/files/priv.png')).status, 404);
  assert.equal((await t.call('GET', '/files/pub.png')).status, 200);
  assert.equal((await t.call('GET', '/files/priv.png', { cookie: t.tok })).status, 200);
  const meta = await (await t.call('GET', '/_/api/linkmeta?u=' + encodeURIComponent('https://secret.example.com/x'))).json();
  assert.deepEqual(meta, {});
  assert.equal((await t.call('GET', '/sitemap.xml')).status, 200);
  const sm = await (await t.call('GET', '/sitemap.xml')).text();
  assert.ok(!sm.includes(encodeURIComponent('secret')));
  assert.equal((await t.call('GET', '/_/api/export')).status, 401);
  const ex = await (await t.call('GET', '/_/api/export', { headers: { Authorization: 'Bearer ' + 'k'.repeat(40) } })).json();
  assert.equal(ex.pages.length, 3);
  // the owner sees everything
  const own = await (await t.call('GET', '/_/api/index', { cookie: t.tok })).json();
  assert.equal(own.pages.length, 3);
});

test('turning a page public shows it at once; unpublishing hides it again', async () => {
  const t = await setup();
  const full = await (await t.call('GET', '/_/api/page/priv0001', { cookie: t.tok })).json();
  await t.put('priv0001', full.page.lines, { pub: true, baseRev: full.page.rev });
  assert.equal((await t.call('GET', '/_/api/page/priv0001')).status, 200);
  assert.equal((await t.call('GET', '/files/priv.png')).status, 200);
  const again = await (await t.call('GET', '/_/api/page/priv0001', { cookie: t.tok })).json();
  await t.put('priv0001', again.page.lines, { pub: false, baseRev: again.page.rev });
  assert.equal((await t.call('GET', '/_/api/page/priv0001')).status, 404);
});

test('two devices: an old copy cannot overwrite a newer one', async () => {
  const t = await setup();
  const r = await t.put('pub00002', ['誤配', 'from the Mac'], { baseRev: 1 });
  assert.equal(r.status, 200);
  const stale = await t.put('pub00002', ['誤配', 'from the phone'], { baseRev: 1 });
  assert.equal(stale.status, 409);
  const body = await stale.json();
  assert.equal(body.error, 'conflict');
  assert.deepEqual(body.page.lines, ['誤配', 'from the Mac']);
});

test('titles: unique, and a rename carries the links along', async () => {
  const t = await setup();
  assert.equal((await t.put('dup00001', ['りぞーむ'.replace('りぞーむ', 'リゾーム'), 'x'])).status, 409);
  const cur = await (await t.call('GET', '/_/api/page/pub00002', { cookie: t.tok })).json();
  const r = await t.put('pub00002', ['Gohai', ...cur.page.lines.slice(1)], { baseRev: cur.page.rev });
  assert.equal(r.status, 200);
  const other = await (await t.call('GET', '/_/api/page/pub00001', { cookie: t.tok })).json();
  assert.ok(other.page.lines.join('\n').includes('[Gohai]'));
  assert.ok(!other.page.lines.join('\n').includes('[誤配]'));
  assert.equal((await t.call('GET', '/Gohai')).status, 200);
});

test('versions are kept and can be read back', async () => {
  const t = await setup();
  const cur = await (await t.call('GET', '/_/api/page/pub00002', { cookie: t.tok })).json();
  await t.put('pub00002', ['誤配', 'second'], { baseRev: cur.page.rev });
  const v = await (await t.call('GET', '/_/api/versions/pub00002', { cookie: t.tok })).json();
  assert.equal(v.versions.length, 1);
  const old = await (await t.call('GET', `/_/api/versions/pub00002/${v.versions[0].rev}`, { cookie: t.tok })).json();
  assert.deepEqual(old.lines, ['誤配', 'back to [リゾーム]']);
  assert.equal((await t.call('GET', '/_/api/versions/pub00002')).status, 401);
});

test('server page: share card, related pages, stage is hidden from search engines', async () => {
  const t = await setup();
  const h = await (await t.call('GET', '/' + encodeURIComponent('リゾーム'))).text();
  assert.match(h, /<meta property="og:title" content="リゾーム">/);
  assert.match(h, /hashtags=TatsukiMitsuhashi%2CNotes%2CTANYLLC/);
  assert.match(h, /href="\/%E8%AA%A4%E9%85%8D"/, 'related page is a real link');
  assert.match(h, /buymeacoffee\.com\/tatsuki3284/);
  const t2 = makeEnv({ STAGE: '1' });
  assert.match(await (await t2.call('GET', '/robots.txt')).text(), /Disallow: \//);
  assert.match(await (await t2.call('GET', '/')).text(), /noindex/);
});

test('images: only pictures, size limit, stored under a random name', async () => {
  const t = await setup();
  const bad = await t.call('POST', '/_/api/files', { body: Buffer.from('<svg/>'), raw: true, cookie: t.tok, headers: { ...t.W, 'Content-Type': 'image/svg+xml' } });
  assert.equal(bad.status, 415, 'SVG can carry scripts, so it is refused');
  const ok = await t.call('POST', '/_/api/files', { body: Buffer.from([1, 2, 3]), raw: true, cookie: t.tok, headers: { ...t.W, 'Content-Type': 'image/png' } });
  const j = await ok.json();
  assert.match(j.url, /^\/files\/[a-z0-9]+\.png$/);
});

test('link previews: never fetch private or local addresses; read titles and images', () => {
  for (const u of ['http://localhost/x', 'http://127.0.0.1/', 'http://10.0.0.1/', 'http://[::1]/', 'http://router/', 'https://a.local/x', 'ftp://example.com/', 'https://user:pw@example.com/', 'https://example.com:8080/']) assert.equal(safeTarget(u), false, u);
  assert.equal(safeTarget('https://en.wikipedia.org/wiki/Rhizome'), true);
  const m = readMeta('<html><head><title>Plain &amp; title</title><meta property="og:image" content="/img/a.jpg"><meta property="og:site_name" content="Site"></head>', 'https://example.com/p');
  assert.deepEqual(m, { title: 'Plain & title', image: 'https://example.com/img/a.jpg', site: 'Site' });
});

test('the Desk word lists: own key, "<Language> words" pages only, the owner\'s lines above the mark stay', async () => {
  const WK = 'w'.repeat(40);
  const t = makeEnv({ WORDS_KEY: WK });
  const tok = await t.signIn();
  const H = { ...t.W, Authorization: 'Bearer ' + WK };
  const send = (body, headers = H) => t.call('PUT', '/_/api/desk/words', { body, headers });
  // the backup key and no key are refused; so is any other title
  assert.equal((await send({ title: 'Russian words', lines: ['x'] }, { ...t.W, Authorization: 'Bearer ' + 'k'.repeat(40) })).status, 401);
  assert.equal((await send({ title: 'Russian words', lines: ['x'] }, t.W)).status, 401);
  assert.equal((await send({ title: 'Diary', lines: ['x'] })).status, 400);
  assert.equal((await send({ title: 'Russian words', lines: ['x'] }, { Authorization: 'Bearer ' + WK })).status, 403);
  // first write makes a public page
  const r = await send({ title: 'Russian words', head: ['Words in [Russian].'], lines: ['2026-11', ' спасибо — ありがとう'], setPub: true });
  assert.equal(r.status, 200);
  const id = (await r.json()).page.id;
  const pg = await (await t.call('GET', '/_/api/page/' + id)).json();
  assert.deepEqual(pg.page.lines, ['Russian words', 'Words in [Russian].', '', 'The Desk adds the words below this line by itself.', '2026-11', ' спасибо — ありがとう']);
  // the owner writes above the mark; the next Desk write keeps it and replaces only what is below
  const own = [...pg.page.lines.slice(0, 2), 'my own note', ...pg.page.lines.slice(2)];
  assert.equal((await t.call('PUT', '/_/api/page/' + id, { body: { lines: own, baseRev: pg.page.rev }, cookie: tok, headers: t.W })).status, 200);
  assert.equal((await send({ title: 'Russian words', lines: ['2026-11', ' ягода — ベリー'] })).status, 200);
  const after = (await (await t.call('GET', '/_/api/page/' + id)).json()).page.lines;
  assert.deepEqual(after, ['Russian words', 'Words in [Russian].', 'my own note', '', 'The Desk adds the words below this line by itself.', '2026-11', ' ягода — ベリー']);
  // turned off on the Desk: the page goes private but keeps its words; turned on again: public
  assert.equal((await send({ title: 'Russian words', lines: ['2026-11', ' ягода — ベリー'], setPub: false })).status, 200);
  assert.equal((await t.call('GET', '/_/api/page/' + id)).status, 404);
  assert.equal((await send({ title: 'Russian words', lines: ['2026-11', ' ягода — ベリー'], setPub: true })).status, 200);
  assert.equal((await t.call('GET', '/_/api/page/' + id)).status, 200);
});

test('the Desk reflections: own key, "Reflection: ..." pages written whole, the index below its mark', async () => {
  const RK = 'r'.repeat(40);
  const t = makeEnv({ REFLECT_KEY: RK, WORDS_KEY: 'w'.repeat(40) });
  const tok = await t.signIn();
  const H = { ...t.W, Authorization: 'Bearer ' + RK };
  const send = (body, headers = H) => t.call('PUT', '/_/api/desk/reflection', { body, headers });
  const body = { title: 'Reflection: Lessons 1-5 (2026-11-28)', lines: ['Reflection: Lessons 1-5 (2026-11-28)', 'What happened', ' It ran 12 days late.'], index: [' [Reflection: Lessons 1-5 (2026-11-28)]'] };
  assert.equal((await send(body, { ...t.W, Authorization: 'Bearer ' + 'w'.repeat(40) })).status, 401, 'the words key cannot write reflections');
  assert.equal((await send(body, t.W)).status, 401);
  assert.equal((await send({ ...body, title: 'Diary', lines: ['Diary'] })).status, 400);
  assert.equal((await send({ ...body, lines: ['Other title', 'x'] })).status, 400);
  const r = await send(body);
  assert.equal(r.status, 200);
  const j = await r.json();
  // public: a visitor without a cookie can read both pages
  const pg = await (await t.call('GET', '/_/api/page/' + j.page.id)).json();
  assert.deepEqual(pg.page.lines, body.lines);
  const ix = await (await t.call('GET', '/_/api/page/' + j.index.id)).json();
  assert.equal(ix.page.lines[0], 'Reflections');
  assert.deepEqual(ix.page.lines.slice(-2), ['The Desk adds reflections below this line by itself.', ' [Reflection: Lessons 1-5 (2026-11-28)]']);
  // the owner writes above the mark; the Desk's next write keeps it
  const own = ['Reflections', 'my note', ...ix.page.lines.slice(1)];
  assert.equal((await t.call('PUT', '/_/api/page/' + j.index.id, { body: { lines: own, baseRev: ix.page.rev }, cookie: tok, headers: t.W })).status, 200);
  // unpublished: the page goes private and leaves the index
  assert.equal((await send({ ...body, pub: false, index: [] })).status, 200);
  assert.equal((await t.call('GET', '/_/api/page/' + j.page.id)).status, 404);
  const ix2 = (await (await t.call('GET', '/_/api/page/' + j.index.id)).json()).page.lines;
  assert.deepEqual(ix2.slice(0, 2), ['Reflections', 'my note']);
  assert.equal(ix2[ix2.length - 1], 'The Desk adds reflections below this line by itself.');
});

test('the Desk Reader notes: own key, any page read, lines written with the revision check, new pages private', async () => {
  const NK = 'n'.repeat(40);
  const t = makeEnv({ NOTES_KEY: NK, WORDS_KEY: 'w'.repeat(40) });
  const tok = await t.signIn();
  const H = { ...t.W, Authorization: 'Bearer ' + NK };
  const get = (q) => t.call('GET', '/_/api/desk/note' + q, { headers: { Authorization: 'Bearer ' + NK } });
  const put = (body, headers = H) => t.call('PUT', '/_/api/desk/note', { body, headers });
  // other keys and no key are refused
  assert.equal((await t.call('GET', '/_/api/desk/note?title=x', { headers: { Authorization: 'Bearer ' + 'w'.repeat(40) } })).status, 401);
  assert.equal((await put({ title: 'Book notes', lines: ['Book notes'] }, t.W)).status, 401);
  assert.equal((await put({ title: 'Book notes', lines: ['Book notes'] }, { Authorization: 'Bearer ' + NK })).status, 403, 'writes need the X-RB header');
  // a new page is made private
  assert.equal((await get('?title=Book%20notes')).status, 404);
  const r = await put({ title: 'Book notes', lines: ['Book notes', 'first [Esperanto] line'] });
  assert.equal(r.status, 200);
  const id = (await r.json()).page.id;
  assert.equal((await t.call('GET', '/_/api/page/' + id)).status, 404, 'a visitor cannot see it');
  // the owner's private page is read in full, with which links lead to a page
  await t.call('PUT', '/_/api/page/' + 'abcdef123456', { body: { lines: ['Esperanto', 'x'] }, cookie: tok, headers: t.W });
  const g = await (await get('?title=book%20notes')).json();
  assert.deepEqual(g.page.lines, ['Book notes', 'first [Esperanto] line']);
  assert.deepEqual(g.have, ['Esperanto']);
  // an existing page needs its revision; an old one is refused as a conflict
  assert.equal((await put({ title: 'Book notes', lines: ['Book notes', 'two'] })).status, 400);
  assert.equal((await put({ title: 'Book notes', lines: ['Book notes', 'two'], baseRev: g.page.rev })).status, 200);
  assert.equal((await put({ title: 'Book notes', lines: ['Book notes', 'three'], baseRev: g.page.rev })).status, 409);
  // no renaming through this door; a public page stays public
  assert.equal((await put({ title: 'Book notes', lines: ['Other', 'x'], baseRev: g.page.rev + 1 })).status, 400);
  const pubr = await t.call('PUT', '/_/api/page/' + 'fedcba654321', { body: { lines: ['Open page', 'x'], pub: true }, cookie: tok, headers: t.W });
  const prev = (await pubr.json()).page.rev;
  assert.equal((await put({ title: 'Open page', lines: ['Open page', 'x', 'y'], baseRev: prev })).status, 200);
  assert.equal((await t.call('GET', '/_/api/page/fedcba654321')).status, 200);
  // titles: a search inside the titles
  const ts = await (await get('/titles?q=note')).json();
  assert.deepEqual(ts.titles.map((x) => x.title), ['Book notes']);
});

/* ---------- files and storage ---------- */
const PART = 16 * 1024 * 1024;
async function send(t, name, buf) {
  const C = { cookie: t.tok, headers: t.W };
  const s = await t.call('POST', '/_/api/files/start', { ...C, body: { name, size: buf.length } });
  if (s.status !== 200) return { status: s.status, ...(await s.json()) };
  const { name: key, parts } = await s.json();
  const tags = [];
  for (let n = 1; n <= parts; n++) tags.push(await (await t.call('PUT', `/_/api/files/part/${key}/${n}`, { ...C, body: buf.subarray((n - 1) * PART, n * PART), raw: true })).json());
  const d = await t.call('POST', '/_/api/files/done/' + key, { ...C, body: { parts: tags } });
  return { status: d.status, ...(await d.json()) };
}
const storageOf = async (t) => (await t.call('GET', '/_/api/storage', { cookie: t.tok })).json();

test('any file, in pieces: the bytes arrive whole, and the room counts', async () => {
  const t = await setup();
  const before = (await storageOf(t)).used;
  const big = Buffer.alloc(PART * 2 + 7, 1); big[PART] = 9; big[big.length - 1] = 5;
  const r = await send(t, 'clip.MP4', big);
  assert.equal(r.status, 200); assert.equal(r.kind, 'video'); assert.match(r.url, /^\/files\/[a-z0-9]+\.mp4$/);
  assert.ok(Buffer.compare(t.env.FILES.m.get(r.name).body, big) === 0);
  const st = await storageOf(t);
  assert.equal(st.used, before + big.length); assert.equal(st.uploading, 0); assert.equal(st.kinds.video.n, 1);
  assert.equal(st.files[0].orig, 'clip.MP4'); assert.deepEqual(st.files[0].pages, []);
});

test('a piece of the wrong size, a missing piece and a stranger are refused', async () => {
  const t = await setup(); const C = { cookie: t.tok, headers: t.W };
  const { name } = await (await t.call('POST', '/_/api/files/start', { ...C, body: { name: 'a.pdf', size: 10 } })).json();
  assert.equal((await t.call('PUT', `/_/api/files/part/${name}/1`, { ...C, raw: true, body: Buffer.alloc(11) })).status, 400);
  assert.equal((await t.call('PUT', `/_/api/files/part/${name}/2`, { ...C, raw: true, body: Buffer.alloc(10) })).status, 400);
  assert.equal((await t.call('POST', `/_/api/files/done/${name}`, { ...C, body: { parts: [] } })).status, 400);
  assert.equal((await storageOf(t)).uploading, 10, 'its room is held');
  assert.equal((await t.call('DELETE', `/_/api/files/upload/${name}`, C)).status, 200);
  assert.equal((await storageOf(t)).uploading, 0); assert.equal(t.env.FILES.ups.size, 0);
  for (const [m, p] of [['POST', 'files/start'], ['PUT', 'files/part/a.pdf/1'], ['POST', 'files/done/a.pdf'], ['DELETE', 'files/a.pdf'], ['DELETE', 'files/upload/a.pdf'], ['POST', 'storage/recount'], ['GET', 'storage']]) {
    assert.equal((await t.call(m, '/_/api/' + p, { headers: t.W, ...(m === 'GET' ? {} : { body: {} }) })).status, 401, m + ' ' + p);
  }
  assert.equal((await t.call('GET', '/_/storage')).status, 404);
  assert.equal((await t.call('GET', '/_/storage', { cookie: t.tok })).status, 200);
});

test('500 MB a file and 9 GB together: refused before anything is sent; abandoned uploads free their room', async () => {
  const t = await setup(); const C = { cookie: t.tok, headers: t.W };
  const start = (size) => t.call('POST', '/_/api/files/start', { ...C, body: { name: 'x.bin', size } });
  assert.equal((await start(500e6 + 1)).status, 413);
  assert.equal((await start(0)).status, 400);
  for (let i = 0; i < 18; i++) assert.equal((await start(500e6)).status, 200);
  const full = await start(1);
  assert.equal(full.status, 507); assert.equal((await full.json()).error, 'full');
  assert.equal((await t.call('POST', '/_/api/files', { ...C, raw: true, body: Buffer.from('x'), headers: { ...t.W, 'Content-Type': 'image/png' } })).status, 507, 'the older picture upload too');
  t.env.DB.raw.prepare('UPDATE uploads SET created = created - ?').run(7 * 36e5);
  assert.equal((await start(500e6)).status, 200);
  assert.equal((await storageOf(t)).uploading, 500e6); assert.equal(t.env.FILES.ups.size, 1);
});

test('files follow their page: private 404, public open; code blocks do not publish a file', async () => {
  const t = await setup();
  const { name } = await send(t, '報告書 (1).pdf', Buffer.from('%PDF'));
  const get = () => t.call('GET', '/files/' + name);
  assert.equal((await get()).status, 404);
  await t.put('priv0002', ['notes', `[/files/${name} Report]`]);
  assert.equal((await get()).status, 404);
  await t.put('pub00003', ['shown as code', 'code:a.txt', ` [/files/${name} Report]`], { pub: true });
  assert.equal((await get()).status, 404);
  await t.put('priv0002', ['notes', `[/files/${name} Report]`], { pub: true });
  const r = await get();
  assert.equal(r.status, 200); assert.equal(r.headers.get('Content-Type'), 'application/pdf');
  assert.match(r.headers.get('Content-Disposition'), /^inline; filename\*=UTF-8''%E5%A0%B1%E5%91%8A%E6%9B%B8%20%281%29\.pdf$/);
  const page = await (await t.call('GET', '/notes')).text();
  assert.ok(page.includes(`<iframe src="/files/${name}#view=FitH&amp;navpanes=0"`));
  assert.ok(!page.includes('class="image'));
  const f = (await storageOf(t)).files.find((x) => x.name === name);
  assert.deepEqual(f.pages.map((p) => p.title), ['notes']);
});

test('web pages and SVGs never run here: always a download', async () => {
  const t = await setup();
  for (const n of ['evil.html', 'evil.svg', 'a.js', 'noending', 'x.png.htm']) {
    const { name } = await send(t, n, Buffer.from('<script>1</script>'));
    const r = await t.call('GET', '/files/' + name, { cookie: t.tok });
    assert.equal(r.headers.get('Content-Type'), 'application/octet-stream', n);
    assert.match(r.headers.get('Content-Disposition'), /^attachment;/);
    assert.match(r.headers.get('Content-Security-Policy'), /sandbox/);
    assert.equal(r.headers.get('X-Content-Type-Options'), 'nosniff');
  }
});

test('parts of a file can be asked for (videos on iPhone)', async () => {
  const t = await setup();
  const { name } = await send(t, 'a.mp4', Buffer.from('0123456789'));
  const get = (Range, m = 'GET') => t.call(m, '/files/' + name, { cookie: t.tok, headers: Range ? { Range } : {} });
  for (const [h, want, cr] of [['bytes=0-1', '01', 'bytes 0-1/10'], ['bytes=7-', '789', 'bytes 7-9/10'], ['bytes=-2', '89', 'bytes 8-9/10'], ['bytes=5-99', '56789', 'bytes 5-9/10']]) {
    const r = await get(h); assert.equal(r.status, 206); assert.equal(r.headers.get('Content-Range'), cr); assert.equal(await r.text(), want);
  }
  assert.equal((await get('bytes=10-')).status, 416);
  assert.equal((await get()).status, 200);
  const h = await get('', 'HEAD'); assert.equal(h.headers.get('Content-Length'), '10'); assert.equal(await h.text(), '');
});

test('deleting frees the room; the site picture stays; recount matches the real files; the Desk sees numbers only', async () => {
  const t = await setup(); const C = { cookie: t.tok, headers: t.W };
  const { name } = await send(t, 'a.zip', Buffer.alloc(100));
  assert.equal((await (await t.call('DELETE', '/_/api/files/' + name, C)).json()).used, 0);
  assert.ok(!t.env.FILES.m.has(name));
  assert.equal((await t.call('DELETE', '/_/api/files/avatar.jpg', C)).status, 409);
  t.env.DB.raw.prepare("INSERT INTO files VALUES ('gone.png', 'image/png', 50, 1)").run();
  const rc = await (await t.call('POST', '/_/api/storage/recount', { ...C, body: {} })).json();
  assert.deepEqual([rc.added, rc.removed, rc.used], [2, 1, 2], 'priv.png and pub.png were only in R2');
  const d = await (await t.call('GET', '/_/api/storage', { headers: { Authorization: 'Bearer ' + 'k'.repeat(40) } })).json();
  assert.equal(d.used, 2); assert.equal(d.cap, 9e9); assert.equal(d.files, undefined);
});

test('projects: the AI project is its own notebook, the owner\'s only, and never public', async () => {
  const NK = 'n'.repeat(40);
  const t = makeEnv({ NOTES_KEY: NK });
  const tok = await t.signIn();
  const AI = { ...t.W, 'X-RB-Project': 'ai' };
  const putAs = (id, lines, headers, extra = {}) => t.call('PUT', '/_/api/page/' + id, { body: { lines, ...extra }, cookie: tok, headers });
  // the same title lives in both projects; asking to publish an AI page leaves it private
  assert.equal((await putAs('own000000001', ['Esperanto', 'my own note', '[言の葉]'], t.W, { pub: true })).status, 200);
  const r = await putAs('ai0000000001', ['Esperanto', 'what Claude learned', '[言の葉]'], AI, { pub: true });
  assert.equal(r.status, 200);
  const ai = (await r.json()).page;
  assert.equal(ai.project, 'ai');
  assert.equal(ai.pub, false, 'an AI page is never public');
  assert.equal((await putAs('ai0000000002', ['言の葉', 'words'], AI)).status, 200);
  // a second AI page with a taken title is refused, inside its project only
  assert.equal((await putAs('ai0000000003', ['esperanto', 'x'], AI)).status, 409);
  // a page stays in its project even if the browser says another one
  assert.equal((await putAs('ai0000000001', ['Esperanto', 'what Claude learned, again', '[言の葉]'], t.W, { baseRev: ai.rev })).status, 200);
  // each project lists only its own pages
  const own = (await (await t.call('GET', '/_/api/index', { cookie: tok })).json()).pages.map((p) => p.title);
  const aiList = (await (await t.call('GET', '/_/api/index', { cookie: tok, headers: { 'X-RB-Project': 'ai' } })).json()).pages.map((p) => p.title).sort();
  assert.deepEqual(own, ['Esperanto']);
  assert.deepEqual(aiList, ['Esperanto', '言の葉']);
  // a visitor gets nothing from the AI project: no list, no page, no search, no address, no sitemap
  assert.deepEqual((await (await t.call('GET', '/_/api/index', { headers: { 'X-RB-Project': 'ai' } })).json()).pages, []);
  assert.equal((await t.call('GET', '/_/api/page/ai0000000001', { headers: { 'X-RB-Project': 'ai' } })).status, 404);
  assert.equal((await t.call('GET', '/_/api/page/ai0000000001')).status, 404);
  assert.deepEqual((await (await t.call('GET', '/_/api/search?q=claude', { headers: { 'X-RB-Project': 'ai' } })).json()).ids, []);
  for (const p of ['/@ai/', '/@ai/Esperanto', '/@ai/_/graph', '/@ai']) assert.equal((await t.call('GET', p)).status, 404, p);
  const sm = await (await t.call('GET', '/sitemap.xml')).text();
  assert.ok(sm.includes('/Esperanto') && !sm.includes('@ai'));
  // the owner reads AI pages at /@ai/<title>, with links that stay inside the project
  const page = await t.call('GET', '/@ai/Esperanto', { cookie: tok });
  assert.equal(page.status, 200);
  const h = await page.text();
  assert.ok(h.includes('what Claude learned') && h.includes('href="/@ai/%E8%A8%80%E3%81%AE%E8%91%89"'));
  assert.ok(h.includes('"project":"ai"') && h.includes('noindex'));
  assert.equal((await t.call('GET', '/@ai', { cookie: tok })).status, 302);
  assert.equal((await t.call('GET', '/@nope/', { cookie: tok })).status, 404);
  // the personal page with the same title is untouched
  assert.ok((await (await t.call('GET', '/Esperanto')).text()).includes('my own note'));
  // the Desk's key writes and reads in the AI project; new pages there are private
  const dk = { ...t.W, Authorization: 'Bearer ' + NK };
  const w = await t.call('PUT', '/_/api/desk/note', { body: { title: '日録 2026-12-03', lines: ['日録 2026-12-03', '[Esperanto]'], project: 'ai' }, headers: dk });
  assert.equal(w.status, 200);
  assert.equal((await w.json()).page.project, 'ai');
  const g = await (await t.call('GET', '/_/api/desk/note?project=ai&title=' + encodeURIComponent('日録 2026-12-03'), { headers: { Authorization: 'Bearer ' + NK } })).json();
  assert.deepEqual(g.have, ['Esperanto']);
  assert.equal((await t.call('GET', '/_/api/desk/note?title=' + encodeURIComponent('日録 2026-12-03'), { headers: { Authorization: 'Bearer ' + NK } })).status, 404, 'not in the own notebook');
  const all = await (await t.call('GET', '/_/api/desk/note/titles?project=ai&all=1', { headers: { Authorization: 'Bearer ' + NK } })).json();
  assert.equal(all.titles.length, 3);
  // a rename in one project does not touch links in the other
  const own2 = await (await t.call('GET', '/_/api/page/own000000001', { cookie: tok })).json();
  await putAs('ai0000000002', ['言の葉（ことのは）', 'words'], AI, { baseRev: 1 });
  const ownAfter = await (await t.call('GET', '/_/api/page/own000000001', { cookie: tok })).json();
  assert.deepEqual(ownAfter.page.lines, own2.page.lines);
});

test('link only: a private page opens with its secret link, with its files, and nowhere else', async () => {
  const t = await setup();
  const vis = (id, mode, extra = {}, cookie = t.tok) => t.call('PUT', `/_/api/page/${id}/visibility`, { body: { mode, ...extra }, cookie, headers: t.W });
  // only the owner, with the header, and only the three modes
  assert.equal((await vis('priv0001', 'link', {}, null)).status, 401);
  assert.equal((await t.call('PUT', '/_/api/page/priv0001/visibility', { body: { mode: 'link' }, cookie: t.tok })).status, 403);
  assert.equal((await vis('priv0001', 'everyone')).status, 400);
  const r = await vis('priv0001', 'link');
  assert.equal(r.status, 200);
  const pg = (await r.json()).page;
  assert.equal(pg.pub, false);
  assert.match(pg.share, /^[0-9a-f]{32}$/);
  const at = '/s/' + pg.share;
  // a visitor with the link reads the page and its picture, but no list, search, sitemap or title address shows it
  const open = await t.call('GET', at);
  assert.equal(open.status, 200);
  assert.match(open.headers.get('X-Robots-Tag'), /noindex/);
  assert.equal(open.headers.get('Referrer-Policy'), 'no-referrer');
  const h = await open.text();
  assert.ok(h.includes(PRIV) && h.includes('noindex'));
  assert.ok(h.includes(`src="${at}/files/priv.png"`), 'files go through the link');
  assert.ok(!h.includes('"share":"' + pg.share), 'the boot data does not repeat the key');
  assert.equal((await t.call('GET', at + '/files/priv.png')).status, 200);
  assert.equal((await t.call('GET', at + '/files/pub.png')).status, 404, 'only files on this page');
  assert.equal((await t.call('GET', '/files/priv.png')).status, 404);
  assert.equal((await t.call('GET', '/_/api/page/priv0001')).status, 404);
  assert.deepEqual((await (await t.call('GET', '/_/api/index')).json()).pages.map((p) => p.title).sort(), ['リゾーム', '誤配']);
  assert.deepEqual((await (await t.call('GET', '/_/api/search?q=secret.example')).json()).ids, []);
  assert.ok(!(await (await t.call('GET', '/sitemap.xml')).text()).includes('secret'));
  assert.equal((await t.call('GET', '/' + encodeURIComponent(PRIV).replace(/%20/g, '_'))).status, 404);
  // the owner who opens the link goes to the page itself
  assert.equal((await t.call('GET', at, { cookie: t.tok })).status, 302);
  // a wrong link is not found; editing the page keeps the link
  assert.equal((await t.call('GET', '/s/' + '0'.repeat(32))).status, 404);
  assert.equal((await t.call('GET', '/s/nothex')).status, 404);
  const full = await (await t.call('GET', '/_/api/page/priv0001', { cookie: t.tok })).json();
  assert.equal(full.page.share, pg.share);
  await t.put('priv0001', [...full.page.lines, 'more'], { pub: false, baseRev: full.page.rev });
  assert.equal((await t.call('GET', at)).status, 200);
  // asking again keeps the same link; renew makes a new one and the old stops
  assert.equal((await (await vis('priv0001', 'link')).json()).page.share, pg.share);
  const nw = (await (await vis('priv0001', 'link', { renew: true })).json()).page.share;
  assert.notEqual(nw, pg.share);
  assert.equal((await t.call('GET', at)).status, 404);
  assert.equal((await t.call('GET', '/s/' + nw)).status, 200);
  // public or private ends the link
  await vis('priv0001', 'public');
  assert.equal((await t.call('GET', '/s/' + nw)).status, 404);
  assert.equal((await t.call('GET', '/_/api/page/priv0001')).status, 200);
  const l2 = (await (await vis('priv0001', 'link')).json()).page.share;
  assert.equal((await t.call('GET', '/_/api/page/priv0001')).status, 404, 'link only is not public');
  await vis('priv0001', 'private');
  assert.equal((await t.call('GET', '/s/' + l2)).status, 404);
  // saving a page as public (the old switch) also ends its link
  const l3 = (await (await vis('priv0001', 'link')).json()).page.share;
  const f3 = await (await t.call('GET', '/_/api/page/priv0001', { cookie: t.tok })).json();
  await t.put('priv0001', f3.page.lines, { pub: true, baseRev: f3.page.rev });
  assert.equal((await t.call('GET', '/s/' + l3)).status, 404);
  // a deleted page's link stops; the AI project has no links
  const l4 = (await (await vis('pub00002', 'link')).json()).page.share;
  assert.equal((await t.call('GET', '/s/' + l4)).status, 200);
  await t.call('DELETE', '/_/api/page/pub00002', { cookie: t.tok, headers: t.W });
  assert.equal((await t.call('GET', '/s/' + l4)).status, 404);
  await t.call('PUT', '/_/api/page/ai0000000009', { body: { lines: ['AI note', 'x'] }, cookie: t.tok, headers: { ...t.W, 'X-RB-Project': 'ai' } });
  assert.equal((await vis('ai0000000009', 'link')).status, 400);
});

test('import door: own key, never touches a page that is there, undo only reaches untouched imports', async () => {
  const IK = 'i'.repeat(40);
  const t = makeEnv({ IMPORT_KEY: IK, NOTES_KEY: 'n'.repeat(40) });
  const tok = await t.signIn();
  const H = { ...t.W, Authorization: 'Bearer ' + IK };
  const imp = (pages, headers = H) => t.call('POST', '/_/api/desk/import', { body: { pages }, headers });
  // other keys, no key, no header are refused
  assert.equal((await imp([{ lines: ['A', 'x'] }], { ...t.W, Authorization: 'Bearer ' + 'n'.repeat(40) })).status, 401);
  assert.equal((await imp([{ lines: ['A', 'x'] }], { Authorization: 'Bearer ' + IK })).status, 403);
  assert.equal((await t.call('GET', '/_/api/desk/import/titles', { headers: { Authorization: 'Bearer x' } })).status, 401);
  // the owner's page stays as it is
  await t.call('PUT', '/_/api/page/own000000001', { body: { lines: ['集中', 'mine'] }, cookie: tok, headers: t.W });
  const r = await (await imp([
    { lines: ['集中', 'from scrapbox'], pub: true },
    { lines: ['集中（rutatsuki）', 'from scrapbox [集中]'], pub: true, created: 1600000000000, updated: 1650000000000 },
    { lines: ['Secret', 'x'], pub: false },
    { lines: ['secret', 'same title twice'] },
    { lines: [''] },
  ])).json();
  assert.deepEqual(r.results.map((x) => x.status), ['taken', 'made', 'made', 'taken', 'bad']);
  const own = await (await t.call('GET', '/_/api/page/own000000001', { cookie: tok })).json();
  assert.deepEqual(own.page.lines, ['集中', 'mine']);
  // public and private as asked; old dates kept
  const [, a, s] = r.results;
  const pa = await (await t.call('GET', '/_/api/page/' + a.id)).json();
  assert.equal(pa.page.pub, true);
  assert.deepEqual(pa.page.links, ['集中']);
  assert.equal(t.env.DB.raw.prepare('SELECT created FROM pages WHERE id = ?').get(a.id).created, 1600000000000);
  assert.equal((await t.call('GET', '/_/api/page/' + s.id)).status, 404, 'private for a visitor');
  const titles = await (await t.call('GET', '/_/api/desk/import/titles', { headers: H })).json();
  assert.equal(titles.titles.length, 3);
  // more than 50 at once is refused
  assert.equal((await imp(Array.from({ length: 51 }, (_, i) => ({ lines: ['p' + i] })))).status, 400);
  // undo: an edited import, the owner's own new page (also rev 1) and the owner's page stay
  await t.call('PUT', '/_/api/page/abcdef123456abcdef123456', { body: { lines: ['Fresh', 'never edited'] }, cookie: tok, headers: t.W });
  const fa = pa.page;
  await t.call('PUT', '/_/api/page/' + a.id, { body: { lines: [...fa.lines, 'edited'], baseRev: fa.rev }, cookie: tok, headers: t.W });
  const u = await (await t.call('POST', '/_/api/desk/import/undo', { body: { ids: [a.id, s.id, 'own000000001', 'abcdef123456abcdef123456'] }, headers: H })).json();
  assert.equal(u.deleted, 1);
  assert.equal((await t.call('GET', '/_/api/page/' + s.id, { cookie: tok })).status, 404);
  assert.equal((await t.call('GET', '/_/api/page/' + a.id, { cookie: tok })).status, 200);
  assert.equal((await t.call('GET', '/_/api/page/own000000001', { cookie: tok })).status, 200);
  assert.equal((await t.call('GET', '/_/api/page/abcdef123456abcdef123456', { cookie: tok })).status, 200, 'not made by the import');
  assert.equal(titles.titles[0].id, undefined, 'titles only');
  // without the secret the door is shut
  const t2 = makeEnv();
  assert.equal((await t2.call('POST', '/_/api/desk/import', { body: { pages: [{ lines: ['A'] }] }, headers: H })).status, 401);
});

test('import door: files from Scrapbox, and links on imported pages follow them', async () => {
  const IK = 'i'.repeat(40);
  const t = makeEnv({ IMPORT_KEY: IK });
  const tok = await t.signIn();
  const H = { ...t.W, Authorization: 'Bearer ' + IK };
  const id24 = 'a'.repeat(24), url = `https://scrapbox.io/files/${id24}.PNG`;
  const f = await t.call('PUT', `/_/api/desk/import/file/${id24}.PNG`, { body: 'pngbytes', raw: true, headers: H });
  assert.equal(f.status, 200);
  assert.equal((await f.json()).name, `sb-${id24}.png`);
  assert.equal((await (await t.call('PUT', `/_/api/desk/import/file/${id24}.PNG`, { body: 'x', raw: true, headers: H })).json()).had, true);
  assert.equal((await t.call('PUT', '/_/api/desk/import/file/nothex.png', { body: 'x', raw: true, headers: H })).status, 404);
  // the owner's own page with the same address is not touched
  await t.call('PUT', '/_/api/page/own000000001', { body: { lines: ['Mine', `[${url}]`] }, cookie: tok, headers: t.W });
  const r = await (await t.call('POST', '/_/api/desk/import', { body: { pages: [{ lines: ['Pic', `[${url}]`], pub: true }] }, headers: H })).json();
  const pid = r.results[0].id;
  const rl = await (await t.call('POST', '/_/api/desk/import/relink', { body: { pairs: [[url, `/files/sb-${id24}.png`], ['https://evil.example/x.png', '/files/x.png']] }, headers: H })).json();
  assert.deepEqual([rl.pairs, rl.pages], [1, 1]);
  const pg = (await (await t.call('GET', '/_/api/page/' + pid)).json()).page;
  assert.deepEqual(pg.lines, ['Pic', `[/files/sb-${id24}.png]`]);
  assert.equal(pg.rev, 1, 'still counts as untouched');
  assert.equal((await t.call('GET', `/files/sb-${id24}.png`)).status, 200, 'on a public page, so open');
  const own = (await (await t.call('GET', '/_/api/page/own000000001', { cookie: tok })).json()).page;
  assert.deepEqual(own.lines, ['Mine', `[${url}]`]);
  // [name address] turns into this notebook's [file name]; a bare address gets brackets; running it again changes nothing
  const doc = `https://scrapbox.io/files/${'b'.repeat(24)}.md`, to = `/files/sb-${'b'.repeat(24)}.md`;
  const r2 = await (await t.call('POST', '/_/api/desk/import', { body: { pages: [{ lines: ['Doc', `see [my plan.md ${doc}]`, `・${doc}`] }] }, headers: H })).json();
  const again = async () => (await (await t.call('POST', '/_/api/desk/import/relink', { body: { pairs: [[doc, to]] }, headers: H })).json()).pages;
  assert.equal(await again(), 1);
  assert.equal(await again(), 0);
  const d2 = (await (await t.call('GET', '/_/api/page/' + r2.results[0].id, { cookie: tok })).json()).page;
  assert.deepEqual(d2.lines, ['Doc', `see [${to} my plan.md]`, `・[${to}]`]);
  // a copy in use stays, an unused one goes
  await t.call('PUT', `/_/api/desk/import/file/${'c'.repeat(24)}.png`, { body: 'x', raw: true, headers: H });
  assert.equal((await t.call('DELETE', `/_/api/desk/import/file/sb-${id24}.png`, { headers: H })).status, 409);
  assert.equal((await t.call('DELETE', `/_/api/desk/import/file/sb-${'c'.repeat(24)}.png`, { headers: H })).status, 200);
});

test('title lookups on a page view use the index, and find a title in any case', async () => {
  const t = await setup();
  assert.equal((await t.put('set00001', ['Settings', 'code:style.css', ' .zz-mark { color: teal }'])).status, 200);
  assert.equal((await t.put('me000001', ['Tatsuki', 'code:style.css', ' .zz-own { color: navy }'])).status, 200);
  // enough public pages and fresh statistics, as on the live database: there the planner preferred the index on pub
  for (let i = 0; i < 60; i++) assert.equal((await t.put('fill' + String(i).padStart(4, '0'), ['Filler page ' + i, 'text'], { pub: true })).status, 200);
  t.env.DB.raw.exec('ANALYZE');
  const seen = [], real = t.env.DB.prepare;
  t.env.DB.prepare = (sql) => { seen.push(sql); return real(sql); };
  const page = await (await t.call('GET', '/' + encodeURIComponent('リゾーム'))).text();
  assert.ok(page.includes('.zz-mark'), 'the css of the page "Settings" reaches a visitor');
  assert.ok(!page.includes('.zz-own'), 'the owner\'s own css does not');
  assert.ok(page.includes('href="/' + encodeURIComponent('誤配') + '"') || page.includes('誤配'), 'a link to another public page is still found');
  const own = await (await t.call('GET', '/' + encodeURIComponent('リゾーム'), { cookie: t.tok })).text();
  assert.ok(own.includes('.zz-mark') && own.includes('.zz-own'));
  const byTitle = seen.filter((q) => /FROM pages/.test(q) && /\btitle\b[^,]*(=|IN)/.test(q.split('WHERE')[1] || ''));
  assert.ok(byTitle.length >= 3, 'the settings css, the owner css and the linked titles were all asked for');
  for (const q of byTitle) {
    assert.ok(!/lower\(title\)/.test(q), 'lower(title) cannot use the index: ' + q);
    const plan = t.env.DB.raw.prepare('EXPLAIN QUERY PLAN ' + q).all().map((r) => r.detail).join(' | ');
    assert.match(plan, /SEARCH pages USING (COVERING )?INDEX pages_ptitle/, q + ' -> ' + plan);
  }
});
