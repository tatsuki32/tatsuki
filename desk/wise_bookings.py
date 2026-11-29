#!/usr/bin/env python3
"""Tatsuki's Desk — flights and stays from booking mail, matched to the Wise payments (2026-11-29).

The scheduled task desk-money-upcoming reads the booking confirmations in Gmail and hands over short records
(no mail text, no names, no confirmation numbers): a flight's route, flight numbers and day, a stay's place, nights
and price, and how it was paid. They are kept in wise/bookings.json for good, past ones too, so the お金 page can say
what a payment was ("LIS → OSL · Mar 17") and how much a night cost.

A payment matches a booking when the currency is the same, the amount is within 5% (a hotel adds a fee or
rounds), the payment is in a travel category (or not sorted yet), and it falls in the booking's window: for a stay paid
at the property, during the stay (a day either side); otherwise from three days before the booking was made to three
days after the trip.
A stay with no matching card payment was most likely paid in cash at the property.

    python3 desk/wise_bookings.py put <file>    {"items": [...]} — merged by id
    python3 desk/wise_bookings.py show          what is kept

Requirements: https://claude.ai/artifact/49jQbT766PZ1EWfQGDTGSf
"""
import datetime as dt
import json
import re
import sys

import wise_sync

DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
CODE = re.compile(r"[A-Z]{3}")
FLIGHT = re.compile(r"[A-Z0-9]{2}\d{1,4}")
KINDS = ("flight", "stay")
PAYS = ("card", "property", "cash", "unknown")
NEAR = 0.05
DAYS = 3
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _date(v):
    return v if isinstance(v, str) and DATE.fullmatch(v) else None


def clean(raw):
    """One short record or None. Only these fields are kept, so no mail text comes along."""
    if not isinstance(raw, dict) or raw.get("kind") not in KINDS or not _date(raw.get("date")) or not str(raw.get("id") or "").strip():
        return None
    end = _date(raw.get("end"))
    if end and end < raw["date"]:
        return None
    price = raw.get("price")
    money = None
    if isinstance(price, dict) and isinstance(price.get("value"), (int, float)) and not isinstance(price.get("value"), bool) and 0 < price["value"] < 1e10 \
            and CODE.fullmatch(str(price.get("currency"))):
        money = {"value": float(price["value"]), "currency": price["currency"]}
    route = [str(c).upper() for c in (raw.get("route") or []) if CODE.fullmatch(str(c).upper())][:6] if raw["kind"] == "flight" else []
    flights = [str(f).upper() for f in (raw.get("flights") or []) if FLIGHT.fullmatch(str(f).upper())][:6] if raw["kind"] == "flight" else []
    nights = None
    if raw["kind"] == "stay" and end:
        nights = (dt.date.fromisoformat(end) - dt.date.fromisoformat(raw["date"])).days or None
    return {"id": str(raw["id"])[:80], "kind": raw["kind"], "title": str(raw.get("title") or "")[:80], "place": str(raw.get("place") or "")[:80],
            "date": raw["date"], "end": end, "nights": nights, "route": route, "flights": flights, "price": money,
            "booked": _date(raw.get("booked")), "pay": raw.get("pay") if raw.get("pay") in PAYS else "unknown",
            "via": str(raw.get("via") or "")[:40], "canceled": bool(raw.get("canceled"))}


def saved():
    return wise_sync.read_json("bookings.json", {"items": {}})


def put(new):
    """Merges by id: a later reading of the same booking replaces it. Nothing is dropped for being in the past."""
    store = saved()
    items = store.setdefault("items", {})
    kept = 0
    for raw in (new.get("items") or []):
        rec = clean(raw)
        if rec:
            items[rec["id"]] = rec
            kept += 1
    wise_sync.write_json("bookings.json", store)
    return {"saved": kept, "dropped": len(new.get("items") or []) - kept, "total": len(items)}


def _short(iso):
    return f"{MONTHS[int(iso[5:7]) - 1]} {int(iso[8:10])}"


def label(b):
    """"LIS → OSL · XQ820 · Mar 17" or "Harbor Hostel · 1 night · Mar 16"."""
    if b["kind"] == "flight":
        parts = [" → ".join(b["route"]) or b["title"], " / ".join(b["flights"]), _short(b["date"])]
    else:
        n = b.get("nights")
        parts = [b["title"] or b["place"], f"{n} night{'s' if n != 1 else ''}" if n else "", _short(b["date"]) + (f"–{_short(b['end'])}" if b.get("end") else "")]
    return " · ".join(p for p in parts if p)


TRAVEL = ("航空券", "宿泊", "旅行・宿泊", "交通", "未分類")  # a payment the owner put anywhere else is never a booking


def _window(b):
    if b["kind"] == "stay" and b["pay"] != "card":  # paid at the property: during the stay, a day either side
        return dt.date.fromisoformat(b["date"]) - dt.timedelta(days=1), dt.date.fromisoformat(b.get("end") or b["date"]) + dt.timedelta(days=1)
    start = dt.date.fromisoformat(b.get("booked") or b["date"]) - dt.timedelta(days=DAYS)
    end = dt.date.fromisoformat(b.get("end") or b["date"]) + dt.timedelta(days=DAYS)
    return start, end


def match(items):
    """Puts a["trip"] (the words) and a["booking"] (the id) on each Wise payment that is one of the bookings.
    Each payment and each booking is used once, nearest amount first. Returns {booking id: payment id}."""
    books = [b for b in saved().get("items", {}).values() if b.get("price") and not b.get("canceled")]
    pairs = []
    for b in books:
        lo, hi = _window(b)
        want = b["price"]["value"]
        for a in items:
            if a.get("flow") != "out" or a.get("currency") != b["price"]["currency"] or a.get("value") is None or not a.get("date") \
                    or a.get("category", "未分類") not in TRAVEL:
                continue
            gap = abs(abs(a["value"]) - want) / want
            if gap <= NEAR and lo <= dt.date.fromisoformat(a["date"]) <= hi:
                pairs.append((gap, b["id"], a["id"]))
    used_b, used_a, out = set(), set(), {}
    by_id = {a.get("id"): a for a in items}
    by_b = {b["id"]: b for b in books}
    for gap, bid, aid in sorted(pairs):
        if bid in used_b or aid in used_a:
            continue
        used_b.add(bid)
        used_a.add(aid)
        out[bid] = aid
        by_id[aid]["trip"] = label(by_b[bid])
        by_id[aid]["booking"] = bid
    return out


def stays(items, month, rates):
    """The month's nights: each stay with the nights in that month, its USD, and how it was paid (card when a Wise
    payment matched, otherwise what the mail said, else cash at the property)."""
    matched = match(items)
    paid_usd = {a.get("id"): a.get("usd") for a in items}
    first = dt.date.fromisoformat(month + "-01")
    nxt = dt.date(first.year + (first.month == 12), first.month % 12 + 1, 1)
    rows, nights, usd, known = [], 0, 0.0, 0
    for b in sorted(saved().get("items", {}).values(), key=lambda x: x["date"]):
        if b["kind"] != "stay" or b.get("canceled") or not b.get("end"):
            continue
        s, e = dt.date.fromisoformat(b["date"]), dt.date.fromisoformat(b["end"])
        here = (min(e, nxt) - max(s, first)).days
        if here <= 0:
            continue
        total = b["nights"] or here
        price = b.get("price")
        rate = rates.get(price["currency"]) if price else None
        actual = paid_usd.get(matched.get(b["id"]))  # what the card was really charged, when a payment matched
        cost = round(actual * here / total, 2) if actual else round(price["value"] * rate * here / total, 2) if rate else None
        paid = "card" if b["id"] in matched else ("cash" if b["pay"] in ("property", "cash", "unknown") else b["pay"])
        rows.append({"id": b["id"], "title": b["title"] or b["place"], "place": b["place"], "date": b["date"], "end": b["end"], "nights": here, "usd": cost, "paid": paid})
        nights += here
        if cost is not None:
            usd += cost
            known += here
    return {"month": month, "rows": rows, "nights": nights, "usd": round(usd, 2), "perNight": round(usd / known, 2) if known else None,
            "cash": round(sum(r["usd"] or 0 for r in rows if r["paid"] == "cash"), 2)}


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "show"
    if cmd == "put" and len(sys.argv) > 2:
        with open(sys.argv[2], encoding="utf-8") as f:
            print(json.dumps(put(json.load(f)), ensure_ascii=False))
    else:
        print(json.dumps(saved(), ensure_ascii=False, indent=1))
