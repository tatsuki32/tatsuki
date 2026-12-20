#!/usr/bin/env python3
"""Tany Blog — the photo record (/blog/photos/) and the month books (/blog/albums/<YYYY-MM>/).

2026-12-19, the person's wish: the gallery is not the pictures pulled out of the posts any more. It is his own record:
the photos he takes with his small camera and puts here himself. Each photo has a date, a place and a few words on
what it shows. Every month becomes a photo book whose pages are the days.

  desk/data/blog/gallery/            put the photos here (any sub-folders). Not in the public repo.
    <folder>/                        a folder name can carry the place: "2025-11 マレーシア・ペナン島" → マレーシア・ペナン島
    places.json                      [{"from": "2025-11-08", "to": "2025-11-12", "place": "マレーシア・ペナン島"}]:
                                     the place by date, for a camera that writes no location
    photos.json                      per photo (key = path inside gallery/): date, time, place, title, cap, by, hide.
                                     He can write title / cap / place / hide by hand; "by": "me" keeps Claude off it.
    .web/<id>.jpg, <id>-s.jpg        the copies on the site: upright, no location or other data (1600 / 640 px)

  python3 desk/blog_gallery.py status        how many photos, how many still without words
  python3 desk/blog_gallery.py orient [n]    Claude says which way is up for photos not checked yet ("rotate" in photos.json)
  python3 desk/blog_gallery.py describe [n]  Claude looks at up to n photos with no words yet (default 40) and writes
                                             a short title and one or two lines on what is in them
  python3 desk/blog.py build                 builds the pages with the rest of the blog (deploy only when he asks)
"""
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import blog  # noqa: E402
import claude_max  # noqa: E402  Claude calls go through Claude Code (Max)
claude_max.install()

GALLERY = os.environ.get("BLOG_GALLERY_DIR") or os.path.join(blog.DATA, "gallery")  # a test folder can stand in
META = os.path.join(GALLERY, "photos.json")
PLACES = os.path.join(GALLERY, "places.json")
WEB = os.path.join(GALLERY, ".web")
MODEL = "claude-sonnet-5-5"
MEMO_MAX = 120  # his one-line memo under a photo; 120 characters is about 6 lines on an iPhone
WEEK = "月火水木金土日"

# country (as he writes it, the first part of a place) -> flag. Only for the flag on the chips; any other name works too.
FLAG_ISO = {
    "日本": "JP", "ベトナム": "VN", "マレーシア": "MY", "タイ": "TH", "シンガポール": "SG", "インドネシア": "ID", "フィリピン": "PH",
    "カンボジア": "KH", "ラオス": "LA", "ミャンマー": "MM", "台湾": "TW", "韓国": "KR", "中国": "CN", "香港": "HK", "マカオ": "MO",
    "モンゴル": "MN", "インド": "IN", "ネパール": "NP", "スリランカ": "LK", "バングラデシュ": "BD", "パキスタン": "PK",
    "キルギス": "KG", "カザフスタン": "KZ", "ウズベキスタン": "UZ", "タジキスタン": "TJ", "ジョージア": "GE", "アルメニア": "AM",
    "アゼルバイジャン": "AZ", "トルコ": "TR", "UAE": "AE", "アラブ首長国連邦": "AE", "ドバイ": "AE", "ヨルダン": "JO", "イスラエル": "IL",
    "エジプト": "EG", "モロッコ": "MA", "ケニア": "KE", "タンザニア": "TZ", "南アフリカ": "ZA", "エチオピア": "ET",
    "イギリス": "GB", "アイルランド": "IE", "フランス": "FR", "ドイツ": "DE", "オランダ": "NL", "ベルギー": "BE", "スイス": "CH",
    "オーストリア": "AT", "イタリア": "IT", "スペイン": "ES", "ポルトガル": "PT", "ギリシャ": "GR", "チェコ": "CZ", "ポーランド": "PL",
    "ハンガリー": "HU", "クロアチア": "HR", "セルビア": "RS", "ボスニア・ヘルツェゴビナ": "BA", "モンテネグロ": "ME", "アルバニア": "AL",
    "北マケドニア": "MK", "ブルガリア": "BG", "ルーマニア": "RO", "スロベニア": "SI", "スロバキア": "SK", "デンマーク": "DK",
    "スウェーデン": "SE", "ノルウェー": "NO", "フィンランド": "FI", "アイスランド": "IS", "エストニア": "EE", "ラトビア": "LV",
    "リトアニア": "LT", "ロシア": "RU", "ウクライナ": "UA", "アメリカ": "US", "カナダ": "CA", "メキシコ": "MX", "コスタリカ": "CR",
    "グアテマラ": "GT", "パナマ": "PA", "キューバ": "CU", "コロンビア": "CO", "ペルー": "PE", "ボリビア": "BO", "チリ": "CL",
    "アルゼンチン": "AR", "ブラジル": "BR", "エクアドル": "EC", "オーストラリア": "AU", "ニュージーランド": "NZ", "フィジー": "FJ",
}


def flag(country):
    iso = FLAG_ISO.get(country or "")
    return "".join(chr(0x1F1E6 + ord(c) - 65) for c in iso) if iso else ""


def _load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _save_meta(meta):
    os.makedirs(GALLERY, exist_ok=True)
    tmp = META + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, META)


def folder_place(rel):
    """The place a folder name carries: "2025-11 マレーシア・ペナン島" → "マレーシア・ペナン島". Plain names like "inbox" carry none."""
    parts = rel.replace("\\", "/").split("/")[:-1]
    for name in reversed(parts):
        if re.fullmatch(r"\d+[A-Za-z_]*", name):  # a camera's own folder: 100MEDIA, 101_ELEC
            continue
        n = re.sub(r"^[\d\s._\-年月日]+", "", name).strip()
        if n and n.lower() not in ("inbox", "dcim", "camera", "photos", "elecom", "upload", "uploads") and not re.fullmatch(r"[A-Za-z]*\d+[A-Za-z]*", n):
            return n
    return ""


def date_place(day, places):
    for p in places:
        if p.get("from", "") <= day <= (p.get("to") or p.get("from", "")):
            return p.get("place", "")
    return ""


def photo_id(rel):
    return hashlib.sha1(rel.encode("utf-8")).hexdigest()[:12]


def scan(make_copies=True):
    """Every photo in gallery/, oldest first, with its date, time, place and words. Makes the web copies."""
    if not os.path.isdir(GALLERY):
        return []
    meta, places = _load(META, {}), _load(PLACES, [])
    changed, out = False, []
    for root, dirs, files in os.walk(GALLERY):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in sorted(files):
            if name.startswith(".") or not name.lower().endswith(blog.PHOTO_EXT):
                continue
            path = os.path.join(root, name)
            rel = os.path.relpath(path, GALLERY).replace(os.sep, "/")
            m = meta.get(rel) or {}
            if m.get("hide"):
                continue
            if not m.get("date"):
                day, clock = blog._taken(path)
                m.update({"date": day, "time": clock[:5]})
                meta[rel], changed = m, True
            turn = int(m.get("rotate") or 0) % 360
            pid = photo_id(rel) + (f"r{turn}" if turn else "")
            big, small = os.path.join(WEB, pid + ".jpg"), os.path.join(WEB, pid + "-s.jpg")
            if make_copies and not (_copy(path, big, 1600, turn) and _copy(path, small, 640, turn)):
                continue
            if blog._screenshot(big if os.path.exists(big) else path):
                continue
            place = m.get("place") or folder_place(rel) or date_place(m["date"], places)
            out.append({"rel": rel, "id": pid, "path": path, "big": big, "small": small, "date": m["date"], "time": m.get("time", ""),
                        "place": place, "country": blog._country(place), "title": m.get("title", ""), "cap": m.get("cap", ""),
                        "scene": m.get("scene", ""), "by": m.get("by", ""), "hint": m.get("hint", ""), "rotate": m.get("rotate"),
                        "pick": m.get("pick", ""), "memo": (m.get("memo") or "")[:MEMO_MAX], "people": m.get("people", "")})
    if changed:
        _save_meta(meta)
    out.sort(key=lambda x: (x["date"], x["time"], x["rel"]))
    return out


def _copy(src, out, size, turn):
    """The web copy, turned `turn` degrees clockwise when the camera was held sideways (photos.json "rotate")."""
    if not blog._web(src, out, size):
        return False
    if turn and not os.path.exists(out + ".turned"):
        r = subprocess.run(["sips", "-r", str(turn), out], capture_output=True, text=True)
        if r.returncode:
            return False
        open(out + ".turned", "w").close()
    return True


# ---------- which way is up (the small camera writes no orientation) ----------

TURN_SYSTEM = """You look at one photo from a small toy camera that writes no orientation, so some photos are sideways or upside down.
Say how many degrees the picture must be turned clockwise so that it looks upright (sky up, people standing, text readable).
The camera prints an orange date in a corner of its own frame: ignore it, it says nothing about which way is up."""
TURN_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["turn"],
               "properties": {"turn": {"type": "integer", "enum": [0, 90, 180, 270]}}}


def _call(system, schema, b64, text, max_tokens=2000):
    body = {"model": MODEL, "max_tokens": max_tokens, "system": system,
            "output_config": {"format": {"type": "json_schema", "schema": schema}},
            "messages": [{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}},
                {"type": "text", "text": text}]}]}
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", method="POST", data=json.dumps(body).encode(),
                                 headers={"x-api-key": "max", "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        res = json.loads(r.read())
    return json.loads(next((b.get("text") for b in res.get("content", []) if b.get("type") == "text"), ""))


def orient(n=400):
    """Claude decides once per photo which way is up; a turned photo loses Claude's words so they are written again."""
    meta, done = _load(META, {}), 0
    for p in scan():
        m = meta.get(p["rel"]) or {}
        if "rotate" in m or done >= n:
            continue
        with open(p["small"], "rb") as f:
            b64 = base64.b64encode(f.read()).decode()
        try:
            turn = int(_call(TURN_SYSTEM, TURN_SCHEMA, b64, "Which way is up?").get("turn", 0))
        except Exception as err:  # noqa: BLE001
            print(f"  {p['rel']}: {err}")
            continue
        m["rotate"] = turn
        if turn and m.get("by") != "me":
            for k in ("title", "cap", "scene", "by"):
                m.pop(k, None)
        meta[p["rel"]] = m
        _save_meta(meta)
        done += 1
        print(f"  {p['rel']}: {turn}")
    print(f"{done} photos checked.")


# ---------- who is in it (2026-12-20: photos with people wait for him to swipe them in) ----------

PEOPLE_SYSTEM = """You look at one travel photo. Say whether a person is a subject of it.
- subject: someone's face or body is a main part of the picture (a selfie, a friend posing or sitting at the table, a person close up, even from the side or back).
- background: people are only small or far away, passers-by in a street, a crowd, riders on motorbikes in traffic.
- none: no people (posters and statues are not people).
who: a few English words on who is visible when it is subject (e.g. "two people selfie", "woman at table")."""
PEOPLE_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["people", "who"],
                 "properties": {"people": {"type": "string", "enum": ["subject", "background", "none"]}, "who": {"type": "string"}}}


def people_check(n=400):
    """A photo with a person as its subject goes back to waiting (pick "") until he decides on it himself."""
    meta, done = _load(META, {}), 0
    for p in scan():
        m = meta.get(p["rel"]) or {}
        if m.get("people") or m.get("by") == "me" or done >= n:
            continue
        with open(p["small"], "rb") as f:
            b64 = base64.b64encode(f.read()).decode()
        try:
            got = _call(PEOPLE_SYSTEM, PEOPLE_SCHEMA, b64, "Is a person a subject of this photo?")
        except Exception as err:  # noqa: BLE001
            print(f"  {p['rel']}: {err}")
            continue
        meta = _load(META, {})  # read again: he may have swiped in Desk meanwhile
        m = meta.get(p["rel"]) or {}
        m["people"] = got.get("people", "none")
        if m["people"] == "subject" and not m.get("pickBy"):
            m["pick"] = ""
        meta[p["rel"]] = m
        _save_meta(meta)
        done += 1
        print(f"  {p['rel']}: {m['people']} {got.get('who', '')}")
    print(f"{done} photos checked.")


# ---------- the words on each photo (Claude looks at it) ----------

SYSTEM = """You write the short caption under one photo in Tatsuki's travel photo record on his blog.
You get the photo, the date and time it was taken, the place if he wrote it, and sometimes his own short note.
Write in Japanese, in his casual spoken voice (〜だね、〜じゃん、めちゃくちゃ are fine; no です・ます, no AI phrases).
- title: what this is, 4 to 16 characters (例: 夜の屋台街, 朝の港, 宿の窓から).
- cap: one or two short sentences on what is in the picture and what kind of place it looks like. Say only what you can
  see, plus the date/place you were given. Do not invent names of shops, streets or people, or what he felt.
- scene: 2 to 8 characters for the kind of place (例: 屋台街, 海辺, 山道, カフェ, 駅, 市場, 宿).
The date and place are shown right next to your words, so do not start with them or repeat them; talk about the picture.
If the photo is too dark or blurred to tell, say that plainly in cap."""

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["title", "cap", "scene"],
          "properties": {"title": {"type": "string"}, "cap": {"type": "string"}, "scene": {"type": "string"}}}


def _ask(photo):
    with open(photo["small"], "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    when = f"{photo['date']} {photo['time']}".strip()
    text = f"Taken: {when}\nPlace: {photo['place'] or '(not written)'}"
    if photo.get("hint"):
        text += f"\nHis own note when sorting the photos: {photo['hint']}"
    body = {"model": MODEL, "max_tokens": 2000, "system": SYSTEM,
            "output_config": {"format": {"type": "json_schema", "schema": SCHEMA}},
            "messages": [{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}},
                {"type": "text", "text": text}]}]}
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", method="POST", data=json.dumps(body).encode(),
                                 headers={"x-api-key": "max", "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        res = json.loads(r.read())
    out = next((b.get("text") for b in res.get("content", []) if b.get("type") == "text"), "")
    got = json.loads(out)
    return {k: re.sub(r"\s+", " ", str(got.get(k, ""))).strip()[:n] for k, n in (("title", 24), ("cap", 160), ("scene", 12))}


def describe(n=40):
    photos = [p for p in scan() if not p["cap"] and p["by"] != "me"]
    meta, done = _load(META, {}), 0
    for p in photos[:n]:
        try:
            words = _ask(p)
        except Exception as err:  # noqa: BLE001 — one photo failing must not stop the rest; tried again next time
            print(f"  {p['rel']}: {err}")
            continue
        m = meta.setdefault(p["rel"], {})
        m.update(words)
        m["by"] = "claude"
        done += 1
        _save_meta(meta)
        print(f"  {p['rel']}: {words['title']} — {words['cap']}")
    print(f"{done} photos got words. {max(0, len(photos) - done)} still without.")


def status():
    ps = scan(make_copies=False)
    print(json.dumps({"folder": GALLERY, "photos": len(ps), "noWords": sum(1 for p in ps if not p["cap"]),
                      "noPlace": sum(1 for p in ps if not p["place"]),
                      "months": sorted({p["date"][:7] for p in ps})}, ensure_ascii=False, indent=1))


# ---------- the pages ----------

def day_ja(d, clock=""):
    try:
        y, m, dd = d.split("-")
        s = f"{int(y)}年{int(m)}月{int(dd)}日（{WEEK[date.fromisoformat(d).weekday()]}）"
    except ValueError:
        s = d
    return f"{s} {clock}".strip()


def stamp(d):
    """The orange date a film camera prints in the corner: '25 11 10."""
    try:
        y, m, dd = d.split("-")
        return f"'{y[2:]} {int(m)} {int(dd)}"
    except ValueError:
        return ""


def month_books(photos):
    """One book per month, in the same shape as a hand-made album (blog.album_page draws it)."""
    by = {}
    for p in photos:
        by.setdefault(p["date"][:7], []).append(p)
    books = []
    for ym, ps in by.items():
        y, m = ym.split("-")
        countries = [c for c, _ in blog._count(p["country"] for p in ps)]
        pls = [x["place"] for x in ps if x["place"]]
        books.append({"id": ym, "dir": "", "title": f"{int(y)}年{int(m)}月", "note": "", "kind": "month",
                      "place": "、".join(countries[:3]) + (" ほか" if len(countries) > 3 else ""),
                      "photos": [{"file": p["rel"], "web": p["id"], "date": p["date"], "clock": p["time"], "place": p["place"],
                                  "cap": p["cap"], "title": p["title"], "memo": p["memo"], "src_big": p["big"], "src_small": p["small"]} for p in ps],
                      "cover": {"web": ps[len(ps) // 2]["id"]},
                      "start": ps[0]["date"], "end": ps[-1]["date"], "year": y, "flags": "".join(flag(c) for c in countries[:4]),
                      "places": sorted(set(pls))})
    books.sort(key=lambda b: b["id"], reverse=True)
    return books


def lb_item(p, href):
    return {"src": f"/blog/albums/{p['date'][:7]}/{p['id']}.jpg", "title": "", "cap": p["memo"],  # only his own memo
            "when": day_ja(p["date"], p["time"]), "place": p["place"], "flag": flag(p["country"]), "stamp": stamp(p["date"]),
            "href": href, "from": "この日のページを開く", "kind": "month"}


def photos_page(photos, books):
    e = blog.e
    if not photos:
        main = """<main class="wrap"><header class="rec-head"><p class="rec-kick">PHOTO RECORD</p><h1 class="art-h1">旅の記録</h1>
<p class="lead">小さなカメラで撮った、そのままの毎日を置いていく場所。いま写真を準備中。</p></header></main>"""
        return blog.shell("旅の記録", main, desc="三橋龍起の旅の写真の記録。", url="/blog/photos/", scripts=("deco.js", "ui.js", "photos.js"))
    page_of = {}
    for b in books:
        for k, pg in enumerate(blog._book_pages(b), 1):
            for x in pg:
                page_of[x["web"]] = (b["id"], k)
    data, sections, i = [], [], 0
    months = {}
    for p in reversed(photos):  # newest month first, inside a month in the order taken
        months.setdefault(p["date"][:7], []).append(p)
    for ym in months:
        months[ym].reverse()
    for ym, ps in months.items():
        b = next(x for x in books if x["id"] == ym)
        cells = ""
        for p in ps:
            bid, k = page_of.get(p["id"], (ym, 1))
            data.append(lb_item(p, f"/blog/albums/{bid}/#p{k}"))
            cells += (f'<li data-year="{p["date"][:4]}" data-month="{p["date"][5:7]}" data-place="{e(p["country"])}">'
                      f'<a href="/blog/albums/{ym}/{p["id"]}.jpg" data-lb="{i}"><img src="/blog/albums/{ym}/{p["id"]}-s.jpg" '
                      f'alt="{e(p["title"] or p["cap"] or day_ja(p["date"]))}" loading="lazy" decoding="async"></a></li>')
            i += 1
        y, m = ym.split("-")
        sections.append(f'<section class="rec-month" data-ym="{ym}"><header class="rec-mh"><h2><span class="rec-m">{int(m)}</span>'
                        f'<span class="rec-y">月 · {y}</span></h2><p>{b["flags"]} {e(b["place"])}<small>{len(ps)}枚</small></p>'
                        f'<a class="rec-open" href="/blog/albums/{ym}/#full">本で開く</a></header><ul class="rec-grid">{cells}</ul></section>')
    years = sorted(blog._count(p["date"][:4] for p in photos), reverse=True)
    places = blog._count(p["country"] for p in photos)
    first = photos[0]["date"][:4]
    countries = len([c for c, _ in places])
    def chips(name, label, items, fmt):
        b = f'<div class="ph-chips" role="group" aria-label="{label}" data-f="{name}"><span class="ph-lab">{label}</span><button type="button" aria-pressed="true" data-v="">すべて <small></small></button>'
        for k, n in items:
            b += f'<button type="button" aria-pressed="false" data-v="{e(k)}">{fmt(k)} <small>{n}</small></button>'
        return b + "</div>"
    month_chips = chips("month", "月", [(f"{k:02d}", 0) for k in range(1, 13)], lambda k: f"{int(k)}月")
    filt = (chips("year", "年", years, lambda k: f"{k}年") + month_chips +
            chips("place", "国", places, lambda k: f"{flag(k)} {e(k)}".strip()))
    main = f"""<main class="wrap rec"><header class="rec-head"><p class="rec-kick">PHOTO RECORD</p><h1 class="art-h1">旅の記録</h1>
<p class="lead">小さなカメラで撮った、そのままの毎日。押すと、いつ・どこで撮ったかが出てくる。月ごとに1冊の本にもなってる。</p>
<p class="rec-sum">{first}年から <b>{len(photos):,}</b>枚 · <b>{countries}</b>か国</p>
<nav class="rec-tabs" aria-label="見かた"><a aria-current="page" href="/blog/photos/">ならべて見る</a><a href="/blog/albums/">本で見る</a></nav></header>
<section class="ph-filter" aria-label="写真を絞る">{filt}</section>
<p class="ph-count" aria-live="polite"><b id="ph-n">{len(photos)}</b> 枚 <button type="button" class="ph-clear" hidden>絞り込みを外す</button></p>
<div id="ph-grid" class="rec-list">{"".join(sections)}</div>
<p class="rec-none" hidden>この組み合わせの写真はまだないよ。</p>
<script id="ph-data" type="application/json">{blog._js(data)}</script>
</main>"""
    return blog.shell("旅の記録", main, desc=f"三橋龍起が小さなカメラで撮った旅の写真の記録。{first}年から{len(photos)}枚、{countries}か国。",
                      url="/blog/photos/", scripts=("deco.js", "ui.js", "photos.js"))


def build(out_dir):
    """Copies the photos into /blog/albums/<YYYY-MM>/ and writes the record page and the month books.
    Returns (urls, number of photos, month books) so blog.build_photos can put them on the shelf and in the sitemap."""
    photos = [p for p in scan() if p["pick"] == "yes"]  # only the photos he swiped in (2026-12-20)
    books = month_books(photos)
    keep = {b["id"]: {x["web"] + suf + ".jpg" for x in b["photos"] for suf in ("", "-s")} for b in books}
    root = os.path.join(out_dir, "albums")
    for ym in os.listdir(root) if os.path.isdir(root) else []:  # a photo he took out must not stay reachable by its address
        if re.fullmatch(r"\d{4}-\d{2}", ym):
            for name in os.listdir(os.path.join(root, ym)):
                if name.endswith(".jpg") and name not in keep.get(ym, set()):
                    os.remove(os.path.join(root, ym, name))
    for b in books:
        dst = os.path.join(out_dir, "albums", b["id"])
        os.makedirs(dst, exist_ok=True)
        for x in b["photos"]:
            shutil.copy2(x["src_big"], os.path.join(dst, x["web"] + ".jpg"))
            shutil.copy2(x["src_small"], os.path.join(dst, x["web"] + "-s.jpg"))
    return photos, books


# ---------- Desk: he swipes each photo in or out and writes a memo (#gallery, 2026-12-20) ----------

import threading  # noqa: E402
import time  # noqa: E402

_LOCK = threading.Lock()
PUB = {"running": False, "at": "", "error": "", "count": 0}


def desk_view():
    """Every photo with its state. Waiting ones first, oldest first, so similar shots come one after another."""
    meta = _load(META, {})
    rows = []
    for p in scan(make_copies=False):
        m = meta.get(p["rel"]) or {}
        rows.append({"id": photo_id(p["rel"]), "img": p["id"], "date": p["date"], "time": p["time"], "place": p["place"],
                     "flag": flag(p["country"]), "pick": p["pick"], "memo": p["memo"], "people": p["people"],
                     "hint": p["hint"], "pickAt": m.get("pickAt", "")})
    live = _load(os.path.join(GALLERY, ".published.json"), {})
    on = {r["id"] for r in rows if r["pick"] == "yes"}
    memo = {r["id"]: r["memo"] for r in rows if r["pick"] == "yes"}
    changed = on != set(live.get("ids", [])) or memo != live.get("memo", {})
    return {"photos": rows, "memoMax": MEMO_MAX, "publish": dict(PUB), "changed": changed, "publishedAt": live.get("at", "")}


def desk_put(pid, rec):
    """pick: yes / no / "" (back to waiting); memo: up to MEMO_MAX characters, empty shows nothing on the blog."""
    with _LOCK:
        meta = _load(META, {})
        rel = next((r for r in meta if photo_id(r) == pid), None)
        if rel is None:
            for p in scan(make_copies=False):
                if photo_id(p["rel"]) == pid:
                    rel = p["rel"]
            if rel is None:
                return 404, {"error": "no such photo"}
        m = meta.setdefault(rel, {})
        if "pick" in rec:
            if rec["pick"] not in ("yes", "no", ""):
                return 400, {"error": "pick is yes, no or empty"}
            m["pick"], m["pickBy"], m["pickAt"] = rec["pick"], "me", time.strftime("%Y-%m-%dT%H:%M:%S")
        if "memo" in rec:
            memo = re.sub(r"\s+", " ", str(rec["memo"] or "")).strip()
            if len(memo) > MEMO_MAX:
                return 400, {"error": f"memo is up to {MEMO_MAX} characters"}
            m["memo"] = memo
        _save_meta(meta)
        return 200, {"ok": True, "pick": m.get("pick", ""), "memo": m.get("memo", "")}


def desk_photo(name):
    """The small or big web copy (no location in it). Only names made by scan()."""
    if not re.fullmatch(r"[0-9a-f]{12}(r\d+)?(-s)?\.jpg", name):
        return None
    path = os.path.join(WEB, name)
    return path if os.path.exists(path) else None


def _publish():
    root = os.path.dirname(os.path.abspath(__file__))
    try:
        for step in (() if os.environ.get("BLOG_GALLERY_DIR") else ("build", "deploy")):  # a test folder never goes on tany.im
            r = subprocess.run([sys.executable, os.path.join(root, "blog.py"), step], capture_output=True, text=True, timeout=900)
            if r.returncode:
                raise RuntimeError((r.stderr or r.stdout).strip().splitlines()[-1:][0] if (r.stderr or r.stdout).strip() else f"{step} failed")
        on = [p for p in scan(make_copies=False) if p["pick"] == "yes"]
        live = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "ids": [photo_id(p["rel"]) for p in on],
                "memo": {photo_id(p["rel"]): p["memo"] for p in on}}
        with open(os.path.join(GALLERY, ".published.json"), "w", encoding="utf-8") as f:
            json.dump(live, f, ensure_ascii=False)
        PUB.update(error="", count=len(on), at=live["at"])
    except Exception as err:  # noqa: BLE001 — shown in Desk; the site stays as it was
        PUB["error"] = str(err)[:200]
    finally:
        PUB["running"] = False


def desk_publish():
    """He pressed Publish: build the blog and put it on tany.im (the press is his yes)."""
    if PUB["running"]:
        return 200, {"publish": dict(PUB)}
    PUB.update(running=True, error="")
    threading.Thread(target=_publish, daemon=True).start()
    return 200, {"publish": dict(PUB)}


# ---------- the reminder: photos waiting for him → one Desk task, now and then (2026-12-20) ----------
# He picks on the Desk, not on the phone. When Claude has put photos in and they wait for his swipe (or picked ones wait
# for Publish), one task "Pick blog photos" sits in Today (and the menu bar and the morning Telegram) with a Mac
# notification. At most once every REMIND_DAYS days, only on work days (Mon, Tue, Thu, Fri: picking is editing, and
# rest days are Wed, Sat, Sun). When nothing waits, the task closes by itself.

REMIND = os.path.join(GALLERY, ".remind.json")
REMIND_DAYS = 3
WORK_DAYS = (0, 1, 3, 4)  # Monday=0


def waiting_now():
    """(photos waiting for a swipe, picked-or-memo changes not on the blog yet)."""
    v = desk_view()
    return sum(1 for p in v["photos"] if p["pick"] == ""), bool(v["changed"])


def remind_plan(waiting, changed, open_task, last_at, now):
    """What to do: ("add", title) / ("retitle", title) / ("close", None) / (None, None). Pure, for the tests."""
    if not waiting and not changed:
        return ("close", None) if open_task else (None, None)
    title = f"Pick blog photos: {waiting} waiting" if waiting else "Publish the photos you picked"
    if open_task:
        return ("retitle", title) if open_task.get("title") != title else (None, None)
    if now.weekday() not in WORK_DAYS or not (8 <= now.hour < 15):
        return (None, None)
    if last_at and (now.timestamp() - last_at) < REMIND_DAYS * 86400:
        return (None, None)
    return ("add", title)


def remind_tick(now=None, notify=True):
    from datetime import datetime
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from lifeos.lib import tasks  # noqa: E402
    now = now or datetime.now()
    waiting, changed = waiting_now()
    st = _load(REMIND, {})
    open_task = next((t for t in tasks.open_tasks() if t.get("source") == "gallery"), None)
    act, title = remind_plan(waiting, changed, open_task, st.get("at", 0), now)
    if act == "close":
        tasks.done(open_task["id"])
    elif act == "retitle":
        tasks.update(open_task["id"], title=title)
    elif act == "add":
        noon = int(now.replace(hour=12, minute=0, second=0, microsecond=0).timestamp() * 1000)
        tasks.add(title, due=noon, source="gallery", source_ref="pick",
                  note="Desk → Photo Picker (http://localhost:4747/#gallery): swipe right to put a photo on the blog, "
                       "left to leave it out, then Publish. This closes by itself when nothing waits.")
        with open(REMIND, "w", encoding="utf-8") as f:
            json.dump({"at": now.timestamp()}, f)
        if notify:
            import notify as mac  # noqa: E402
            mac.show_mac({"title": title, "body": "Open Photo Picker on the Desk", "tier": "now"}, sound=False)
    return act


def watch():
    """Server thread (4747 only): every 30 minutes."""
    time.sleep(120)
    while True:
        try:
            remind_tick()
        except Exception:  # noqa: BLE001 — a missed reminder is fine; try again next time
            pass
        time.sleep(1800)


def main(argv):
    if not argv or argv[0] == "status":
        status()
    elif argv[0] == "orient":
        orient(int(argv[1]) if len(argv) > 1 else 400)
    elif argv[0] == "people":
        people_check(int(argv[1]) if len(argv) > 1 else 400)
    elif argv[0] == "remind":
        print(remind_tick(notify=False))
    elif argv[0] == "describe":
        describe(int(argv[1]) if len(argv) > 1 else 40)
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
