"""Menu Bar Next: what the menu bar app (desk/app/menubar.swift) shows.

GET /api/menubar returns today's events and the same tasks as Home's Today block
(Due today, then Planned today), in the same order. Nothing is stored; the app counts
the minutes left on the Mac's clock. Read only, nothing leaves the Mac.
"""
import json
import os
import time
from datetime import datetime, timedelta, timezone

import replywin

HCMC = timezone(timedelta(hours=7))  # the Desk's task days are Ho Chi Minh days (hcmcDate in index.html)
OPEN = ("notyet", "doing")


def _ms(dt):
    return int(dt.timestamp() * 1000)


def _event_ms(value, all_day):
    """An event's start or end as epoch ms. All-day dates are midnight on the Mac's clock (like calEvents)."""
    s = str(value or "")
    try:
        if all_day:
            d = datetime.strptime(s[:10], "%Y-%m-%d")
            return int(time.mktime(d.timetuple()) * 1000)
        return _ms(datetime.fromisoformat(s.replace("Z", "+00:00")))
    except ValueError:
        return None


def events(doc, now_ms, moves=None):
    """Events touching today or tomorrow on the Mac's clock, all-day first, then by start.
    moves: Desk-only moves (evmoves, Later / Start now on the Calendar screen), by event id."""
    moves = moves or {}
    start = datetime.fromtimestamp(now_ms / 1000).replace(hour=0, minute=0, second=0, microsecond=0)
    d0, d2 = int(time.mktime(start.timetuple()) * 1000), int(time.mktime((start + timedelta(days=2)).timetuple()) * 1000)
    out = []
    for e in (doc or {}).get("events") or []:
        if not isinstance(e, dict):
            continue
        all_day = bool(e.get("allDay"))
        s, t = _event_ms(e.get("start"), all_day), _event_ms(e.get("end"), all_day)
        mv = moves.get(str(e.get("id") or "")) if not all_day else None
        if mv:
            s, t = mv["start"], mv["end"]
        if s is None or t is None or not (s < d2 and t > d0):
            continue
        out.append({"id": str(e.get("id") or ""), "title": str(e.get("title") or "Event"),
                    "start": s, "end": t, "allDay": all_day})
    out.sort(key=lambda x: (not x["allDay"], x["start"]))
    return out


def _name(t):
    c = t.get("clear") or {}
    if isinstance(c, dict) and c.get("title") and not c.get("titleOff"):
        return str(c["title"])
    return str(t.get("title") or "")


def _hcmc_day(ms):
    return datetime.fromtimestamp(ms / 1000, HCMC).strftime("%Y-%m-%d")


def tasks(items, now_ms):
    """Home's Today: Due today (and overdue), then Planned today. Open tasks only (tdTasks in index.html)."""
    today = _hcmc_day(now_ms)
    end = _ms(datetime.strptime(today + " 23:59:59", "%Y-%m-%d %H:%M:%S").replace(tzinfo=HCMC))
    due, plan = [], []
    for t in items or []:
        if not isinstance(t, dict) or t.get("deleted") or t.get("status") not in OPEN:
            continue
        if t.get("source") == "daily" or t.get("by") == "claude" or replywin.is_reply(t):
            continue
        d = t.get("due") if isinstance(t.get("due"), (int, float)) else None
        when = t.get("planDate") or (_hcmc_day(d) if d is not None else None)
        row = {"id": str(t["id"]), "title": _name(t), "due": d, "status": t.get("status"),
               "createdAt": t.get("createdAt") or 0}
        if d is not None and d <= end:
            due.append(row)
        elif (when and str(when) <= today) or t.get("status") == "doing":
            plan.append(row)
    key = lambda r: (r["due"] if r["due"] is not None else float("inf"), -(r["createdAt"] or 0))  # byDeadline
    due.sort(key=key)
    plan.sort(key=key)
    for r in due + plan:
        r.pop("createdAt", None)
    return due, plan


def state(data_dir, load, now_ms=None):
    """load(col) -> list of docs, as in server.py."""
    now_ms = now_ms if now_ms is not None else int(time.time() * 1000)
    try:
        with open(os.path.join(data_dir, "docs", "calendar", "upcoming.json"), encoding="utf-8") as f:
            cal = json.load(f)
    except (OSError, ValueError):
        cal = None
    due, plan = tasks(load("tasks"), now_ms)
    moves = {}
    for m in load("evmoves") or []:
        if isinstance(m, dict) and not m.get("deleted") and isinstance(m.get("start"), (int, float)) and isinstance(m.get("end"), (int, float)):
            moves[str(m.get("eventId") or "")] = {"start": int(m["start"]), "end": int(m["end"])}
    return {"now": now_ms, "events": events(cal, now_ms, moves), "due": due, "plan": plan, "calendar": cal is not None}
