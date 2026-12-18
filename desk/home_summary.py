#!/usr/bin/env python3
"""Tatsuki's Desk: the numbers for the summary tiles at the top of Home (2026-12-18).

GET /api/summary. Reads the Desk's own files only and keeps nothing: yesterday's and this month's spending (Wise,
USD with a rough yen figure), what was bought yesterday, last night's sleep, today's meals, and study (Study Focus).
The schedule, writing and what is being made come from data the page already has. Same counting as the
"yesterday's record" mail (desk/daily_mail.py), so the two never disagree.
"""
import json
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import daily_mail as dm  # noqa: E402

USD_JPY = 150  # a rough figure for the yen line only; desk/data/blog/site.json "usd_jpy" changes it


def usd_jpy():
    v = dm._read(dm._path("blog", "site.json"), {}).get("usd_jpy")
    return v if isinstance(v, (int, float)) and 50 < v < 400 else USD_JPY


def money(today):
    try:
        import wise_report
        import wise_sync
        import wise_analysis
    except ImportError:
        return None
    if not os.path.exists(os.path.join(wise_sync.wise_dir(), "activities.json")):
        return None
    y = (today - timedelta(days=1)).isoformat()
    month = wise_report.labelled(wise_sync.summary(start=today.replace(day=1).isoformat(), end=today.isoformat(), today=today.isoformat())["items"])
    yday = [a for a in month if a.get("date") == y] if today.day > 1 else wise_report.labelled(wise_sync.summary(start=y, end=y)["items"])
    bought = sorted((a for a in yday if wise_analysis.spent_amount(a) > 0), key=lambda a: -wise_analysis.spent_amount(a))
    limits = wise_sync.read_json("limits.json", {}) if hasattr(wise_sync, "read_json") else {}
    return {"yesterday": wise_analysis.spent_total(yday), "month": wise_analysis.spent_total(month),
            "monthLimit": (limits or {}).get("month"), "rate": usd_jpy(),
            "bought": [{"title": a.get("title") or "", "usd": round(wise_analysis.spent_amount(a), 2), "category": a.get("category") or ""} for a in bought[:5]],
            "boughtCount": len(bought), "fresh": dm.wise_fresh(today.isoformat())}


def summary(today=None):
    today = today or date.today()  # the Mac's own clock, like the rest of the day counting
    t, y = today.isoformat(), (today - timedelta(days=1)).isoformat()
    last = dm.body_day(y)        # last night's sleep is the record of this morning
    now = dm.body_day(t)
    out = {"today": t, "yesterday": y,
           "sleep": last["sleep"], "sleepGoal": ((last["targets"] or {}).get("total_min") or {}).get("target") or 480,
           "meals": {"count": len(now["meals"]), "kcal": now["kcal"], "protein": now["protein"],
                     "target": ((now["targets"] or {}).get("energy_kcal") or {}).get("target"), "labels": [m["label"] for m in now["meals"]][:4]},
           "focus": dm.focus_day(t), "money": None}
    try:
        out["money"] = money(today)
    except Exception as e:  # a broken Wise file must not take Home down
        out["moneyError"] = type(e).__name__
    return out


if __name__ == "__main__":
    print(json.dumps(summary(), ensure_ascii=False, indent=1))
