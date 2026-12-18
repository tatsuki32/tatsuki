"""AI Tatsuki: a 3-minute talk in Tatsuki's own voice every evening (2026-12-01; requirements BJ8zt18RrahrufMCLKbgD2).

Each weekday has a big topic (Mon money, Tue body and diet, Wed life and habits, Thu worries, Fri career and work,
Sat life and happiness, Sun the week). At 19:00 (the Mac's clock) the Desk:
  1. gathers today's and yesterday's records (daily_mail.gather: tasks done, time, study, body, money, screen time; on
     Sunday the whole week) and the mind notes close to the topic (aitatsuki_mind),
  2. asks Claude (Sonnet 5.5) for a spoken script of about 3 minutes, in short Japanese sentences, numbers from the
     records only,
  3. says every sentence in the trained voice (GPT-SoVITS) on this Mac and checks each take with whisper: a take whose
     words do not match the script is made again with another seed (up to 3 takes, the best kept), so no sentence is
     garbled; then joins them with natural pauses, evens the loudness and writes one MP3 (about 1.5 MB),
  4. puts the MP3 in the Google Drive folder "AI Tatsuki daily" (drive.file, the Should we meet? connection;
     anyone with the link can play it) and, at 20:30, one mail with the link in his own Gmail inbox
     (messages.import: nothing is sent). One mail a day. After 21:30 nothing is made (bedtime).
Tatsuki said (2026-12-01) that a natural, unbroken voice matters more than a video, so the MP3 comes first; the 3D
video can be put on top later.

Only the summary of the records goes to Claude. Data: desk/data/aitatsuki/daily/ (out of every backup):
  settings.json  {"on": true, "topics": {"0".."6": topic}}
  <day>/script.json, <day>/talk.mp3      kept 30 days on the Mac (the Drive copy stays)
  state.json     {"<day>": {"made", "drive": {id, url}, "mailed", "error", "tries", "at"}}

  python3 desk/aitatsuki_daily.py script [day]|make [day]|deliver [day]|status
"""
import base64
import datetime
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import wave
sys.path.append(os.path.dirname(os.path.abspath(__file__))) if os.path.dirname(os.path.abspath(__file__)) not in sys.path else None
import claude_max  # noqa: E402  Claude calls go through Claude Code (Max), not the paid API (2026-12-18)
claude_max.install()

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
import aitatsuki  # noqa: E402
import aitatsuki_mind  # noqa: E402

DATA = os.path.join(aitatsuki.DATA, "daily")
FFMPEG = os.path.join(ROOT, "omnivoice", "engine", "gsv", "bin", "ffmpeg")
API = "https://api.anthropic.com/v1/messages"
MODEL = "claude-sonnet-5-5"
PRICE = (2.0, 10.0)
FOLDER = "AI Tatsuki daily"
START = (19, 0)       # making starts
DELIVER = (20, 30)    # the mail goes in
STOP = (21, 30)       # bedtime: nothing after this
KEEP_DAYS = 30
RATE = 32000
TAKES = 3
SPEED = 1.35          # played faster, pitch kept (atempo); Tatsuki found 1.0 slow (2026-12-01)
GOOD = 0.72           # how close whisper's words must be to the script for a take to pass
TOPICS = {"0": "お金", "1": "体とダイエット", "2": "生活と習慣", "3": "悩み", "4": "キャリアと仕事", "5": "人生と幸せ", "6": "1週間の振り返り"}
WEEK = "月火水木金土日"
_lock = threading.Lock()
_job = {"running": False, "step": "", "error": None, "day": None}


class DailyError(Exception):
    pass


def _read(path, default):
    return aitatsuki._read_json(path, default)


def _write(path, value):
    aitatsuki._write_json(path, value)


def _p(*parts):
    return os.path.join(DATA, *parts)


def speed():
    try:
        return max(1.0, min(1.8, float(_read(_p("settings.json"), {}).get("speed", SPEED))))
    except (TypeError, ValueError):
        return SPEED


def settings():
    s = _read(_p("settings.json"), {})
    topics = dict(TOPICS)
    topics.update({k: str(v)[:40] for k, v in (s.get("topics") or {}).items() if k in TOPICS and str(v).strip()})
    return {"on": s.get("on", True) is not False, "topics": topics}


def put_settings(rec):
    s = _read(_p("settings.json"), {})
    if "on" in rec:
        s["on"] = bool(rec["on"])
    if isinstance(rec.get("topics"), dict):
        t = s.get("topics") or {}
        for k, v in rec["topics"].items():
            if k in TOPICS:
                t[k] = " ".join(str(v or "").split())[:40]
        s["topics"] = t
    _write(_p("settings.json"), s)
    return 200, view()


def state():
    return _read(_p("state.json"), {})


def _mark(day, **kw):
    with _lock:
        st = state()
        st.setdefault(day, {}).update(kw)
        cutoff = (datetime.date.today() - datetime.timedelta(days=90)).isoformat()
        st = {k: v for k, v in st.items() if k >= cutoff}
        _write(_p("state.json"), st)


def topic_of(day):
    return settings()["topics"][str(datetime.date.fromisoformat(day).weekday())]


# ---------- 1. what happened ----------

def facts(day):
    """A short plain summary of the records for the script. Only numbers and titles the Desk keeps."""
    import daily_mail
    d = datetime.date.fromisoformat(day)
    wd = d.weekday()
    days = [d - datetime.timedelta(days=i) for i in range(7 if wd == 6 else 2)]
    out = []
    for x in days:
        g = daily_mail.gather(x.isoformat())
        b, t, f, m, s = g["body"], g["tasks"], g["focus"], g["money"], g["screen"]
        line = [f"## {x.isoformat()}（{WEEK[x.weekday()]}）" + ("＝今日（19時まで）" if x == d else "")]
        line.append(f"終わったタスク {t['count']}件（返信 {t['replies']}件）: " + " / ".join(t["titles"][:8]))
        line.append(f"勉強 {f['study']}分、計った作業 {f['tracked']}分")
        if b.get("steps") is not None:
            line.append(f"歩数 {b['steps']}")
        if b.get("kcal") is not None:
            line.append(f"食事 {b['kcal']}キロカロリー、たんぱく質 {b.get('protein')}g")
        if b.get("sleep"):
            line.append(f"この日の夜の睡眠 {round(b['sleep']['min'] / 60, 1)}時間")
        if m:
            line.append(f"使ったお金 {round(m['usd'])}ドル（{m['count']}件）: " + ", ".join(f"{c.get('category') or c.get('name') or ''}" for c in (m.get("top") or []) if isinstance(c, dict)))
        if s:
            line.append(f"Mac の画面時間 {round(s['sec'] / 3600, 1)}時間（多いアプリ: " + ", ".join(n for n, _ in s["top"]) + "）")
        out.append("\n".join(line))
    return "\n\n".join(out)


def mind_bits(topic):
    note = aitatsuki_mind.note()
    hits = aitatsuki_mind.search(topic + " " + topic, n=8)
    return (note[:4000] if note else "") + ("\n\n関係ありそうな前の言葉:\n" + "\n".join(
        f"- {e['day']} {e['topic']}: {e['text']}" + (f"「{e['quote']}」" if e.get("quote") else "") for e in hits) if hits else "")


# ---------- 2. the script ----------

SYSTEM = """You write a 3-minute spoken monologue that Tatsuki listens to before bed. A speech engine reads it in his own voice,
so it must sound like Tatsuki himself thinking out loud about his day, the way he really talks: 俺, casual, warm, a little rambling but clear.
Study the samples of how he talks (his own typed and spoken words) and the persona note, and copy his rhythm and his habits
(for example なんかさ, 〜じゃん, 〜だよね, 〜かも, 〜って感じ, だからさ), without overdoing any one of them.
Shape, as one flowing talk (not a list of topics): what happened today and yesterday, told with a bit of feeling and why it mattered;
then today's topic, thought through from the records and his earlier words, with one honest observation about himself;
one small concrete thing to try tomorrow; a question he leaves himself; a short, natural ending (no formal good night speech).
Sentences: natural spoken length, usually 30 to 80 characters, joined with 〜けど、〜から、〜し、 like real speech; vary the length.
Rules for the sound (the engine reads Japanese only):
- Japanese only. Write English words in katakana (Mac → マック). No symbols, no emoji, no brackets, no lists, no quotation marks.
- Numbers as digits with Japanese units (3時間, 8000歩, 20ドル), rounded, only numbers that are in the records.
- About 1300 to 1500 characters in all (it is played a little fast, so this is about 3 minutes).
- Facts about his life only when the records or notes say them; no guesses. Never blame himself harshly. No medical or investment advice.
Return JSON: title (Japanese, under 20 characters), summary (3 short Japanese lines for the mail), sentences (the talk, in order)."""

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["title", "summary", "sentences"], "properties": {
    "title": {"type": "string"}, "summary": {"type": "array", "items": {"type": "string"}},
    "sentences": {"type": "array", "items": {"type": "string"}}}}


def _ask(user):
    import lifelog
    key = lifelog.api_key()
    if not key:
        raise DailyError("No Anthropic API key on this Mac")
    body = {"model": MODEL, "max_tokens": 8000, "system": SYSTEM, "messages": [{"role": "user", "content": user}],
            "output_config": {"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}}}
    req = urllib.request.Request(API, data=json.dumps(body).encode(), headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json", "user-agent": "tatsuki-desk"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            res = json.load(r)
    except urllib.error.HTTPError as e:
        raise DailyError(f"Claude is not available ({e.code})") from None
    except (OSError, ValueError):
        raise DailyError("Couldn't reach Claude") from None
    u = res.get("usage") or {}
    usd = ((u.get("input_tokens") or 0) * PRICE[0] + (u.get("output_tokens") or 0) * PRICE[1]) / 1e6
    text = "".join(b.get("text", "") for b in res.get("content") or [] if b.get("type") == "text")
    try:
        return json.loads(text), usd
    except ValueError:
        raise DailyError("Claude's script could not be read") from None


KANA = {"google chrome": "グーグルクローム", "chrome": "クローム", "mac": "マック", "claude": "クロード", "finder": "ファインダー",
        "youtube": "ユーチューブ", "desk": "デスク", "safari": "サファリ", "wise": "ワイズ", "zoom": "ズーム", "instagram": "インスタ",
        "line": "ライン", "anki": "アンキ", "gmail": "ジーメール", "google": "グーグル", "slack": "スラック", "notion": "ノーション",
        "terminal": "ターミナル", "whatsapp": "ワッツアップ", "telegram": "テレグラム", "iphone": "アイフォン", "tiktok": "ティックトック"}
LETTERS = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "エー ビー シー ディー イー エフ ジー エイチ アイ ジェー ケー エル エム エヌ オー ピー キュー アール エス ティー ユー ブイ ダブリュー エックス ワイ ゼット".split()))


def _kana(m):
    w = m.group(0)
    if w.lower() in KANA:
        return KANA[w.lower()]
    if w.isupper() and len(w) <= 4:  # AI, SNS: letter by letter
        return "".join(LETTERS[c] for c in w)
    return ""


def speakable(s):
    """What the engine reads: no brackets or symbols, English words in katakana (unknown ones dropped), one ending mark."""
    s = re.sub(r"[「」『』（）()\[\]【】\"'“”*#・…]", "", str(s or ""))
    s = re.sub(r"(?i)google chrome", "グーグルクローム", s)
    s = re.sub(r"[A-Za-z]+", _kana, s)
    s = " ".join(s.split()).strip(" 、")
    if s and s[-1] not in "。？！":
        s += "。"
    return s


def split_long(sentences, most=48):
    out = []
    for s in sentences:
        while len(s) > most:
            k = s.rfind("、", 10, most)
            if k < 0:
                break
            out.append(s[:k] + "。")
            s = s[k + 1:]
        out.append(s)
    return [x for x in out if len(x) > 1]


def talk_style():
    import aitatsuki_persona
    n = aitatsuki_persona.note().get("note") or ""
    m = re.search(r"## 話し方(.*?)(\n## |$)", n, re.S)
    return ((m.group(1) if m else "") + "\n" + aitatsuki_persona.mine())[:3000]


CASUAL = re.compile(r"なんか|じゃん|だよね|かな|だから|けど|って")


def samples(n=30):
    """His own casual words (newest first): what the monologue copies its rhythm from."""
    out = []
    for _day, text, _h in reversed(aitatsuki_mind.messages()):
        t = " ".join(text.split())
        if 30 <= len(t) <= 400 and len(CASUAL.findall(t)) >= 2 and "http" not in t:
            out.append("- " + t)
        if len(out) >= n:
            break
    return "\n".join(out)


def script(day):
    topic = topic_of(day)
    user = f"日付: {day}（{WEEK[datetime.date.fromisoformat(day).weekday()]}曜日）\n今日の話題: {topic}\n\n# 記録\n{facts(day)}\n\n# 心のノート（彼自身の言葉から）\n{mind_bits(topic)}"
    user += "\n\n# 彼の話し方（人物ノート）\n" + talk_style() + "\n\n# 彼が実際に打った・話した言葉の例（口調をまねる）\n" + samples()
    res, usd = _ask(user)
    sens = split_long([speakable(x) for x in res.get("sentences") or []], most=90)
    if len(sens) < 8:
        raise DailyError("The script came back too short")
    rec = {"day": day, "topic": topic, "title": speakable(res.get("title"))[:-1][:30] or topic,
           "summary": [str(x)[:120] for x in (res.get("summary") or [])[:3]], "sentences": sens, "usd": round(usd, 4), "at": time.time()}
    os.makedirs(_p(day), mode=0o700, exist_ok=True)
    _write(_p(day, "script.json"), rec)
    return rec


# ---------- 3. the voice ----------

def _ff(*args, data=None):
    r = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", *args], input=data, capture_output=True, timeout=600)
    if r.returncode != 0:
        raise DailyError("ffmpeg: " + r.stderr.decode("utf-8", "ignore")[-200:])
    return r.stdout


def _pcm(audio):
    """Any audio bytes -> raw 16-bit mono at RATE."""
    return _ff("-i", "pipe:0", "-f", "s16le", "-ac", "1", "-ar", str(RATE), "pipe:1", data=audio)


def _norm(s):
    return re.sub(r"[\s、。？！?!,.・ー]", "", s)


def heard_ok(said, wav16):
    """How close whisper's words are to the script (0..1). 1.0 when whisper is not installed (nothing to check)."""
    text, _ = aitatsuki._whisper(wav16)
    if not text and not (os.path.exists(aitatsuki.WHISPER) and os.path.exists(aitatsuki.WMODEL)):
        return 1.0
    return difflib.SequenceMatcher(None, _norm(said), _norm(text)).ratio()


def _wav16(pcm):
    small = _ff("-f", "s16le", "-ac", "1", "-ar", str(RATE), "-i", "pipe:0", "-ar", "16000", "-f", "s16le", "pipe:1", data=pcm)
    old = aitatsuki.RATE
    try:
        aitatsuki.RATE = 16000
        return aitatsuki._wav(small)
    finally:
        aitatsuki.RATE = old


def chunks(sentences, most=110):
    """Sentences grouped into takes of up to `most` characters: the engine keeps the flow inside one take."""
    out, cur = [], ""
    for s in sentences:
        if cur and len(cur) + len(s) > most:
            out.append(cur)
            cur = ""
        cur += s
    if cur:
        out.append(cur)
    return out


def take(sentence):
    """The best of up to TAKES takes of some text: (pcm, score, engine)."""
    best = None
    for i in range(TAKES):
        wav = aitatsuki._gsv_speak(sentence, "ja", seed=1234 + i * 7919)
        engine = "trained"
        if wav is None:
            code, out = aitatsuki.say(sentence, "ja")
            if code != 200:
                raise DailyError(out.get("error") if isinstance(out, dict) else "The voice engine did not answer")
            wav, engine = out, "omni"
        pcm = _pcm(wav)
        score = heard_ok(sentence, _wav16(pcm))
        if best is None or score > best[1]:
            best = (pcm, score, engine)
        if score >= GOOD or engine != "trained":
            break
    return best


def _trim(pcm, floor=80):
    """Cut only real silence at both ends: 50 ms kept before, 300 ms after (soft endings like 〜よね fade slowly),
    then a 60 ms fade out, so no take ends in a click or a cut-off syllable."""
    import array
    a = array.array("h", pcm)
    n = len(a)
    win = int(RATE * 0.02)
    loud = lambda i: max((abs(x) for x in a[i:i + win]), default=0) > floor  # noqa: E731
    s = next((i for i in range(0, n, win) if loud(i)), 0)
    e = next((i + win for i in range(n - win, -1, -win) if loud(i)), n)
    a = a[max(0, s - int(RATE * 0.05)):min(n, e + int(RATE * 0.3))]
    f = min(len(a), int(RATE * 0.06))
    for k in range(f):
        a[len(a) - f + k] = int(a[len(a) - f + k] * (f - k) / f)
    return a.tobytes()


def voice(rec):
    """Every sentence in his voice, joined with pauses, loudness evened, as MP3. Returns facts about the takes."""
    pause = lambda sec: b"\x00\x00" * int(RATE * sec)  # noqa: E731
    parts, marks, t, scores, engines = [pause(0.4)], [], 0.4, [], set()
    takes = chunks(rec["sentences"])
    for i, s in enumerate(takes):
        _job["step"] = f"Voice {i + 1} of {len(takes)}"
        pcm, score, engine = take(s)
        pcm = _trim(pcm)
        dur = len(pcm) / 2 / RATE
        marks.append({"s": s, "start": round(t, 2), "end": round(t + dur, 2), "score": round(score, 2)})
        scores.append(score)
        engines.add(engine)
        gap = 0.6 if s.endswith("？") else 0.35
        parts += [pcm, pause(gap)]
        t += dur + gap
    raw = b"".join(parts)
    _job["step"] = "Making the MP3"
    mp3 = _ff("-f", "s16le", "-ac", "1", "-ar", str(RATE), "-i", "pipe:0", "-af", f"atempo={speed()},loudnorm=I=-16:TP=-1.5:LRA=11",
              "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "64k", "-f", "mp3", "pipe:1", data=raw)
    with open(_p(rec["day"], "talk.mp3"), "wb") as f:
        f.write(mp3)
    rec.update(marks=marks, seconds=round(t / speed(), 1), worst=round(min(scores), 2), engines=sorted(engines), size=len(mp3))
    _write(_p(rec["day"], "script.json"), rec)
    return rec


# ---------- 4. Drive and the mail ----------

def testing():
    return bool(os.environ.get("DESK_DATA_DIR")) or os.environ.get("AITDAILY_FAKE") == "1"


def upload(day):
    """The MP3 into the Drive folder, playable by anyone with the link. Returns {id, url}."""
    import secrets
    import meetcheck
    if testing():
        return {"id": "FAKE" + day, "url": f"https://drive.google.com/file/d/FAKE{day}/view"}
    rec = _read(_p(day, "script.json"), {})
    with open(_p(day, "talk.mp3"), "rb") as f:
        data = f.read()
    meta = {"name": f"{day} {rec.get('title') or 'AI Tatsuki'}.mp3", "mimeType": "audio/mpeg",
            "parents": [meetcheck._own_folder(FOLDER)]}
    b = "desk" + secrets.token_hex(8)
    body = (f"--{b}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{json.dumps(meta)}\r\n--{b}\r\nContent-Type: audio/mpeg\r\n\r\n").encode() \
        + data + f"\r\n--{b}--".encode()
    req = urllib.request.Request(meetcheck.UPLOAD + "?uploadType=multipart&fields=id,webViewLink", data=body, method="POST",
                                 headers={"Authorization": "Bearer " + meetcheck._token(), "Content-Type": f"multipart/related; boundary={b}"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            made = json.load(r)
    except urllib.error.HTTPError as e:
        raise DailyError(f"Google Drive returned an error ({e.code})") from None
    except OSError:
        raise DailyError("Couldn't reach Google Drive") from None
    meetcheck._google("POST", f"{meetcheck.FILES}/{made['id']}/permissions?sendNotificationEmail=false", {"role": "reader", "type": "anyone"})
    return {"id": made["id"], "url": made.get("webViewLink") or f"https://drive.google.com/file/d/{made['id']}/view"}


def compose(rec, url):
    from html import escape
    d = datetime.date.fromisoformat(rec["day"])
    subject = f"AI Tatsuki {d.month}/{d.day}（{WEEK[d.weekday()]}）{rec['topic']}：{rec['title']}"
    mins = int(rec.get("seconds", 0) // 60)
    secs = int(rec.get("seconds", 0) % 60)
    text = "\n".join([f"今日の話題：{rec['topic']}（{mins}分{secs}秒）", "", *[f"・{s}" for s in rec["summary"]], "",
                      f"聴く：{url}", "", "― 台本 ―", "".join(rec["sentences"])])
    page = (f"<p>今日の話題：<b>{escape(rec['topic'])}</b>（{mins}分{secs}秒）</p><ul>" + "".join(f"<li>{escape(s)}</li>" for s in rec["summary"])
            + f"</ul><p><a href=\"{escape(url)}\" style=\"font-size:18px\">▶ 聴く（Google ドライブ）</a></p>"
            + f"<details><summary>台本</summary><p>{escape(''.join(rec['sentences']))}</p></details>")
    return subject, text, page


def mail(day, url):
    """One mail in his own inbox (messages.import). Checks the Message-ID first, so never two."""
    import daily_mail
    from email.mime.multipart import MIMEMultipart
    from email.mime.text import MIMEText
    from email.utils import formataddr, formatdate
    rec = _read(_p(day, "script.json"), {})
    subject, text, page = compose(rec, url)
    if testing():
        return "fake"
    mid = f"<aitdaily-{day}@tatsuki-desk.invalid>"
    try:
        found = daily_mail._gmail("GET", "/messages?maxResults=1&q=" + daily_mail.urllib_quote("rfc822msgid:" + mid.strip("<>")))
        if found.get("messages"):
            return found["messages"][0].get("id", "")
        me = str(daily_mail._gmail("GET", "/profile").get("emailAddress") or "")
        msg = MIMEMultipart("alternative")
        msg["From"] = formataddr(("AI Tatsuki", me))
        msg["To"] = me
        msg["Subject"] = subject
        msg["Date"] = formatdate(localtime=True)
        msg["Message-ID"] = mid
        msg["Auto-Submitted"] = "auto-generated"
        msg.attach(MIMEText(text, "plain", "utf-8"))
        msg.attach(MIMEText(page, "html", "utf-8"))
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        r = daily_mail._gmail("POST", "/messages/import?neverMarkSpam=true&internalDateSource=receivedTime", {"raw": raw, "labelIds": ["INBOX", "UNREAD"]}, tries=1)
    except daily_mail.MailError as e:
        raise DailyError(str(e)) from None
    return r.get("id", "")


# ---------- running ----------

def make(day):
    """Script, voice, Drive. The mail is separate (deliver)."""
    _job["step"] = "Writing the script"
    rec = script(day)
    voice(rec)
    _job["step"] = "Putting it in Google Drive"
    drive = upload(day)
    _mark(day, made=time.time(), drive=drive, error=None, seconds=rec["seconds"], worst=rec["worst"], title=rec["title"], topic=rec["topic"])
    return rec


def deliver(day):
    st = state().get(day) or {}
    if st.get("mailed") or not (st.get("drive") or {}).get("url"):
        return
    gid = mail(day, st["drive"]["url"])
    _mark(day, mailed=time.time(), gmail=gid)


def _now_hm(now):
    return (now.hour, now.minute)


def _sweep():
    cutoff = (datetime.date.today() - datetime.timedelta(days=KEEP_DAYS)).isoformat()
    for name in os.listdir(DATA) if os.path.isdir(DATA) else []:
        if re.match(r"^\d{4}-\d{2}-\d{2}$", name) and name < cutoff:
            shutil.rmtree(_p(name), ignore_errors=True)


def tick(now=None):
    """One check (every 5 minutes on 4747): make from 19:00, mail from 20:30, nothing after 21:30."""
    now = now or datetime.datetime.now()
    day = now.date().isoformat()
    if not settings()["on"] or _now_hm(now) < START or _now_hm(now) >= STOP or _job["running"]:
        return
    st = state().get(day) or {}
    if not st.get("made"):
        if st.get("tries", 0) >= 3 or time.time() - st.get("at", 0) < 1800:
            return
        _mark(day, tries=st.get("tries", 0) + 1, at=time.time())
        _run(day, mail_after=False)
        st = state().get(day) or {}
    if st.get("made") and not st.get("mailed") and _now_hm(now) >= DELIVER:
        try:
            deliver(day)
        except DailyError as e:
            _mark(day, error=str(e))


def _run(day, mail_after):
    _job.update(running=True, error=None, day=day, step="Starting")
    try:
        make(day)
        if mail_after:
            deliver(day)
    except DailyError as e:
        _job["error"] = str(e)
        _mark(day, error=str(e))
    except Exception as e:  # noqa: BLE001 -- shown on the page
        _job["error"] = str(e)[:200]
        _mark(day, error=str(e)[:200])
    finally:
        _job.update(running=False, step="")


def start_now():
    """The page's "Make today's talk now": made and put in Drive, no mail (the evening mail still comes)."""
    if _job["running"]:
        return 409, {"error": "Already making one"}
    now = datetime.datetime.now()
    if _now_hm(now) >= STOP or _now_hm(now) < (4, 30):
        return 409, {"error": "It is bedtime. It will be made tomorrow evening"}
    threading.Thread(target=_run, args=(now.date().isoformat(), False), daemon=True).start()
    return 200, view()


def watch():
    time.sleep(90)
    while True:
        try:
            tick()
            _sweep()
        except Exception as e:  # noqa: BLE001
            print("aitatsuki_daily:", e, file=sys.stderr)
        time.sleep(300)


def audio(day):
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", str(day or "")):
        return 404, {"error": "no"}
    try:
        with open(_p(day, "talk.mp3"), "rb") as f:
            return 200, f.read()
    except OSError:
        return 404, {"error": "Not made"}


def view():
    st = state()
    today = datetime.date.today()
    rows = []
    for day in sorted(st, reverse=True)[:14]:
        s = st[day]
        rows.append({"day": day, "topic": s.get("topic"), "title": s.get("title"), "url": (s.get("drive") or {}).get("url"),
                     "seconds": s.get("seconds"), "mailed": bool(s.get("mailed")), "error": s.get("error"),
                     "local": os.path.exists(_p(day, "talk.mp3"))})
    return {**settings(), "today": today.isoformat(), "todayTopic": topic_of(today.isoformat()), "rows": rows, "job": dict(_job),
            "times": {"start": "19:00", "mail": "20:30"}}


if __name__ == "__main__":
    cmd = sys.argv[1:2]
    day = sys.argv[2] if len(sys.argv) > 2 else datetime.date.today().isoformat()
    if cmd == ["script"]:
        print(json.dumps(script(day), ensure_ascii=False, indent=1))
    elif cmd == ["make"]:
        rec = make(day)
        print(rec["title"], rec["seconds"], "sec, worst take", rec["worst"], rec["engines"], state().get(day, {}).get("drive"))
    elif cmd == ["deliver"]:
        deliver(day)
        print(state().get(day))
    elif cmd == ["status"]:
        print(json.dumps(view(), ensure_ascii=False, indent=1))
    else:
        print(__doc__)
