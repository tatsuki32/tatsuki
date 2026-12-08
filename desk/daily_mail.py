"""Yesterday's record → one Japanese mail in the owner's own inbox, every morning.

The Morning Log Bots ask at 4:00 about yesterday (sleep, steps, meals). Once those answers are in the Desk and the
morning's Wise import has run, this puts one mail into the owner's Gmail inbox with yesterday's numbers: last night's
sleep, steps, meals and calories, money spent, tasks done, Mac screen time, study and tracked time. When the answers do
not all come, it still goes at noon, and what is missing says 未入力. One mail per day, ever (Message-ID is checked first).

It is put into the mailbox with Gmail's messages.import, the same way as the minutes' mail: there is no recipient but the
connected mailbox, and nothing is sent. No AI: the words are fixed and the numbers come from the Desk's own files.
The mail holds the day's numbers and task titles only; nothing here leaves the Mac except that one mail.

server.py runs watch() on 4747 only. State: desk/data/dailymail/ (kept out of the GitHub backup).

  python3 desk/daily_mail.py preview [YYYY-MM-DD]   print the mail for that day (default yesterday); sends nothing
  python3 desk/daily_mail.py status
"""
import base64
import json
import os
import sys
import tempfile
import threading
import time
from datetime import date, datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr, formatdate
from html import escape

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

HERE = os.path.dirname(os.path.abspath(__file__))
EVERY = 300
SEND_FROM = (4, 45)   # nothing before the day starts (.claude/rules/night.md)
NOON = 12             # missing answers or not, the mail goes from here
GIVE_UP = 17          # a Mac asleep all day: that day's mail is not made late in the evening
RETRY = 1800          # a failed try waits half an hour
WEEK = "月火水木金土日"
LOCK = threading.Lock()


class MailError(Exception):
    pass


def data_dir():
    return os.environ.get("DESK_DATA_DIR") or os.path.join(HERE, "data")


def _path(*parts):
    return os.path.join(data_dir(), *parts)


def _read(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(path, value):
    d = os.path.dirname(path)
    os.makedirs(d, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".dm", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def settings():
    return {"on": True, **_read(_path("dailymail", "settings.json"), {})}


def put_settings(rec):
    s = settings()
    if "on" in rec:
        s["on"] = bool(rec["on"])
    _write(_path("dailymail", "settings.json"), s)
    return status()


def state():
    return _read(_path("dailymail", "state.json"), {})


def _save_state(**kw):
    with LOCK:
        s = state()
        s.update(kw)
        _write(_path("dailymail", "state.json"), s)
        return s


def status():
    s, st = settings(), state()
    return {"on": s["on"], "lastDay": st.get("lastDay"), "lastAt": st.get("lastAt"), "missing": st.get("lastMissing") or [], "error": st.get("error", "")}


# ---------- the day's numbers ----------

def _local_day(ms):
    try:
        return datetime.fromtimestamp(ms / 1000).date().isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def _confirmed(records, kind, d):
    return [r for r in records if r.get("kind") == kind and r.get("date") == d and r.get("status") == "confirmed"]


def body_day(d):
    """Last night's sleep (the record of the morning after d), d's steps and d's meals, as the Desk keeps them."""
    records = list(_read(_path("body", "records.json"), {}).values())
    after = (date.fromisoformat(d) + timedelta(days=1)).isoformat()
    sleeps = sorted(_confirmed(records, "sleep", after), key=lambda r: r.get("at", 0))
    sleep = None
    if sleeps and isinstance(sleeps[-1]["values"].get("total_min"), (int, float)):
        v = sleeps[-1]["values"]
        sleep = {"min": v["total_min"], "bed": v.get("bedtime"), "wake": v.get("wake_time"), "day": after}
    steps_rows = sorted((r for r in _confirmed(records, "steps", d) if isinstance(r["values"].get("steps"), (int, float))), key=lambda r: r.get("at", 0))
    steps = steps_rows[-1]["values"]["steps"] if steps_rows else None
    meals = sorted(_confirmed(records, "meal_photo", d) + _confirmed(records, "meal_screen", d), key=lambda r: r.get("at", 0))
    screens = [r for r in meals if r["kind"] == "meal_screen"]
    rows = [{"label": r.get("label") or ", ".join(r.get("items") or []), "kcal": r["values"].get("energy_kcal")} for r in meals if r["kind"] == "meal_photo"]
    use = [screens[-1]] if screens else [r for r in meals if r["kind"] == "meal_photo"]
    total = {k: round(sum(r["values"].get(k) or 0 for r in use if isinstance(r["values"].get(k), (int, float))), 1) for k in ("energy_kcal", "protein_g")}
    return {"sleep": sleep, "steps": steps, "meals": rows, "kcal": total["energy_kcal"] if use else None, "protein": total["protein_g"] if use else None,
            "targets": _read(_path("body", "targets.json"), {})}


def money_day(d):
    """d's spending in USD, by category, the way the お金 page counts it. None when Wise is not set up."""
    try:
        import wise_report
        import wise_sync
        import wise_analysis
    except ImportError:
        return None
    if not os.path.exists(os.path.join(wise_sync.wise_dir(), "activities.json")):
        return None
    items = wise_report.labelled(wise_sync.summary(start=d, end=d)["items"])
    spent = wise_analysis.spent_total(items)
    count = sum(1 for a in items if wise_analysis.spent_amount(a) > 0)
    return {"usd": spent, "count": count, "top": wise_report.by_category(items)[:3]}


def wise_fresh(today):
    """True when today's Wise import has run (or Wise is not set up, so there is nothing to wait for)."""
    try:
        import wise_sync
    except ImportError:
        return True
    st = wise_sync.read_json("state.json", None)
    if not st:
        return True
    return _local_day(st.get("lastSuccess") or 0) == today


def tasks_day(d):
    import replywin
    done = []
    for t in _read(_path("tasks.json"), []):
        if isinstance(t, dict) and t.get("status") == "done" and not t.get("deleted") and t.get("by") != "claude" and _local_day(t.get("doneAt") or 0) == d:
            done.append(t)
    replies = [t for t in done if replywin.reply_kind(t)]
    own = [str(t.get("title") or "")[:80] for t in done if not replywin.reply_kind(t)]
    return {"count": len(done), "replies": len(replies), "titles": own}


def screen_day(d):
    day = (_read(_path("screentime", "days.json"), {}).get(d) or {}).get("mac") or {}
    apps = {k: v for k, v in (day.get("apps") or {}).items() if isinstance(v, (int, float))}
    if not apps:
        return None
    names = _read(_path("screentime", "names.json"), {})
    top = sorted(apps.items(), key=lambda kv: -kv[1])[:3]
    return {"sec": sum(apps.values()), "top": [(names.get(k) or k.split(".")[-1], v) for k, v in top]}


def focus_day(d):
    study, logs = 0, _read(_path("studylog.json"), [])
    for s in logs if isinstance(logs, list) else list(logs.values()):
        if isinstance(s, dict) and s.get("status") in ("done", "stopped") and _local_day(s.get("start") or 0) == d:
            study += (s.get("workMs") or 0) / 60000
    tracked, logs = 0, _read(_path("timelog.json"), [])
    for t in logs if isinstance(logs, list) else list(logs.values()):
        if not isinstance(t, dict) or t.get("deleted") or str(t.get("id", "")).startswith("sf-") or not t.get("end"):
            continue
        if _local_day(t.get("start") or 0) == d:
            tracked += max(0, (t["end"] - t["start"] - (t.get("pausedMs") or 0))) / 60000
    return {"study": round(study), "tracked": round(tracked)}


def gather(d):
    return {"day": d, "body": body_day(d), "money": money_day(d), "tasks": tasks_day(d), "screen": screen_day(d), "focus": focus_day(d)}


def missing(g):
    b, out = g["body"], []
    if not b["sleep"]:
        out.append("sleep")
    if b["steps"] is None:
        out.append("steps")
    if not b["meals"] and b["kcal"] is None:
        out.append("meals")
    return out


# ---------- the words ----------

def _hm(minutes):
    m = int(round(minutes or 0))
    return f"{m // 60}時間{m % 60:02d}分" if m >= 60 else f"{m}分"


def _md(iso):
    x = date.fromisoformat(iso)
    return f"{x.month}/{x.day}（{WEEK[x.weekday()]}）"


MEAL_JA = {"breakfast": "朝", "lunch": "昼", "dinner": "夜", "snack": "間食"}


def _meal(label):
    """"Lunch: Beef pho, ..." -> "昼：Beef pho, ..." (the items stay as the bot wrote them)."""
    head, sep, rest = str(label or "").partition(": ")
    if sep and head.lower() in MEAL_JA:
        label = MEAL_JA[head.lower()] + "：" + rest
    return label if len(label) < 110 else label[:108].rstrip(" ,(") + "…"


def _target(targets, key):
    t = targets.get(key) or {}
    return t.get("target"), t.get("dir")


NOT_YET = "未入力（ボットに答えると Desk に入ります）"


def sections(g):
    """[(heading, [lines])] in the mail's order."""
    b, t = g["body"], g["body"]["targets"]
    out = []
    s = b["sleep"]
    if s:
        line = _hm(s["min"])
        goal, _ = _target(t, "total_min")
        if goal:
            gap = goal - s["min"]
            line += f"（目標 {_hm(goal)}" + (f"まで あと{_hm(gap)}）" if gap > 0 else " 達成）")
        if s.get("bed") and s.get("wake"):
            line += f"　{s['bed']} 就寝 → {s['wake']} 起床"
        out.append((f"睡眠（昨夜・{_md(s['day'])} 起床）", [line]))
    else:
        out.append(("睡眠（昨夜）", [NOT_YET]))
    if b["steps"] is not None:
        goal, _ = _target(t, "steps")
        line = f"{int(b['steps']):,}歩" + (f"（目標 {int(goal):,}歩）" if goal else "")
        out.append(("歩数", [line]))
    else:
        out.append(("歩数", [NOT_YET]))
    if b["meals"] or b["kcal"] is not None:
        lines = [f"・{_meal(m['label'])} — {int(m['kcal']):,} kcal" if isinstance(m["kcal"], (int, float)) else f"・{_meal(m['label'])}" for m in b["meals"]]
        goal, way = _target(t, "energy_kcal")
        total = f"合計 {int(b['kcal'] or 0):,} kcal" + (f"（目標 {int(goal):,} kcal{'以下' if way == 'below' else ''}）" if goal else "")
        pgoal, _ = _target(t, "protein_g")
        if b["protein"] is not None:
            total += f"・たんぱく質 {b['protein']:g} g" + (f"（目標 {pgoal:g} g）" if pgoal else "")
        out.append(("食事", lines + [total]))
    else:
        out.append(("食事", [NOT_YET]))
    m = g["money"]
    if m is not None:
        lines = [f"支出 ${m['usd']:,.2f}（{m['count']}件）"]
        if m["top"]:
            lines.append("多かったもの：" + " / ".join(f"{c['name']} ${c['usd']:,.2f}" for c in m["top"]))
        out.append(("お金", lines))
    k = g["tasks"]
    head = f"終わったタスク {k['count']}件" + (f"（うち返信 {k['replies']}件）" if k["replies"] else "")
    lines = [f"・{x}" for x in k["titles"][:5]] + ([f"ほか {len(k['titles']) - 5}件"] if len(k["titles"]) > 5 else [])
    out.append((head, lines or (["なし"] if not k["count"] else [])))
    sc = g["screen"]
    out.append(("画面時間（Mac）", [_hm(sc["sec"] / 60) + "　" + " / ".join(f"{n} {_hm(v / 60)}" for n, v in sc["top"])] if sc else ["記録なし"]))
    f = g["focus"]
    try:  # Post Stats (desk/poststats.py): the night's numbers of the person's own posts
        import poststats
        pl = poststats.mail_lines(g["day"])
    except Exception:
        pl = []
    if pl:
        out.append(("投稿", pl))
    out.append(("勉強・集中", [f"Study Focus {_hm(f['study'])} · タスクの計測 {_hm(f['tracked'])}" if f["study"] or f["tracked"] else "記録なし"]))
    return out


def compose(g):
    d = g["day"]
    subject = f"昨日の記録 {_md(d)}"
    x = date.fromisoformat(d)
    intro = f"{x.month}月{x.day}日（{WEEK[x.weekday()]}）の記録です。"
    link = "http://localhost:4747/#body"
    secs = sections(g)
    text = [intro, ""]
    for h, lines in secs:
        text += [f"■ {h}"] + lines + [""]
    text.append(f"Desk で見る（Mac だけ）: {link}")
    html = ['<div style="font-family:-apple-system,Hiragino Sans,sans-serif;font-size:14px;line-height:1.6;color:#1c1d21;max-width:560px">',
            f'<p style="margin:0 0 16px">{escape(intro)}</p>']
    for h, lines in secs:
        html.append(f'<p style="margin:16px 0 4px;font-weight:700">{escape(h)}</p>')
        html += [f'<p style="margin:0">{escape(line)}</p>' for line in lines]
    html.append(f'<p style="margin:24px 0 0;font-size:12px"><a href="{link}" style="color:#5c5d66">Desk で見る（Mac だけ）</a></p></div>')
    return subject, "\n".join(text), "".join(html)


# ---------- the mail ----------

def testing():
    return bool(os.environ.get("DESK_DATA_DIR")) or os.environ.get("DAILYMAIL_FAKE") == "1"


def _gmail(method, path, body=None, tries=2):
    import gmail_clean
    if testing():
        raise MailError("A test Desk does not touch Gmail")
    try:
        return gmail_clean.gmail(method, path, body, tries=tries)
    except gmail_clean.NotConnected:
        raise MailError("Gmail is not connected. Connect it once in Inbox Cleanup") from None
    except (gmail_clean.GmailError, OSError):
        raise MailError("Couldn't reach Gmail. Trying again in 30 minutes") from None


def deliver(d, g=None):
    """Puts d's mail into the owner's inbox. Returns the Gmail id ('fake' in a test)."""
    g = g or gather(d)
    message_id = f"<daily-{d}@tatsuki-desk.invalid>"
    subject, text, page = compose(g)
    if testing():
        return "fake"
    found = _gmail("GET", "/messages?maxResults=1&q=" + urllib_quote("rfc822msgid:" + message_id.strip("<>")))
    if found.get("messages"):
        return found["messages"][0].get("id", "")
    me = str(_gmail("GET", "/profile").get("emailAddress") or "")
    if "@" not in me:
        raise MailError("Couldn't read which Gmail is connected")
    msg = MIMEMultipart("alternative")
    msg["From"] = formataddr(("Tatsuki's Desk", me))
    msg["To"] = me
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = message_id
    msg["Auto-Submitted"] = "auto-generated"
    msg.attach(MIMEText(text, "plain", "utf-8"))
    msg.attach(MIMEText(page, "html", "utf-8"))
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    # one try only: a lost answer must not make a second mail (the next try looks for this Message-ID first)
    r = _gmail("POST", "/messages/import?neverMarkSpam=true&internalDateSource=receivedTime", {"raw": raw, "labelIds": ["INBOX", "UNREAD"]}, tries=1)
    return r.get("id", "")


def urllib_quote(s):
    from urllib.parse import quote
    return quote(s, safe="")


def due(now=None):
    """(day, reason) when yesterday's mail should go now, else (day, None)."""
    now = now or datetime.now()
    today = now.date().isoformat()
    d = (now.date() - timedelta(days=1)).isoformat()
    st = state()
    if not settings()["on"] or d in (st.get("sent") or {}) or st.get("skipped") == d:
        return d, None
    if (now.hour, now.minute) < SEND_FROM or now.hour >= GIVE_UP:
        return d, None
    if st.get("failedAt") and time.time() - st["failedAt"] < RETRY:
        return d, None
    if not missing(gather(d)) and wise_fresh(today):
        return d, "ready"
    if now.hour >= NOON:
        return d, "noon"
    return d, None


def send(d, why="button"):
    g = gather(d)
    try:
        gid = deliver(d, g)
    except MailError as e:
        _save_state(error=str(e), failedAt=time.time())
        raise
    st = state()
    sent = dict(st.get("sent") or {})
    sent[d] = {"at": int(time.time()), "id": gid, "why": why}
    keep = dict(sorted(sent.items())[-60:])
    _save_state(sent=keep, lastDay=d, lastAt=int(time.time()), lastMissing=missing(g), error="", failedAt=0)
    return status()


def run(now=None):
    d, why = due(now)
    if why:
        try:
            send(d, why)
        except MailError:
            pass


def watch():
    while True:
        try:
            run()
        except Exception as e:  # never stop the server's thread
            print("daily_mail:", e, file=sys.stderr)
        time.sleep(EVERY)


def preview(d=None):
    d = d or (date.today() - timedelta(days=1)).isoformat()
    subject, text, _ = compose(gather(d))
    return {"day": d, "subject": subject, "text": text}


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["preview"]:
        p = preview(args[1] if len(args) > 1 else None)
        print(p["subject"] + "\n\n" + p["text"])
    elif args[:1] == ["status"]:
        print(json.dumps(status(), ensure_ascii=False, indent=1))
    else:
        print(__doc__)
