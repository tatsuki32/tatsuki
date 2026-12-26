"""Tasks in the Secretary app (the Tasks tab on the phone and the Mac).

The Desk's `tasks` stay the one true list. The Mac sends the open tasks (and the names of projects, genres and types for
the pickers) to the cloud copy; the phone's changes come back through the outbox as {kind: "task", op, id, fields} and are
applied here once. A change only touches the fields listed in FIELDS; anything else in the record is left as it was.
"""
import re
import secrets
import time

STATUSES = ("notyet", "doing", "paused", "done", "dropped", "archived")
KINDS = ("people", "fixed", "habit", "task")  # meet people (can't move) / time that can't slip / habits / ordinary tasks
HABIT_TYPES = {"Watch to learn", "Language study", "Practice a skill", "Exercise", "Grooming", "Cook", "Chores"}
PEOPLE_TYPES = {"Call", "Meeting", "Negotiate", "Visit an office", "Health and appointments"}
FIXED_TYPES = {"Application form", "Taxes and accounting", "Banking", "Contract and legal", "Pay a bill", "Send an invoice", "Book travel", "Pack and move"}
HABIT_RE = re.compile(r"esperanto|english|russian|serbian|vietnamese|language|lesson|study|anki|duolingo|vocab|practice|workout|exercise|gym|run\b|running|walk|yoga|stretch|meditat|journal|habit|routine|勉強|練習|運動|散歩|筋トレ|エスペラント|英語|単語", re.I)
PEOPLE_RE = re.compile(r"\bmeet|meeting|call with|\bcall\b|lunch with|dinner with|coffee with|interview|appointment|visit|会う|面談|打ち合わせ", re.I)
FIXED_RE = re.compile(r"deadline|due\b|submit|pay\b|payment|rent|invoice|tax|flight|train|\bbus\b|depart|check.?in|renew|expire|締め切り|締切|提出|支払", re.I)
OPEN = ("notyet", "doing", "paused")
MAX_PHONE = 400
DAY_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _s(v, n):
    return " ".join(str(v or "").split())[:n]


def _note(v):
    return str(v or "").replace("\r", "")[:4000]


def _noon_ms(day):
    """A date-only due date is noon in Ho Chi Minh (the Desk's rule), as ms."""
    import calendar
    y, m, d = (int(x) for x in day.split("-"))
    return calendar.timegm((y, m, d, 12 - 7, 0, 0, 0, 0, 0)) * 1000


def _day_of(ms):
    """ms -> YYYY-MM-DD in Ho Chi Minh."""
    if not ms:
        return ""
    try:
        return time.strftime("%Y-%m-%d", time.gmtime(int(ms) / 1000 + 7 * 3600))
    except (TypeError, ValueError, OverflowError):
        return ""


def is_reply(t):
    try:
        import replywin
    except ImportError:  # imported as desk.secretary_tasks (the tests)
        from desk import replywin
    return bool(replywin.reply_kind(t)) and not t.get("asTask")


def shown(t):
    return isinstance(t, dict) and not t.get("deleted") and t.get("status") in OPEN and t.get("by") != "claude" \
        and not t.get("mergedInto") and not is_reply(t)


def kind_of(t):
    """The task's kind: his own choice (ckind), else a guess from its type and title."""
    k = t.get("ckind")
    if k in KINDS:
        return k
    cat, title = str(t.get("cat") or ""), str(t.get("title") or "")
    if title.startswith("Write a reflection") or t.get("source") in ("reflect-write", "news"):
        return "task"
    if cat in PEOPLE_TYPES or PEOPLE_RE.search(title):
        return "people"
    if cat in HABIT_TYPES or HABIT_RE.search(title):
        return "habit"
    if cat in FIXED_TYPES or FIXED_RE.search(title) or t.get("urgent"):
        return "fixed"
    return "task"


def phone_task(t):
    c = t.get("clear") if isinstance(t.get("clear"), dict) else {}
    return {"id": _s(t.get("id"), 80), "title": _s(t.get("title"), 200), "status": t.get("status"),
            "note": _note(t.get("note"))[:2000], "due": _day_of(t.get("due")), "plan": _s(t.get("planDate"), 10),
            "project": _s(t.get("projectId"), 60), "genre": _s(t.get("genre"), 60), "cat": _s(t.get("cat"), 60),
            "est": int(t.get("estMin") or 0) if str(t.get("estMin") or "0").isdigit() else 0,
            "first": _s(c.get("first"), 200) if not c.get("titleOff") else "",
            "urgent": bool(t.get("urgent")), "kind": kind_of(t), "kindBy": "me" if t.get("ckind") in KINDS else "",
            "at": int(t.get("updatedAt") or 0)}


def phone_list(tasks, projects=(), genres=(), types=(), now=None):
    """What the phone needs: the open tasks and the names for the pickers."""
    items = [phone_task(t) for t in tasks if shown(t)]
    items.sort(key=lambda x: (x["status"] != "doing", not x["due"], x["due"] or "9", -x["at"]))
    return {"tasks": items[:MAX_PHONE],
            "projects": [{"id": _s(p.get("id"), 60), "name": _s(p.get("name"), 80), "emoji": _s(p.get("emoji"), 8)}
                         for p in projects if isinstance(p, dict) and not p.get("deleted") and not p.get("archived")][:40],
            "genres": [{"id": _s(g.get("id"), 60), "name": _s(g.get("name"), 60), "emoji": _s(g.get("emoji"), 8)}
                       for g in genres if isinstance(g, dict) and not g.get("deleted") and not g.get("mergedInto") and not g.get("retired")][:100],
            "types": [_s(x, 60) for x in types][:80]}


def clean_fields(f):
    """Only the fields the phone may change, checked. Unknown keys are dropped."""
    f = f if isinstance(f, dict) else {}
    out = {}
    if "title" in f:
        t = _s(f["title"], 200)
        if t:
            out["title"] = t
    if "note" in f:
        out["note"] = _note(f["note"])
    if "status" in f and f["status"] in STATUSES:
        out["status"] = f["status"]
    if "due" in f:
        d = str(f["due"] or "")
        out["due"] = _noon_ms(d) if DAY_RE.fullmatch(d) else None
    if "plan" in f:
        d = str(f["plan"] or "")
        out["planDate"] = d if DAY_RE.fullmatch(d) else None
    for k, n in (("project", "projectId"), ("genre", "genre"), ("cat", "cat")):
        if k in f:
            v = _s(f[k], 60)
            out[n] = v or None
    if "est" in f:
        try:
            v = int(f["est"])
        except (TypeError, ValueError):
            v = 0
        out["estMin"] = v if 1 <= v <= 1440 else None
    if "urgent" in f:
        out["urgent"] = bool(f["urgent"])
    if "kind" in f:
        out["ckind"] = f["kind"] if f["kind"] in KINDS else None  # "" = back to the guess
    return out


def apply(item, change, win=None, now=None):
    """One change from the phone. change(fn) edits the task list (secretary._change); win(id, kind, title, ref, at) records a
    Done. Returns the task, or None when nothing was done."""
    ms = int((now or time.time()) * 1000)
    op = str(item.get("op") or "")
    tid = str(item.get("id") or "")
    if not re.fullmatch(r"[\w.-]{1,80}", tid, flags=re.A):
        return None
    f = clean_fields(item.get("fields"))
    hit = {}
    if op == "add":
        if not f.get("title"):
            return None

        def go(items):
            if any(t.get("id") == tid for t in items):
                return  # sent twice: once is enough
            rec = {"id": tid, "title": f["title"], "status": f.get("status", "notyet"), "source": "secretary", "sourceRef": "",
                   "due": None, "note": "", "createdAt": ms, "updatedAt": ms, "deleted": False}
            rec.update({k: v for k, v in f.items() if k not in ("title",)})
            if rec["status"] == "done":
                rec["doneAt"] = ms
            items.append(rec)
            hit["t"] = dict(rec)
        change(go)
    elif op == "edit":
        if not f:
            return None

        def go(items):
            for t in items:
                if t.get("id") == tid and not t.get("deleted"):
                    was = t.get("status")
                    t.update(f, updatedAt=ms)
                    if f.get("status") == "done" and was != "done":
                        t["doneAt"] = ms
                    if f.get("status") == "dropped" and was != "dropped":
                        t["droppedAt"] = ms
                    if "planDate" in f:
                        t.pop("planAi", None)
                    hit["t"] = dict(t)
                    hit["was"] = was
        change(go)
    else:
        return None
    t = hit.get("t")
    if t and win and t.get("status") == "done" and hit.get("was") != "done":
        win("task-" + tid, "mail" if t.get("source") == "mail" else "task", t.get("title"), tid, ms)
    return t


def new_id():
    return "t" + format(int(time.time() * 1000), "x") + secrets.token_hex(2)
