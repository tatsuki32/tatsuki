"""The Secretary's chat on the Mac (secretary/src/chat.js is the cloud side, secretary/public/chat.js the tab).

The cloud takes his messages day and night. Every 10 seconds, inside secretary.relay_poll, this Mac
  - takes the new records into body/records.json and wise/receipts.json, the files the Desk already reads,
  - keeps every message and photo in desk/data/secretary/chat/ (the private backup repository gets it with the rest),
  - sends all the older records up, so questions are answered from the whole history and not from a few weeks,
  - hands the work he approved to Claude Code (secretary.claude_queue), and tells the chat when it started.
Every 5 minutes it writes what changed to the master sheet, "Tatsuki Life Dashboard", through the same Apps Script the
morning bots use (lifeos/22-morning-bots/Secretary.js, doPost). Until that script is there, the rows wait.

  python3 desk/secretary_chat.py status | sheet
"""
import base64
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lifebots  # noqa: E402
import lifelog  # noqa: E402

SOURCE = "secretary"
ID = re.compile(r"[\w.:-]{1,80}")
PUSH = 60          # older records a beat
SHEET_EVERY = 300
SHEET_BATCH = 60
BANK_EVERY = 3600
_beat = {"ack": {"recs": [], "msgs": []}, "targets": "", "sheetAt": 0.0, "bankAt": 0.0, "bank": []}


def folder(*parts):
    return os.path.join(os.environ.get("SECRETARY_DIR") or os.path.join(lifelog.data_dir(), "secretary"), "chat", *parts)


def _fp(v):
    return hashlib.sha1(json.dumps(v, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


# ---------- up: everything the Desk has ------------------------------------------------

def up_rec(r):
    """A Desk record in the chat's shape. None for one that is not settled (still to review) and never was."""
    if not isinstance(r, dict) or not r.get("id") or not lifelog._date_ok(r.get("date")):
        return None
    gone = r.get("status") == "discarded"
    if r.get("status") not in ("confirmed", "discarded") or r.get("kind") not in lifelog.KINDS:
        return None
    out = {"id": str(r["id"])[:80], "kind": r["kind"], "date": r["date"], "time": str(r.get("time") or ""), "label": r.get("label") or "",
           "values": r.get("values") or {}, "items": [str(i)[:120] for i in r.get("items") or []][:40], "note": str(r.get("note") or "")[:300],
           "src": str(r.get("source") or "")[:20], "deleted": gone, "at": int(r.get("at") or 0) * 1000}
    for k in ("sets", "pay", "use"):
        if r.get(k):
            out[k] = r[k]
    if r.get("estimated"):
        out["est"] = True
    return out if ID.fullmatch(out["id"]) else None


def bank_days():
    """What left his card each day, by category: the Money page's own numbers. Only days and sums go up, no single payment."""
    try:
        import wise_analysis
        import wise_report
        import wise_sync
        if not os.path.exists(os.path.join(wise_sync.wise_dir(), "activities.json")):
            return []
        items = wise_report.labelled(wise_sync.summary(start="2000-01-01", end="2999-12-31")["items"])
    except Exception as e:  # noqa: BLE001 -- the chat works without the bank
        print("secretary chat bank:", type(e).__name__, e, file=sys.stderr, flush=True)
        return []
    days = {}
    for a in items:
        if wise_analysis.spent_amount(a):
            days.setdefault(a["date"], []).append(a)
    out = []
    for d, xs in sorted(days.items()):
        cats = wise_report.by_category(xs)
        out.append({"id": "bank-" + d, "kind": "bank", "date": d, "label": "Card spending that day",
                    "values": {"usd": round(sum(c["usd"] for c in cats), 2)}, "items": [f"{c['name']} ${c['usd']:g}" for c in cats[:12]], "src": "bank", "at": 0})
    return out


def _sync():
    return lifelog.read_json(folder("sync.json"), {})


def outgoing(now):
    """The records whose version the cloud does not have yet, oldest first. Returns (records, {id: fingerprint})."""
    sent = _sync()
    rows = [up_rec(r) for p in (lifelog.bp("records.json"), lifelog.receipts_path()) for r in lifelog.read_json(p, {}).values()]
    if now - _beat["bankAt"] > BANK_EVERY:
        _beat["bank"], _beat["bankAt"] = bank_days(), now
    out, marks = [], {}
    for r in sorted((r for r in rows + _beat["bank"] if r), key=lambda r: (r["date"], r["id"])):
        fp = _fp(r)
        if sent.get(r["id"]) != fp and not (r.get("deleted") and r["id"] not in sent):
            out.append(r)
            marks[r["id"]] = fp
            if len(out) >= PUSH:
                break
    return out, marks


def body(now=None, claude=None):
    """b.chat of the next poll, and what to remember once the cloud has answered."""
    now = now or time.time()
    recs, marks = outgoing(now)
    out = {"ack": _beat["ack"], "recs": recs, "jobs": [{"id": x["chat"], "state": {"waiting": "queued"}.get(x.get("state"), x.get("state"))}
                                                       for x in (claude or []) if x.get("chat") and x.get("told") != x.get("state")]}
    t = json.loads(lifebots.targets_param())
    fp = _fp(t)
    if t and fp != _beat["targets"]:
        out["targets"] = t
    return out, {"marks": marks, "targets": fp, "jobs": {j["id"]: j["state"] for j in out["jobs"]}}


def sent(keep):
    if keep["marks"]:
        lifelog.write_json(folder("sync.json"), {**_sync(), **keep["marks"]})
    _beat["targets"] = keep["targets"]
    _beat["ack"] = {"recs": [], "msgs": []}


# ---------- down: what he said ---------------------------------------------------------

def _raw(r):
    return {"kind": r.get("kind"), "date": r.get("date"), "label": r.get("label"), "items": r.get("items") or [], "sets": r.get("sets") or [], "uncertain": [],
            "values": [{"key": k, "number": v if isinstance(v, (int, float)) and not isinstance(v, bool) else None, "text": v if isinstance(v, str) else None}
                       for k, v in (r.get("values") or {}).items()]}


def take_recs(rows, now=None):
    """The chat's records into the Desk's own files. Returns the [id, version] pairs that are settled here."""
    now, ack, ticks, marks = int(now or time.time()), [], [], {}
    if not rows:
        return ack
    with lifelog.locked():
        stores = {False: lifelog.read_json(lifelog.bp("records.json"), {}), True: lifelog.read_json(lifelog.receipts_path(), {})}
        for r in rows:
            rid, money = str(r.get("id") or ""), r.get("kind") == "receipt"
            if not ID.fullmatch(rid):
                continue
            ack.append([rid, r.get("up")])
            store, old = stores[money], stores[money].get(rid)
            if r.get("deleted"):
                if old:
                    old.update(status="discarded", at=now)
                    marks[rid] = _fp(up_rec(old))
                continue
            rec = lifelog.check(_raw(r), r.get("date"), typed=True)
            if rec is None:
                continue
            # his phone may be a day ahead of the Desk's clock (Japan, Australia): that is not a doubt
            if rec["doubts"] == ["date"] and r["date"] <= (date.fromisoformat(lifelog.today()) + timedelta(days=1)).isoformat() and r["date"] > "2020":
                rec["doubts"], rec["status"] = [], "confirmed"
            new = {**(old or {}), **rec, "id": rid, "at": now, "time": str(r.get("time") or ""), "source": (old or {}).get("source") or SOURCE,
                   "note": (old or {}).get("note") or str(r.get("note") or "")[:300], "photo": (old or {}).get("photo")}
            if r.get("photo"):
                new["chatPhoto"] = str(r["photo"])[:40]
            if money:
                usd = (r.get("values") or {}).get("usd")
                if isinstance(usd, (int, float)):
                    new["values"]["usd"] = usd
                new["pay"], new["use"] = r.get("pay") or "", r.get("use") or ""
            store[rid] = new
            marks[rid] = _fp(up_rec(new))
            if not money:
                ticks.append(new)
        lifelog.write_json(lifelog.bp("records.json"), stores[False])
        lifelog.write_json(lifelog.receipts_path(), stores[True])
    lifelog.write_json(folder("sync.json"), {**_sync(), **marks})  # what came down does not go up again
    lifelog.mark_log_habits(ticks)
    return ack


def take_msgs(rows, get=None):
    """Every message into messages/<month>.json, every photo into photos/. Returns the pairs that are kept here."""
    ack, months = [], {}
    for m in rows or []:
        mid = str(m.get("id") or "")
        if not re.fullmatch(r"[a-z0-9]{6,40}", mid):
            continue
        if m.get("photo"):
            path = folder("photos", mid + ".jpg")
            if not os.path.exists(path):
                try:
                    p = get("GET", "/api/chat/photo/" + mid) if get else None
                    data = base64.b64decode(p["data"]) if p else b""
                except (OSError, ValueError, KeyError, TypeError):
                    data = b""
                if not data:
                    continue  # asked again on the next beat
                os.makedirs(folder("photos"), mode=0o700, exist_ok=True)
                with open(path + ".tmp", "wb") as f:
                    f.write(data)
                os.replace(path + ".tmp", path)
        months.setdefault(datetime.fromtimestamp((m.get("at") or 0) / 1000).strftime("%Y-%m"), {})[mid] = m
        ack.append([mid, m.get("up")])
    for month, new in months.items():
        path = folder("messages", month + ".json")
        lifelog.write_json(path, {**lifelog.read_json(path, {}), **new})
    return ack


def job_text(j):
    """The request for Claude Code. He has read the plan and pressed OK in the chat."""
    if j.get("kind") == "build":
        return ("Tatsuki asked for this in the Secretary's chat, read the plan below and pressed \"OK, build it\". That is his approval of this plan. "
                "Build the smallest version that does it, test it, and put it into main the usual way. Ask him before anything the plan does not say.\n\n"
                f"Title: {j.get('title')}\n\nThe plan:\n{j.get('plan')}\n\nHis own words:\n{j.get('asked')}")
    return f"Tatsuki asked for this in the Secretary's chat.\n\n{j.get('plan')}\n\nHis own words:\n{j.get('asked')}"


def take(got, queue, get=None):
    """What the poll brought. queue(job, text) hands one job to Claude Code, once."""
    c = (got or {}).get("chat") or {}
    _beat["ack"] = {"recs": take_recs(c.get("recs")), "msgs": take_msgs(c.get("msgs"), get)}
    for j in c.get("jobs") or []:
        if re.fullmatch(r"j[a-z0-9]{6,40}", str(j.get("id") or "")):
            queue(j["id"], job_text(j)[:6000])


# ---------- the master sheet -----------------------------------------------------------

LOG_TAB = "記録"
KIND_JA = {"temperature": "体温", "body": "体重・体組成", "sleep": "睡眠", "steps": "歩数", "workout": "筋トレ", "glucose": "血糖値", "study": "勉強",
           "meal_photo": "食事", "meal_screen": "食事（1日分）", "screen_time": "画面時間", "receipt": "支出"}
SLEEP = {"総睡眠時間(分)": "total_min", "夜間睡眠時間(分)": "night_min", "昼寝時間(分)": "nap_min", "呼吸品質(点)": "breath_quality", "平均心拍(bpm)": "hr_avg", "平均HRV(ms)": "hrv_avg",
         "平均SpO2(%)": "spo2_avg", "平均呼吸数(brpm)": "breath_rate", "就寝時刻": "bedtime", "起床時刻": "wake_time"}
BODY = {"体重(kg)": "weight_kg", "BMI": "bmi", "体脂肪率(%)": "body_fat_pct", "骨格筋率(%)": "skeletal_muscle_pct", "除脂肪体重(kg)": "lean_mass_kg", "皮下脂肪率(%)": "subcutaneous_fat_pct",
        "内臓脂肪": "visceral_fat", "体水分率(%)": "body_water_pct", "筋肉量(kg)": "muscle_mass_kg", "骨量(kg)": "bone_mass_kg", "たんぱく質率(%)": "protein_pct", "BMR(kcal)": "bmr_kcal", "代謝年齢": "metabolic_age"}
MEAL = {"エネルギー(kcal)": "energy_kcal", "たんぱく質(g)": "protein_g", "脂質(g)": "fat_g", "炭水化物(g)": "carb_g", "カルシウム(mg)": "calcium_mg", "マグネシウム(mg)": "magnesium_mg", "鉄(mg)": "iron_mg",
        "亜鉛(mg)": "zinc_mg", "ビタミンA(µg)": "vitamin_a_ug", "ビタミンD(µg)": "vitamin_d_ug", "ビタミンB1(mg)": "vitamin_b1_mg", "ビタミンB2(mg)": "vitamin_b2_mg", "ビタミンB6(mg)": "vitamin_b6_mg",
        "ビタミンC(mg)": "vitamin_c_mg", "食物繊維(g)": "fiber_g", "飽和脂肪酸(g)": "saturated_fat_g", "塩分(g)": "salt_g"}
DAY_TABS = {"sleep": ("sleep", SLEEP), "steps": ("steps", {"歩数": "steps"}), "体重": ("body", BODY)}


def log_row(r):
    v = r.get("values") or {}
    nums = "、".join(f"{lifelog.KINDS[r['kind']]['values'][k]['label']} {x:g}{lifelog.KINDS[r['kind']]['values'][k].get('unit', '')}" if isinstance(x, (int, float))
                    else f"{lifelog.KINDS[r['kind']]['values'][k]['label']} {x}" for k, x in v.items() if k in lifelog.KINDS[r["kind"]]["values"] and k not in ("amount", "currency", "category"))
    return {"id": r["id"], "日付": r["date"], "時刻": r.get("time") or "", "種類": KIND_JA.get(r["kind"], r["kind"]), "内容": r.get("label") or "", "数値": nums,
            "体温(℃)": v.get("temp_c", ""), "kcal": v.get("energy_kcal", ""), "金額": v.get("amount", ""), "通貨": v.get("currency", ""), "USD": v.get("usd", ""), "カテゴリ": v.get("category", ""),
            "払い方": r.get("pay") or "", "品目": "; ".join(r.get("items") or [])[:1000], "メモ": r.get("note") or "", "出どころ": r.get("src") or "", "削除": "TRUE" if r.get("deleted") else ""}


def sheet_rows():
    """tab -> {key: row}. Every record goes to 記録. The older tabs get the days and purchases that did not come from that sheet itself."""
    raw = list(lifelog.read_json(lifelog.bp("records.json"), {}).values())
    recs = [r for r in map(up_rec, raw + list(lifelog.read_json(lifelog.receipts_path(), {}).values())) if r]
    out = {LOG_TAB: {r["id"]: log_row(r) for r in recs}}
    for tab, (kind, cols) in DAY_TABS.items():
        days = {}
        for r in sorted((r for r in recs if r["kind"] == kind and r["src"] != "sheet" and not r["deleted"]), key=lambda r: r["at"]):
            row = {c: r["values"][k] for c, k in cols.items() if k in r["values"]}
            if row:
                days.setdefault(r["date"], {"日付": r["date"]}).update(row)
        out[tab] = days
    live = [r for r in raw if r.get("status") == "confirmed"]
    own = {r["date"] for r in live if r.get("kind") in ("meal_photo", "meal_screen") and r.get("source") != "sheet"}
    series, _ = lifelog.daily_series(live)
    scores = lifelog.meal_scores(series, lifelog.read_json(lifelog.bp("targets.json"), {}))
    out["meal_daily"] = {}
    for d in own:
        row = {c: round(series[k][d], 1) for c, k in MEAL.items() if d in series.get(k, {})}
        memo = " / ".join(r.get("label") or "" for r in live if r["date"] == d and r["kind"] == "meal_photo")
        out["meal_daily"][d] = {"日付": d, **row, "食事内容メモ": memo[:1000], **({"完璧度(%)": f"{scores[d]:.0f}%"} if d in scores else {})}
    out["outcome"] = {}
    for r in recs:
        if r["kind"] == "receipt" and r["src"] not in ("sheet", "money-bot"):  # the money bot wrote its own rows there
            v = r["values"]
            out["outcome"][r["id"]] = {"id": r["id"], "日付": r["date"], "カテゴリ": v.get("category", ""), "店名": r["label"], "金額": v.get("usd", ""), "元の金額": v.get("amount", ""), "通貨": v.get("currency", ""),
                                       "払い方": r.get("pay") or "", "用途": r.get("use") or "", "品目": "; ".join(r["items"])[:1000], "deleted": "TRUE" if r["deleted"] else ""}
    return out


def _post(url, payload):
    req = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode(), headers={"content-type": "application/json", "user-agent": lifebots.UA})
    with urllib.request.urlopen(req, timeout=120) as r:  # Apps Script answers through a redirect that urllib follows as a GET
        return json.loads(r.read().decode())


def sheet_pass(post=_post, now=None):
    """Writes the rows that changed. Returns how many, or None when there is nowhere to write yet."""
    now = now or time.time()
    url, key = lifebots.config().get("url", ""), lifebots.key()
    st = lifelog.read_json(folder("sheet.json"), {})
    done = st.get("rows") or {}
    todo = [(tab, k, row, _fp(row)) for tab, rows in sheet_rows().items() for k, row in sorted(rows.items())]
    todo = [x for x in todo if done.get(x[0] + "|" + x[1]) != x[3]]
    save = lambda **kw: lifelog.write_json(folder("sheet.json"), {**st, "rows": done, "waiting": len(todo), **kw})  # noqa: E731
    if not todo:
        if st.get("waiting"):
            save(error="", at=int(now))
        return 0
    if not url or not key:
        save(error="The Apps Script's address or key is not on this Mac")
        return None
    tab = todo[0][0]
    part = [x for x in todo if x[0] == tab][:SHEET_BATCH]
    try:
        out = post(url, {"key": key, "op": "upsert", "tab": tab, "rows": [x[2] for x in part]})
        if not out.get("ok"):
            raise ValueError(str(out.get("error") or "refused"))
    except (OSError, ValueError) as e:
        # a page instead of JSON: the script does not know doPost yet (Secretary.js has to be added and deployed once)
        save(error="The sheet's script needs Secretary.js" if isinstance(e, json.JSONDecodeError) else f"The sheet could not be reached ({type(e).__name__}: {str(e)[:80]})", tried=int(now))
        return None
    for t, k, _, fp in part:
        done[t + "|" + k] = fp
    todo = [x for x in todo if x not in part]
    save(error="", at=int(now))
    return len(part)


def tick(now=None):
    """Once a minute from secretary.watch: quick while rows wait, hourly while the script is not ready."""
    now = now or time.time()
    st = lifelog.read_json(folder("sheet.json"), {})
    if now - _beat["sheetAt"] < (3600 if st.get("error") else 50 if st.get("waiting") else SHEET_EVERY):
        return None
    _beat["sheetAt"] = now
    return sheet_pass(now=now)


def status():
    st = lifelog.read_json(folder("sheet.json"), {})
    return {"sentUp": len(_sync()), "sheetRows": len(st.get("rows") or {}), "sheetWaiting": st.get("waiting", 0), "sheetError": st.get("error", "")}


if __name__ == "__main__":
    if (sys.argv[1:] or ["status"])[0] == "sheet":
        print("written:", sheet_pass())
    print(json.dumps(status(), ensure_ascii=False, indent=1))
