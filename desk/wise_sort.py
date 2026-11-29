#!/usr/bin/env python3
"""Tatsuki's Desk — the お金 page's "To sort" list, the cash wallet, a budget to start from and the income needed (2026-11-29).

- To sort: spending whose shop does not say what it was (未分類), and cafes whose use (just food, a work space,
  a meeting) is not set. Nothing is guessed for these; the page asks. The largest come first.
- Wallet: cash taken out at ATMs this month, less the cash receipts sent to the money bot (wise/receipts.json, pay=cash).
  What is left is cash whose use is not written down yet.
- Suggested budget: the median of each category over the last six finished months, for the owner to change.
  Computed here; no one else supplies a number.
- Income needed: the month's budget + the monthly saving target (Savings tab) + the monthly amount set aside to invest.
  The investing amount is the owner's own number; nothing here says what or how much to invest.

Requirements: https://claude.ai/artifact/49jQbT766PZ1EWfQGDTGSf
"""
import statistics

import wise_analysis
import wise_report
import wise_sync

PURPOSES = {"food": "Just food or drink", "work": "Work space", "meeting": "Meeting"}
BIG = 50  # USD: an unknown this large goes first
SUGGEST_MONTHS = 6
LIVING = ("食料品", "外食・カフェ", "コンビニ", "交通", "宿泊", "通信", "日用品・薬", "サブスク・ツール")


def purposes():
    return wise_sync.read_json("purpose.json", {})


def put_purpose(pid, purpose):
    if not pid or len(str(pid)) > 200 or purpose not in PURPOSES and purpose is not None:
        raise ValueError("bad purpose")
    saved = purposes()
    if purpose is None:
        saved.pop(str(pid), None)
    else:
        saved[str(pid)] = purpose
    wise_sync.write_json("purpose.json", saved)


def is_cafe(title):
    t = (title or "").lower()
    return any(w in t for w in wise_report.CAFE_WORDS)


def to_sort(items):
    """[{id, why, title, date, usd, amountText}] for the period's spending that still needs an answer."""
    chosen, out = purposes(), []
    for a in items:
        if a.get("kind") != "spend" or a.get("flow") != "out":
            continue
        row = {"id": a.get("id"), "title": a.get("title") or a.get("description") or "", "date": a.get("date"), "usd": a.get("usd"), "amountText": a.get("amountText")}
        if a.get("category") == wise_report.UNSORTED:
            out.append({**row, "why": "category"})
        elif a.get("category") == "外食・カフェ" and is_cafe(row["title"]) and a.get("id") not in chosen:
            out.append({**row, "why": "cafe"})
    out.sort(key=lambda r: (0 if r["why"] == "category" and (r["usd"] or 0) >= BIG else 1 if r["why"] == "category" else 2, -(r["usd"] or 0)))
    return out


def wallet(items, month):
    """{withdrawn, recorded, left, count} in USD for one month."""
    withdrawn = round(sum(a["usd"] for a in items if a.get("type") == "CASH_WITHDRAWAL" and a.get("usd") is not None and (a.get("date") or "")[:7] == month), 2)
    recorded, count = 0.0, 0
    for r in wise_sync.read_json("receipts.json", {}).values():
        if r.get("status") == "discarded" or r.get("pay") != "cash" or (r.get("date") or "")[:7] != month:
            continue
        usd = (r.get("values") or {}).get("usd")
        if isinstance(usd, (int, float)):
            recorded += usd
            count += 1
    return {"month": month, "withdrawn": withdrawn, "recorded": round(recorded, 2), "left": round(withdrawn - recorded, 2), "count": count}


def suggest(everything, today):
    """{category: median USD} over the last SUGGEST_MONTHS finished months, living costs only, rounded to 5."""
    month, per = today[:7], {}
    months = []
    for _ in range(SUGGEST_MONTHS):
        month = wise_sync.month_add(month, -1)
        months.append(month)
    for m in months:
        by_cat = {}
        for a in everything:
            if (a.get("date") or "")[:7] == m:
                amount = wise_analysis.spent_amount(a)
                if amount:
                    by_cat[a["category"]] = by_cat.get(a["category"], 0) + amount
        for c in LIVING:
            per.setdefault(c, []).append(by_cat.get(c, 0))
    out = {c: int(round(statistics.median(v) / 5) * 5) for c, v in per.items()}
    return {"months": SUGGEST_MONTHS, "cats": {c: v for c, v in out.items() if v > 0}}


def plan():
    return wise_sync.read_json("plan.json", {})


def put_plan(rec):
    invest = rec.get("invest")
    if invest in ("", None):
        value = None
    else:
        value = float(invest)
        if not 0 <= value <= 1e7:
            raise ValueError("bad amount")
    wise_sync.write_json("plan.json", {**plan(), "invest": value})


def income_needed(budget_total, saving_monthly):
    invest = plan().get("invest")
    if budget_total is None:
        return {"budget": None, "saving": saving_monthly, "invest": invest, "needed": None}
    return {"budget": budget_total, "saving": saving_monthly, "invest": invest,
            "needed": round(budget_total + (saving_monthly or 0) + (invest or 0), 2)}
