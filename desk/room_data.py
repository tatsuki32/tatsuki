"""🏠 Room: the numbers behind the 3D room (desk/room/room.js). Money and spending come from the Wise
statements, sleep from the nights in Body, tasks from the task list and its "done" wins, all on this Mac.
Read only here. The one write the room makes (marking a task done) lives in server.py (room_complete).

GET /api/room?period=week|month|prevmonth
- week: Monday to today (Ho Chi Minh time), compared with the week before
- month: this calendar month, compared with the month before
- prevmonth: the whole of last month, compared with the month before that
"""
import datetime as dt

import wise_report
import lifelog

PERIODS = ("week", "month", "prevmonth")
TOP_CATEGORIES = 12
TODAY_TASKS = 6
HCMC = dt.timezone(dt.timedelta(hours=7))


def _today():
    return wise_report.today_hcmc()


def _range(period, today):
    """(first day, last day, label, (previous first, previous last)). ValueError on a bad period."""
    if period == "week":
        return wise_report.period_range("week", today=today)
    if period == "month":
        return wise_report.period_range("month", today=today)
    if period == "prevmonth":
        last_prev = today.replace(day=1) - dt.timedelta(days=1)
        return wise_report.period_range("month", month=last_prev.strftime("%Y-%m"), today=today)
    raise ValueError("bad period")


TOP_PAYMENTS = 5


def _money(first, last):
    """Money for one range: what came in, what was spent, the balance today, and the top categories.
    Each category carries its five largest payments (spend only, the same ones the total counts)."""
    v = wise_report.view(period="custom", start=first.isoformat(), end=last.isoformat())
    usd = v.get("usd") or {}
    rows = (v.get("balances") or {}).get("rows") or []
    balance = round(sum(float(r.get("usd") or 0) for r in rows), 2)
    payments = {}
    for it in v.get("items") or []:
        if it.get("kind") != "spend" or it.get("flow") != "out" or not it.get("usd"):
            continue
        payments.setdefault(it.get("category") or "", []).append({
            "date": it.get("date") or "",
            "title": str(it.get("title") or "")[:60],
            "usd": round(float(it["usd"]), 2),
        })
    cats = [
        {
            "name": c.get("name") or "",
            "usd": round(float(c.get("usd") or 0), 2),
            "count": int(c.get("count") or 0),
            "top": sorted(payments.get(c.get("name") or "", []), key=lambda p: -p["usd"])[:TOP_PAYMENTS],
        }
        for c in (v.get("categories") or [])
        if float(c.get("usd") or 0) > 0
    ]
    cats.sort(key=lambda c: c["usd"], reverse=True)
    return {
        "balanceUsd": balance,
        "inUsd": round(float(usd.get("in") or 0), 2),
        "spentUsd": wise_report.spending(usd) if usd else 0.0,
        "netUsd": round(float(usd.get("net") or 0), 2),
        "categories": cats[:TOP_CATEGORIES],
        "currency": "USD",
    }


def _with_previous_categories(cur, before):
    """Each category of this range gets the same category's amount in the range before (prevUsd)."""
    prev = {c["name"]: c["usd"] for c in (before or {}).get("categories", [])}
    for c in cur["categories"]:
        c["prevUsd"] = prev.get(c["name"], 0.0)
    return cur


def _sleep(first, last, life):
    """Sleep for one range from the nights on this Mac. Counts only nights that were written down."""
    goal = float((life.get("sleep") or {}).get("goal") or 480)
    rows = [
        int(n["total"])
        for n in (life.get("nights") or [])
        if n.get("date") and n.get("total") and first.isoformat() <= n["date"] <= last.isoformat()
    ]
    return {
        "goalMin": round(goal),
        "nights": len(rows),
        "avgMin": round(sum(rows) / len(rows)) if rows else None,
        "metGoal": sum(1 for m in rows if m >= goal),
        "lastRecord": (life.get("lastNight") or {}).get("date"),
    }


def _due_day(ms):
    """A task's due time (epoch milliseconds) as a Ho Chi Minh date, or None."""
    try:
        return dt.datetime.fromtimestamp(int(ms) / 1000, HCMC).date() if ms else None
    except (TypeError, ValueError, OSError):
        return None


def _tasks(first, last, prev, today, load):
    """Tasks for one range: how many were finished (from the "done" wins), how many are open, and the ones for today:
    the ones in progress, plus the open ones due today or earlier. The room shows at most TODAY_TASKS of them."""
    tasks = [t for t in load("tasks") if not t.get("deleted")]
    wins = [w for w in load("wins") if w.get("kind") == "task" and not w.get("deleted")]

    def done_between(a, b):
        return sum(1 for w in wins if a.isoformat() <= str(w.get("date") or "") <= b.isoformat())

    open_tasks = [t for t in tasks if t.get("status") in ("notyet", "doing")]
    mine = []
    for t in open_tasks:
        due = _due_day(t.get("due"))
        if t.get("status") == "doing" or (due and due <= today):
            mine.append({
                "id": str(t.get("id")),
                "title": str(t.get("title") or ""),
                "status": t.get("status"),
                "due": due.isoformat() if due else None,
            })
    mine.sort(key=lambda x: (x["status"] != "doing", x["due"] or "9999-12-31"))
    return {
        "done": done_between(first, last),
        "previousDone": done_between(prev[0], prev[1]) if prev else None,
        "open": len(open_tasks),
        "today": mine[:TODAY_TASKS],
        "todayCount": len(mine),
    }


def prev_label(prev):
    """How the range before is called in the room, e.g. "Nov 1–30" (the pop-ups say "vs Nov 1–30")."""
    if not prev:
        return ""
    a, b = prev
    return f"{a.strftime('%b')} {a.day}–{b.day}" if a.month == b.month else f"{a.isoformat()}–{b.isoformat()}"


def view(period="month", today=None, load=None):
    """One period for the room. Raises ValueError for an unknown period. `load(col)` reads a collection (server.py)."""
    today = today or _today()
    first, last, label, prev = _range(period, today)
    before = _money(prev[0], prev[1]) if prev else None
    cur = _with_previous_categories(_money(first, last), before)
    life = lifelog.view()  # read once for both this range and the one before
    before_sleep = _sleep(prev[0], prev[1], life) if prev else None
    return {
        "period": period,
        "label": label,
        "start": first.isoformat(),
        "end": last.isoformat(),
        "today": today.isoformat(),
        "previousLabel": prev_label(prev),
        "money": {**cur, "previous": ({"inUsd": before["inUsd"], "spentUsd": before["spentUsd"]} if before else None)},
        "sleep": {**_sleep(first, last, life), "previous": before_sleep},
        "tasks": _tasks(first, last, prev, today, load) if load else None,
    }
