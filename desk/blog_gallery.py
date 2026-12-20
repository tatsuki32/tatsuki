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
  python3 desk/blog_gallery.py tag [n]       Claude gives each photo 2-5 themes from THEMES and a few words (for the filters and search)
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
import urllib.parse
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
                        "pick": m.get("pick", ""), "memo": (m.get("memo") or "")[:MEMO_MAX], "people": m.get("people", ""),
                        "city": m.get("city") or city_of(place, blog._country(place)),
                        "themes": [t for t in (m.get("themes") or []) if t in THEME_LABEL], "words": m.get("words") or []})
    if changed:
        _save_meta(meta)
    out.sort(key=lambda x: (x["date"], x["time"], x["rel"]))
    return out


FFMPEG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "omnivoice", "engine", "gsv", "bin", "ffmpeg")
CLOCK_BOX = (0.18, 0.925, 0.135, 0.065)  # x, y, width, height of the "13:58:23" the camera burns in, as parts of the frame


def mask_clock(path):
    """Blocks out the time of day the camera prints in the bottom-left corner; the date stays (2026-12-20:
    a public time and place says where he is at what hour). Done on the unturned copy, where the corner is fixed."""
    r = subprocess.run(["sips", "-g", "pixelWidth", "-g", "pixelHeight", path], capture_output=True, text=True)
    nums = re.findall(r"pixel(?:Width|Height): (\d+)", r.stdout)
    if len(nums) != 2 or not os.path.exists(FFMPEG):
        return False
    w, h = int(nums[0]), int(nums[1])
    if not (w > h and abs(w / h - 4 / 3) < 0.02):  # not the camera's own landscape frame: the corner is unknown, so refuse
        return False
    bx, by, bw, bh = (int(w * CLOCK_BOX[0]), int(h * CLOCK_BOX[1]), int(w * CLOCK_BOX[2]), int(h * CLOCK_BOX[3]))
    tmp = path + ".mask.jpg"
    f = (f"[0]split[a][b];[b]crop={bw}:{bh}:{bx}:{by},scale=6:2:flags=area,scale={bw}:{bh}:flags=neighbor[c];"
         f"[a][c]overlay={bx}:{by}")
    r = subprocess.run([FFMPEG, "-v", "error", "-y", "-i", path, "-filter_complex", f, "-q:v", "3", tmp], capture_output=True, text=True)
    if r.returncode or not os.path.exists(tmp):
        return False
    os.replace(tmp, path)
    return True


def _copy(src, out, size, turn):
    """The web copy: the time of day blocked out, then turned `turn` degrees clockwise when the camera was held
    sideways (photos.json "rotate")."""
    if os.path.exists(out) and not os.path.exists(out + ".masked"):  # an old copy may already be turned: start again from the photo
        os.remove(out)
    fresh = not (os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(src))
    if not blog._web(src, out, size):
        return False
    if fresh:
        for mark in (".turned", ".masked"):
            if os.path.exists(out + mark):
                os.remove(out + mark)
    if not os.path.exists(out + ".masked"):
        if not mask_clock(out):
            return False  # never put up a photo whose time could still be read
        open(out + ".masked", "w").close()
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


# ---------- themes and words on each photo (2026-12-20: find photos by what is in them) ----------
# A fixed list of themes, so the same kind of photo always gets the same name and the chips stay few. Claude picks 2-5
# themes and up to 4 free words (バインミー, ヤシの木 ...). Search on the page also reads the other words of each theme,
# so 「自然」 finds 植物 and 森 too. "tagBy": "me" in photos.json keeps Claude off a photo's themes.
THEMES = [  # id, label, other words search should know
    ("landscape", "景色", "風景 眺め 絶景 けしき scenery view landscape"),
    ("sea", "海", "うみ 海辺 波 sea ocean"),
    ("beach", "ビーチ", "砂浜 浜辺 beach sand"),
    ("mountain", "山", "やま 高原 丘 mountain hill"),
    ("sky", "空", "そら 雲 sky cloud"),
    ("sunset", "夕日", "夕焼け 朝日 日の出 日没 sunset sunrise"),
    ("night", "夜", "よる 夜景 night"),
    ("water", "川・湖", "川 湖 池 滝 river lake"),
    ("nature", "自然", "しぜん nature 自然"),
    ("plants", "植物", "草 葉っぱ 緑 ヤシ plants green"),
    ("flowers", "花", "はな flower"),
    ("forest", "木・森", "木 森 林 tree forest"),
    ("animals", "動物", "犬 猫 鳥 牛 animal dog cat"),
    ("street", "街並み", "まち 街 町 通り street city town"),
    ("alley", "路地", "小道 裏道 alley"),
    ("building", "建物", "建築 ビル 家 building architecture"),
    ("temple", "寺・教会", "寺 お寺 教会 神社 temple church"),
    ("market", "市場", "マーケット いちば market"),
    ("stall", "屋台", "露店 ストリートフード stall"),
    ("food", "食べ物", "ご飯 料理 ごはん 食事 グルメ food meal"),
    ("drink", "飲み物", "コーヒー ドリンク ジュース ビール drink coffee"),
    ("cafe", "カフェ", "喫茶 cafe"),
    ("shop", "お店", "店 ショップ shop store"),
    ("stay", "宿", "ホテル ホステル ゲストハウス hotel hostel"),
    ("room", "部屋", "室内 インテリア room interior"),
    ("vehicle", "乗り物", "車 ボート 船 vehicle boat"),
    ("motorbike", "バイク", "スクーター motorbike scooter"),
    ("transit", "バス・電車", "バス 電車 駅 列車 bus train station"),
    ("road", "道", "道路 みち road"),
    ("moving", "移動中", "車窓 窓から 旅の途中 window"),
    ("sign", "看板・文字", "看板 文字 標識 sign"),
    ("life", "暮らし", "日常 生活 人々 daily life"),
    ("art", "アート", "壁画 絵 オブジェ art mural"),
    ("light", "光と影", "光 影 逆光 light shadow"),
    ("color", "色", "カラフル 鮮やか colorful"),
    ("emo", "エモい", "エモ ノスタルジー 懐かしい しみじみ nostalgic"),
    ("quiet", "静か", "しずか 落ち着く のんびり calm quiet"),
    ("lively", "にぎやか", "活気 人混み lively busy"),
    ("work", "仕事", "パソコン 作業 ノマド laptop work"),
    ("funny", "おもしろ", "変 ネタ 笑える funny"),
]
THEME_IDS = [t[0] for t in THEMES]
FAMILIES = [  # how the theme chips are grouped, so 40 names read as 5 short rows
    ("自然", "landscape sea beach mountain sky sunset water nature plants flowers forest animals"),
    ("街", "street alley building temple market shop sign art road"),
    ("食", "stall food drink cafe"),
    ("移動と宿", "vehicle motorbike transit moving stay room"),
    ("空気", "life night light color emo quiet lively work funny"),
]
THEME_LABEL = {t[0]: t[1] for t in THEMES}

TAG_SYSTEM = """You sort one travel photo from a small toy camera into themes so it can be found later.
- themes: 2 to 5 ids from the list, the ones that fit best (what is in the picture and its mood). The camera prints an
  orange date in a corner: ignore it.
- words: up to 4 short Japanese words for concrete things you can see that the themes do not say
  (例: バインミー, ヤシの木, 漁船, 噴水). No names of shops, streets or people. No words that just repeat a theme.
Themes: """ + ", ".join(f"{i} ({l})" for i, l, _ in THEMES)
TAG_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["themes", "words"],
              "properties": {"themes": {"type": "array", "items": {"type": "string", "enum": THEME_IDS}},
                             "words": {"type": "array", "items": {"type": "string"}}}}


def city_of(place, country):
    """The town in a place like 「ベトナム・ムイネー行きのバス」 → ムイネー. Empty when the place says no town."""
    rest = place[len(country):].lstrip("・ ") if country and place.startswith(country) else place.split("・", 1)[-1] if "・" in place else ""
    rest = re.split(r"行き|へ向かう|に向かう|から|への", rest)[0].strip("・ ")
    return rest


def tag(n=400):
    """Claude gives each photo its themes and a few words. Photos already done are skipped."""
    done = 0
    for p in scan():
        m = (_load(META, {}).get(p["rel"]) or {})
        if m.get("themes") is not None or m.get("tagBy") == "me" or done >= n:
            continue
        with open(p["small"], "rb") as f:
            b64 = base64.b64encode(f.read()).decode()
        try:
            got = _call(TAG_SYSTEM, TAG_SCHEMA, b64, f"Place: {p['place'] or '(not written)'}. Which themes?")
        except Exception as err:  # noqa: BLE001
            print(f"  {p['rel']}: {err}")
            continue
        with _LOCK:
            meta = _load(META, {})  # read again: he may have swiped in Desk meanwhile
            m = meta.setdefault(p["rel"], {})
            m["themes"] = [t for t in dict.fromkeys(got.get("themes") or []) if t in THEME_LABEL][:5]
            m["words"] = [re.sub(r"\s+", "", str(w))[:12] for w in (got.get("words") or []) if str(w).strip()][:4]
            _save_meta(meta)
        done += 1
        print(f"  {p['rel']}: {' '.join(THEME_LABEL[t] for t in m['themes'])} / {' '.join(m['words'])}")
    print(f"{done} photos got themes.")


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
                      "photos": [{"file": p["rel"], "web": p["id"], "date": p["date"], "clock": "", "place": p["place"],
                                  "cap": p["cap"], "title": p["title"], "memo": p["memo"], "src_big": p["big"], "src_small": p["small"]} for p in ps],
                      "cover": {"web": ps[len(ps) // 2]["id"]},
                      "start": ps[0]["date"], "end": ps[-1]["date"], "year": y, "flags": "".join(flag(c) for c in countries[:4]),
                      "places": sorted(set(pls))})
    books.sort(key=lambda b: b["id"], reverse=True)
    return books


def norm(text):
    """What search compares: same width, lower case, katakana as hiragana (so 「にゃちゃん」 finds ニャチャン)."""
    import unicodedata
    t = unicodedata.normalize("NFKC", str(text or "")).lower()
    return "".join(chr(ord(c) - 0x60) if "\u30a1" <= c <= "\u30f6" else c for c in t)


def search_text(p):
    syn = {t[0]: t[2] for t in THEMES}
    bits = [p["place"], p["city"], p["country"], p["memo"], " ".join(p["words"]), f"{int(p['date'][:4])}年{int(p['date'][5:7])}月"]
    bits += [THEME_LABEL[t] + " " + syn[t] for t in p["themes"]]
    return norm(" ".join(b for b in bits if b))


def related(photos):
    """Up to 6 photos close to each one: shared themes count most, then the same town, then the same month."""
    out = {}
    for p in photos:
        th, scored = set(p["themes"]), []
        for q in photos:
            if q is p:
                continue
            sc = 3 * len(th & set(q["themes"])) + (2 if p["city"] and q["city"] == p["city"] else 0) + (1 if q["date"][:7] == p["date"][:7] else 0)
            if sc >= 4:
                scored.append((sc, q["date"] + q["time"], q["id"]))
        out[p["id"]] = [x[2] for x in sorted(scored, reverse=True)[:6]]
    return out


def lb_item(p, href, rel=()):
    return {"src": f"/blog/albums/{p['date'][:7]}/{p['id']}.jpg", "title": "", "cap": p["memo"],  # only his own memo
            "when": day_ja(p["date"]), "place": p["place"], "flag": flag(p["country"]), "stamp": stamp(p["date"]),
            "href": href, "from": "この月を1枚ずつ見る", "kind": "month", "id": p["id"],
            "themes": [[t, THEME_LABEL[t]] for t in p["themes"]], "rel": list(rel)}


def _cell(p, i, e):
    return (f'<li data-year="{p["date"][:4]}" data-month="{p["date"][5:7]}" data-place="{e(p["country"])}" data-city="{e(p["city"])}" '
            f'data-theme="{" ".join(p["themes"])}" data-q="{e(search_text(p))}" data-t="{p["date"]}">'
            f'<a href="/blog/albums/{p["date"][:7]}/{p["id"]}.jpg" data-lb="{i}"><img src="/blog/albums/{p["date"][:7]}/{p["id"]}-s.jpg" '
            f'alt="{e(alt_of(p))}" loading="lazy" decoding="async"></a></li>')


def alt_of(p):
    th = "・".join(THEME_LABEL[t] for t in p["themes"][:3])
    return " ".join(x for x in (p["memo"], p["city"] or p["country"], day_ja(p["date"]), th) if x)


CAMERA = ("elecom-toy-camera", "ELECOM CMR-DTC01")  # the article about the camera, and the short name in the link


def camera_link():
    """'使ったカメラ：ELECOM CMR-DTC01 →' once the article is live (a draft must not be linked)."""
    live = getattr(sys.modules.get("__main__"), "LIVE", None) or blog.LIVE or set()
    if CAMERA[0] not in live:
        return ""
    return f'<p class="ph-cam">使ったカメラ：<a href="/blog/{CAMERA[0]}/">{CAMERA[1]}</a></p>'


def theme_covers(photos, limit=0):
    """[(theme, count, cover photo)] most used first. The cover is the newest photo whose first theme is this one,
    and two tiles do not share a cover when another photo can stand in (Google Photos' 'Things' tiles)."""
    counts = blog._count(t for p in photos for t in p["themes"])
    used, out = set(), []
    for t, n in counts[:limit or None]:
        cand = [p for p in reversed(photos) if t in p["themes"]]
        cand.sort(key=lambda p: (p["themes"].index(t) if t in p["themes"] else 9))  # stable: newest stays first in each rank
        cover = next((p for p in cand if p["id"] not in used), cand[0])
        used.add(cover["id"])
        out.append((t, n, cover))
    return out


def theme_tiles(photos, e, show=12, scope="all"):
    """Big picture tiles for the themes, with the name and count on the photo; the rest open with one button."""
    tiles = ""
    for i, (t, n, p) in enumerate(theme_covers(photos)):
        more = ' data-more hidden' if i >= show else ""
        tiles += (f'<li{more}><button type="button" class="th-tile" data-theme-pick="{t}" aria-pressed="false">'
                  f'<img src="/blog/albums/{p["date"][:7]}/{p["id"]}-s.jpg" alt="" loading="lazy" decoding="async">'
                  f'<span class="th-name">{e(THEME_LABEL[t])}</span><span class="th-n">{n}</span></button></li>')
    total = len(theme_covers(photos))
    btn = (f'<button type="button" class="th-more" aria-expanded="false">テーマを全部見る（{total}）</button>' if total > show else "")
    return f'<ul class="th-grid" data-scope="{scope}">{tiles}</ul>{btn}'


def month_cards(books, photos, e):
    """/blog/photos/months/: one card per month, a big cover and three small ones, to open or send."""
    by = {}
    for p in photos:
        by.setdefault(p["date"][:7], []).append(p)
    out = ""
    for b in books:
        ps = by.get(b["id"], [])
        if not ps:
            continue
        y, m = b["id"].split("-")
        picks = highlights(ps, 4)
        imgs = "".join(f'<img src="/blog/albums/{b["id"]}/{p["id"]}-s.jpg" alt="" loading="lazy" decoding="async">' for p in picks)
        th = "・".join(THEME_LABEL[t] for t, _ in blog._count(t for p in ps for t in p["themes"])[:3])
        out += (f'<li class="mc"><a class="mc-pics" href="/blog/photos/{b["id"]}/" aria-label="{int(y)}年{int(m)}月の写真">{imgs}</a>'
                f'<div class="mc-txt"><h2><a href="/blog/photos/{b["id"]}/"><span class="rec-m">{int(m)}</span><span class="rec-y">月 · {y}</span></a></h2>'
                f'<p>{b["flags"]} {e(b["place"])} · {len(ps)}枚</p><p class="mc-th">{e(th)}</p>'
                f'<p class="rec-links"><a class="rec-open" href="/blog/photos/{b["id"]}/">1枚ずつ見る</a>'
                f'<a class="rec-open" href="/blog/albums/{b["id"]}/#full">本で開く</a></p></div></li>')
    return out


def highlights(ps, n=5):
    """A few photos that show the month: one from each of its most used themes, spread over the days, memo first."""
    counts = [t for t, _ in blog._count(t for p in ps for t in p["themes"])]
    out, days = [], set()
    for t in counts:
        cand = [p for p in ps if p["themes"] and p["themes"][0] == t and p["id"] not in {x["id"] for x in out}]
        cand.sort(key=lambda p: (p["date"] in days, not p["memo"]))
        if cand:
            out.append(cand[0]); days.add(cand[0]["date"])
        if len(out) >= n:
            break
    for p in ps:  # a month with few themes still fills the row
        if len(out) >= n:
            break
        if p not in out:
            out.append(p)
    return sorted(out, key=lambda p: p["date"] + p["time"])


def month_nav(ym, all_months):
    ms = sorted(all_months)
    if ym not in ms:
        return ""
    i, out = ms.index(ym), ""
    if i > 0:
        y, m = ms[i - 1].split("-"); out += f'<a href="/blog/photos/{ms[i-1]}/">← {int(y)}年{int(m)}月</a>'
    out += '<a href="/blog/photos/months/">月の一覧</a>'
    if i < len(ms) - 1:
        y, m = ms[i + 1].split("-"); out += f'<a href="/blog/photos/{ms[i+1]}/">{int(y)}年{int(m)}月 →</a>'
    return f'<nav class="mo-nav" aria-label="ほかの月">{out}</nav>'


def months_page(photos, books):
    e = blog.e
    title = "月ごとの写真"
    main = f"""<main class="wrap rec"><p class="crumb"><a href="/blog/photos/">フォトギャラリー</a> › 月ごと</p>
<header class="rec-head"><p class="rec-kick">MONTHS</p><h1 class="art-h1">{title}</h1>
<p class="lead">ひと月ずつのページ。開くと、その月のピックアップとテーマ、撮った順の全部が並んでる。リンクをそのまま友達や家族に送れる。</p>
{camera_link()}{tabs("months")}</header>
<ul class="mc-list">{month_cards(books, photos, e)}</ul></main>"""
    return blog.shell(title, main, desc=f"三橋龍起の旅の写真を月ごとに。{len(books)}か月分。", url="/blog/photos/months/",
                      scripts=("deco.js", "ui.js", "photos.js"))


CUR = ' aria-current="page"'


def tabs(now):
    items = [("all", "/blog/photos/", "ならべて見る"), ("months", "/blog/photos/months/", "月ごと"), ("books", "/blog/albums/", "本で見る")]
    return ('<nav class="rec-tabs" aria-label="見かた">' +
            "".join(f'<a href="{h}"{CUR if k == now else ""}>{t}</a>' for k, h, t in items) + "</nav>")


def theme_chips(themes, e):
    """All themes as chips, grouped by family; the same filter row the tiles press."""
    n = dict(themes)
    b = ('<div class="ph-chips ph-themes" role="group" aria-label="テーマ" data-f="theme"><span class="ph-lab">テーマ</span>'
         '<button type="button" aria-pressed="true" data-v="">すべて <small></small></button>')
    for fam, ids in FAMILIES:
        got = [t for t in ids.split() if n.get(t)]
        if got:
            b += f'<span class="ph-fam">{fam}</span>' + "".join(
                f'<button type="button" aria-pressed="false" data-v="{t}">{e(THEME_LABEL[t])} <small>{n[t]}</small></button>' for t in got)
    return b + "</div>"


def photos_page(photos, books):
    e = blog.e
    title = "フォトギャラリー"
    if not photos:
        main = f"""<main class="wrap"><header class="rec-head"><p class="rec-kick">PHOTO GALLERY</p><h1 class="art-h1">{title}</h1>
<p class="lead">小さなカメラで撮った、そのままの毎日を置いていく場所。いま写真を準備中。</p></header></main>"""
        return blog.shell(title, main, desc="三橋龍起の旅の写真。", url="/blog/photos/", scripts=("deco.js", "ui.js", "photos.js"))
    rel = related(photos)
    order = list(reversed(photos))  # newest first
    index = {p["id"]: i for i, p in enumerate(order)}
    data = [lb_item(p, f"/blog/photos/{p['date'][:7]}/#{p['id']}", [index[x] for x in rel[p["id"]]]) for p in order]
    months, sections = {}, []
    for p in order:
        months.setdefault(p["date"][:7], []).append(p)
    for ym, ps in months.items():
        b = next(x for x in books if x["id"] == ym)
        cells = "".join(_cell(p, index[p["id"]], e) for p in ps)
        y, m = ym.split("-")
        sections.append(f'<section class="rec-month" data-ym="{ym}"><header class="rec-mh"><h2><span class="rec-m">{int(m)}</span>'
                        f'<span class="rec-y">月 · {y}</span></h2><p>{b["flags"]} {e(b["place"])}<small>{len(ps)}枚</small></p>'
                        f'<span class="rec-links"><a class="rec-open" href="/blog/photos/{ym}/">1枚ずつ見る</a>'
                        f'<a class="rec-open" href="/blog/albums/{ym}/#full">本で開く</a></span></header><ul class="rec-grid">{cells}</ul></section>')
    years = sorted(blog._count(p["date"][:4] for p in photos), reverse=True)
    places = blog._count(p["country"] for p in photos)
    cities = blog._count(p["city"] for p in photos if p["city"])
    themes = blog._count(t for p in photos for t in p["themes"])
    first = photos[0]["date"][:4]
    countries = len(places)

    def chips(name, label, items, fmt, extra=""):
        b = (f'<div class="ph-chips{extra}" role="group" aria-label="{label}" data-f="{name}"><span class="ph-lab">{label}</span>'
             f'<button type="button" aria-pressed="true" data-v="">すべて <small></small></button>')
        for k, n in items:
            b += f'<button type="button" aria-pressed="false" data-v="{e(k)}">{fmt(k)} <small>{n}</small></button>'
        return b + "</div>"
    filt = (chips("year", "年", years, lambda k: f"{k}年") +
            chips("month", "月", [(f"{k:02d}", 0) for k in range(1, 13)], lambda k: f"{int(k)}月") +
            chips("place", "国", places, lambda k: f"{flag(k)} {e(k)}".strip()) +
            chips("city", "街", cities, e) +
            theme_chips(themes, e))
    main = f"""<main class="wrap rec"><header class="rec-head"><p class="rec-kick">PHOTO GALLERY</p><h1 class="art-h1">{title}</h1>
<p class="lead">小さなカメラで撮った、そのままの毎日。押すと、いつ・どこで撮ったかが出てくる。月ごとに1冊の本にもなってる。</p>{camera_link()}
<p class="rec-sum">{first}年から <b>{len(photos):,}</b>枚 · <b>{countries}</b>か国 · <b>{len(cities)}</b>の街</p>
{tabs("all")}</header>
<section class="th-sec" aria-label="テーマ"><h2 class="th-h">どんな写真を撮ってるか</h2>{theme_tiles(photos, e)}</section>
<section class="ph-filter" aria-label="写真を絞る">
<div class="ph-search"><input id="ph-q" type="search" placeholder="さがす：海、夜、バインミー、ダラット…" aria-label="写真をさがす" enterkeyhint="search">
<div class="order" role="group" aria-label="並べ方"><button type="button" aria-pressed="true" data-sort="new">新しい順</button><button type="button" aria-pressed="false" data-sort="old">古い順</button></div></div>
{filt}</section>
<p class="ph-count" aria-live="polite"><b id="ph-n">{len(photos)}</b> 枚 <button type="button" class="ph-clear" hidden>絞り込みを外す</button>
<a class="ph-monthlink" hidden href="#">この月を1枚ずつ見る →</a></p>
<div id="ph-grid" class="rec-list">{"".join(sections)}</div>
<p class="rec-none" hidden>この組み合わせの写真はまだないよ。</p>
<script id="ph-data" type="application/json">{blog._js(data)}</script>
</main>"""
    return blog.shell(title, main, desc=f"三橋龍起が小さなカメラで撮った旅の写真。{first}年から{len(photos)}枚、{countries}か国・{len(cities)}の街。",
                      url="/blog/photos/", scripts=("deco.js", "ui.js", "photos.js"))


def month_page(ym, ps, book, all_months=()):
    """/blog/photos/<YYYY-MM>/: the month from top to bottom, one big photo per row, by day. Made to send to family."""
    e = blog.e
    y, m = ym.split("-")
    title = f"{int(y)}年{int(m)}月の写真"
    data, rows, day = [], "", ""
    for i, p in enumerate(ps):  # oldest first, like a diary
        data.append(lb_item(p, ""))
        if p["date"] != day:
            day = p["date"]
            where = "、".join(dict.fromkeys(q["city"] or q["country"] for q in ps if q["date"] == day and (q["city"] or q["country"])))
            rows += f'<h2 class="mo-day">{e(day_ja(day))}<small>{flag(p["country"])} {e(where)}</small></h2>'
        cap = f'<figcaption>{e(p["memo"])}</figcaption>' if p["memo"] else ""
        rows += (f'<figure class="mo-ph" id="{p["id"]}" data-theme="{" ".join(p["themes"])}"><a href="/blog/albums/{ym}/{p["id"]}.jpg" data-lb="{i}">'
                 f'<img src="/blog/albums/{ym}/{p["id"]}.jpg" alt="{e(alt_of(p))}" loading="lazy" decoding="async" width="1600" height="1200"></a>'
                 f'<span class="mo-when">{e(p["city"] or p["place"])}</span>{cap}</figure>')
    places = "、".join(dict.fromkeys(p["city"] or p["country"] for p in ps if p["city"] or p["country"]))
    idx = {p["id"]: i for i, p in enumerate(ps)}
    picks = "".join(f'<li><a href="#{p["id"]}" data-lb="{idx[p["id"]]}"><img src="/blog/albums/{ym}/{p["id"]}.jpg" alt="{e(alt_of(p))}" '
                    f'loading="lazy" decoding="async"></a></li>' for p in highlights(ps))
    share = ('<div class="mo-share"><button type="button" class="btn-ink mo-send" data-title="' + e(title) + '">この月を送る</button>'
             '<a class="mo-line" target="_blank" rel="noopener" href="https://social-plugins.line.me/lineit/share?url=' +
             urllib.parse.quote(f"{blog.BASE}/blog/photos/{ym}/", safe="") + '">LINEで送る</a></div>')
    main = f"""<main class="wrap mo"><p class="crumb"><a href="/blog/photos/">フォトギャラリー</a> › {int(y)}年{int(m)}月</p>
<header class="rec-head"><p class="rec-kick">{int(y)} · {int(m)}</p><h1 class="art-h1">{title}</h1>
<p class="lead">{book["flags"]} {e(places)} · {len(ps)}枚。</p>{camera_link()}{share}
<nav class="rec-tabs" aria-label="見かた"><a href="/blog/photos/">ならべて見る</a><a href="/blog/photos/months/">月ごと</a><a href="/blog/albums/{ym}/#full">本で見る</a></nav></header>
<section class="mo-pick" aria-label="ピックアップ"><div class="th-row"><h2 class="th-h">この月のピックアップ</h2><button type="button" class="mo-shuffle">ほかの写真にする</button></div>
<ul class="pk-grid">{picks}</ul></section>
<section class="th-sec" aria-label="テーマ"><h2 class="th-h">この月のテーマ</h2>{theme_tiles(ps, e, show=8, scope="month")}
<p class="mo-filter" hidden><span></span> <button type="button" class="ph-clear">全部に戻す</button></p></section>
<h2 class="th-h mo-all">撮った順に全部</h2>
<div class="mo-list">{rows}</div>
{share}{month_nav(ym, all_months)}
<script id="ph-data" type="application/json">{blog._js(data)}</script>
</main>"""
    cover = ps[len(ps) // 2]
    return blog.shell(title, main, desc=f"三橋龍起の{int(y)}年{int(m)}月の写真。{places}で撮った{len(ps)}枚。",
                      url=f"/blog/photos/{ym}/", image=f"{blog.BASE}/blog/albums/{ym}/{cover['id']}.jpg",
                      scripts=("deco.js", "ui.js", "photos.js"))


def home_strip(photos, n=8):
    """The newest photos for the blog's top page, next to the posts."""
    e = blog.e
    if not photos:
        return ""
    ps = list(reversed(photos))[:n]
    cells = "".join(f'<li><a href="/blog/photos/{p["date"][:7]}/#{p["id"]}"><img src="/blog/albums/{p["date"][:7]}/{p["id"]}-s.jpg" '
                    f'alt="{e(alt_of(p))}" loading="lazy" decoding="async"></a></li>' for p in ps)
    return (f'<section class="home-ph" aria-label="フォトギャラリー"><div class="sec-row"><h2 class="sec-h">フォトギャラリー</h2></div>'
            f'<ul class="home-ph-grid">{cells}</ul><p class="more"><a class="btn-ink" href="/blog/photos/">写真を全部見る（{len(photos)}枚）</a> '
            f'<a href="/blog/albums/">本で見る</a></p></section>')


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
    meta_th = {photo_id(rel): (m.get("themes") or [], m.get("city") or "") for rel, m in meta.items()}
    tags = {r["id"]: meta_th.get(r["id"], ([], ""))[0] for r in rows if r["pick"] == "yes"}
    changed = on != set(live.get("ids", [])) or memo != live.get("memo", {}) or tags != live.get("themes")  # new themes also need a publish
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
                "memo": {photo_id(p["rel"]): p["memo"] for p in on}, "themes": {photo_id(p["rel"]): p["themes"] for p in on}}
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
    elif argv[0] == "tag":
        tag(int(argv[1]) if len(argv) > 1 else 400)
    elif argv[0] == "remind":
        print(remind_tick(notify=False))
    elif argv[0] == "describe":
        describe(int(argv[1]) if len(argv) > 1 else 40)
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
