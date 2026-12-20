#!/usr/bin/env python3
"""Rakuten Affiliate (Rakuten ROOM included) on the Money screen.

Rakuten has no report API for individual partners, so a weekly scheduled task
(`desk-rakuten-weekly`, Claude in Chrome on the person's signed-in Chrome) reads
the report pages and hands the numbers to `put`. Nothing is sent anywhere.

Input of `put` (one JSON file):
  {"months": {"2026-12": {"days":   [{"date","clicks","sales","price","reward"}],
                          "orders": [{"at","item","shop","genre","price","reward","status","link"}],
                          "by":     {"via": {"楽天ROOM": 100}, "device": {...}, "genre": {...}}}},
   "paid":   [{"month": "2026-08", "amount": 30, "date": "2026-10-10"}]}
status is pending | confirmed | void (Japanese 未確定 / 確定 / 破棄 are accepted too).

Files in desk/data/rakuten/ (RAKUTEN_DIR): orders.json, days.json, by.json, paid.json, state.json.

  python3 desk/rakuten_aff.py put <file>     store what the weekly task read
  python3 desk/rakuten_aff.py fail "<why>"   the weekly task could not read (keeps the old numbers)
  python3 desk/rakuten_aff.py status [YYYY-MM]
"""
import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
STATUS = {"未確定": "pending", "確定": "confirmed", "破棄": "void",
          "pending": "pending", "confirmed": "confirmed", "void": "void"}


def folder():
    d = os.environ.get("RAKUTEN_DIR") or os.path.join(ROOT, "data", "rakuten")
    os.makedirs(d, exist_ok=True)
    return d


def _read(name, default):
    try:
        with open(os.path.join(folder(), name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(name, value):
    p = os.path.join(folder(), name)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def _num(v):
    if v in (None, ""):
        return 0
    if isinstance(v, (int, float)):
        return v
    s = str(v).replace(",", "").replace("¥", "").replace("円", "").strip()
    try:
        return int(s) if s.lstrip("-").isdigit() else float(s)
    except ValueError:
        return 0


def _now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def order_key(o):
    """The same order read twice is one order: when it happened + what + how much."""
    return f"{o.get('at', '')}|{(o.get('item') or '')[:80]}|{_num(o.get('price'))}"


def put(data):
    if not isinstance(data, dict) or not isinstance(data.get("months", {}), dict):
        raise ValueError("expected {\"months\": {...}}")
    orders = _read("orders.json", {})
    days = _read("days.json", {})
    by = _read("by.json", {})
    now = _now()
    added = changed = 0
    for month, m in (data.get("months") or {}).items():
        if len(month) != 7 or month[4] != "-":
            raise ValueError(f"bad month {month!r}")
        if m.get("days") is not None:  # the report shows a whole month at a time: replace it
            for k in [k for k in days if k.startswith(month)]:
                del days[k]
            for d in m["days"]:
                date = str(d.get("date", ""))[:10]
                if not date.startswith(month):
                    continue
                days[date] = {k: _num(d.get(k)) for k in ("clicks", "sales", "price", "reward")}
        if m.get("by"):
            by[month] = m["by"]
        for o in m.get("orders") or []:
            row = {"at": str(o.get("at", "")).strip(), "item": (o.get("item") or "").strip(),
                   "shop": (o.get("shop") or "").strip(), "genre": (o.get("genre") or "").strip(),
                   "price": _num(o.get("price")), "reward": _num(o.get("reward")),
                   "status": STATUS.get(str(o.get("status", "")).strip(), "pending"),
                   "link": (o.get("link") or "").strip(), "via": (o.get("via") or "").strip(),
                   "device": (o.get("device") or "").strip()}
            if not row["at"]:
                continue
            k = order_key(row)
            old = orders.get(k)
            if not old:
                row["seen"] = now
                orders[k] = row
                added += 1
                continue
            for f in ("status", "reward"):  # only what Rakuten itself changes later
                if old.get(f) != row[f]:
                    old[f] = row[f]
                    old["changed"] = now
                    changed += 1
            for f in ("via", "device", "shop", "genre", "link"):
                if row[f] and not old.get(f):
                    old[f] = row[f]
    paid = _read("paid.json", {})
    for p in data.get("paid") or []:
        mo = str(p.get("month", ""))[:7]
        if mo:
            paid[mo] = {"amount": _num(p.get("amount")), "date": str(p.get("date", ""))[:10]}
    _write("orders.json", orders)
    _write("days.json", days)
    _write("by.json", by)
    _write("paid.json", paid)
    st = _read("state.json", {})
    st.update({"lastRead": now, "error": "", "errorAt": ""})
    _write("state.json", st)
    return {"added": added, "changed": changed, "orders": len(orders)}


def fail(why):
    st = _read("state.json", {})
    st.update({"error": str(why)[:300], "errorAt": _now()})
    _write("state.json", st)
    return st


def _prev(month):
    y, m = int(month[:4]), int(month[5:7])
    return f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"


def month_sum(month, days=None, orders=None):
    days = _read("days.json", {}) if days is None else days
    orders = _read("orders.json", {}) if orders is None else orders
    ds = [v for k, v in days.items() if k.startswith(month)]
    os_ = [o for o in orders.values() if o["at"].startswith(month)]
    clicks = sum(d["clicks"] for d in ds)
    live = [o for o in os_ if o["status"] != "void"]
    sales = len(live) if os_ else sum(d["sales"] for d in ds)
    out = {"month": month, "clicks": clicks, "sales": sales,
           "price": sum(o["price"] for o in live) if os_ else sum(d["price"] for d in ds),
           "pending": sum(o["reward"] for o in live if o["status"] == "pending") if os_ else sum(d["reward"] for d in ds),
           "confirmed": sum(o["reward"] for o in live if o["status"] == "confirmed"),
           "void": sum(1 for o in os_ if o["status"] == "void")}
    out["cvr"] = round(sales / clicks * 100, 2) if clicks else None
    return out


def view(month=None):
    month = month or dt.date.today().strftime("%Y-%m")
    days, orders = _read("days.json", {}), _read("orders.json", {})
    rows = sorted((o for o in orders.values() if o["at"][:7] in (month, _prev(month))),
                  key=lambda o: o["at"], reverse=True)
    paid = _read("paid.json", {})
    st = _read("state.json", {})
    return {"month": month, "now": month_sum(month, days, orders), "before": month_sum(_prev(month), days, orders),
            "orders": rows, "by": _read("by.json", {}).get(month) or {},
            "days": [{"date": k, **v} for k, v in sorted(days.items()) if k.startswith(month)],
            "paid": [{"month": k, **v} for k, v in sorted(paid.items(), reverse=True)],
            "paidTotal": sum(v["amount"] for v in paid.values()),
            "lastRead": st.get("lastRead", ""), "error": st.get("error", ""), "errorAt": st.get("errorAt", "")}


def home(today=None):
    """One line for Home: last 7 days, only when something sold (or reading broke)."""
    today = today or dt.date.today()
    since = (today - dt.timedelta(days=7)).isoformat()
    os_ = [o for o in _read("orders.json", {}).values() if o["at"][:10] >= since and o["status"] != "void"]
    st = _read("state.json", {})
    return {"sales": len(os_), "reward": sum(o["reward"] for o in os_),
            "pending": any(o["status"] == "pending" for o in os_),
            "items": [o["item"][:40] for o in sorted(os_, key=lambda o: o["at"], reverse=True)[:3]],
            "error": st.get("error", ""), "lastRead": st.get("lastRead", "")}


def main(argv):
    if len(argv) >= 2 and argv[0] == "put":
        with open(argv[1], encoding="utf-8") as f:
            print(json.dumps(put(json.load(f)), ensure_ascii=False))
    elif len(argv) >= 2 and argv[0] == "fail":
        print(json.dumps(fail(" ".join(argv[1:])), ensure_ascii=False))
    elif argv and argv[0] == "status":
        print(json.dumps(view(argv[1] if len(argv) > 1 else None), ensure_ascii=False, indent=1))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
