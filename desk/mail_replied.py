#!/usr/bin/env python3
"""Replies: an email you answered in Gmail leaves Replies by itself.

Every 10 minutes (the server on 4747 only) it looks at the mail items still waiting in Replies.
For each one it reads its Gmail thread's labels and senders only (no body). When the newest message
in the thread is your own (SENT), the item is closed the same way as `sync.py mail-replied`.
Personal Gmail uses the Inbox Cleanup connection (desk/gmail_clean.py, gmail.modify);
the university Gmail uses desk/unimail.py. Nothing is sent and nothing in Gmail changes.

  python3 desk/mail_replied.py plan   # what would close now (changes nothing)
  python3 desk/mail_replied.py once   # close them
"""
import json
import os
import re
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))


EVERY = 600
NEEDS = {"Action needed", "Reply drafted", "要対応", "返信案あり"}
DAYS_BACK = 21
LOCK = threading.Lock()
STATE = {"at": 0, "closed": 0, "error": ""}


def thread_of(item):
    """Gmail's API thread id from the item: its `thread`, or the web link's thread-f:<decimal>."""
    if item.get("thread"):
        return str(item["thread"]).rsplit("/", 1)[-1]
    m = re.search(r"thread-f:(\d+)", item.get("gmail_url") or "")
    if m:
        return format(int(m.group(1)), "x")
    m = re.search(r"#[a-z]+/([0-9a-f]{16})\b", item.get("gmail_url") or "")
    return m.group(1) if m else ""


def waiting():
    """[(day, key, thread, account)] for mail still waiting in Replies, newest day first, one per key."""
    import sync  # lazy: sync -> server -> mail_replied would be circular
    days = sorted((d for d in sync.feed_docs("days") if d.get("id")), key=lambda d: d["id"], reverse=True)[:DAYS_BACK]
    seen, closed, out = set(), set(), []
    for d in days:
        doc = d.get("data") or d
        for i in doc.get("items") or []:
            k = i.get("key")
            if not k or i.get("priority") not in NEEDS:
                continue
            if (i.get("status") or "pending") != "pending":
                closed.add(k)
                continue
            if k in seen or k in closed:
                continue
            seen.add(k)
            tid = thread_of(i)
            if tid:
                out.append((d["id"], k, tid, i.get("account") or ""))
    return [x for x in out if x[1] not in closed]


def _mine_personal(tids):
    import gmail_clean
    if not gmail_clean.connected():
        return {}
    res = {}
    for tid in tids:
        try:
            msgs = gmail_clean.gmail("GET", f"/threads/{tid}?format=minimal").get("messages") or []
        except Exception:  # a thread that is gone, or Gmail busy: try again next time
            continue
        msgs = [m for m in msgs if "DRAFT" not in (m.get("labelIds") or [])]
        res[tid] = bool(msgs) and "SENT" in (msgs[-1].get("labelIds") or [])
    return res


def _mine_university(tids):
    import unimail
    try:
        if not unimail.status().get("connected"):
            return {}
        return unimail.replied(tids)
    except Exception:
        return {}


def plan():
    rows = waiting()
    mine = {}
    mine.update(_mine_personal([t for _, _, t, a in rows if a != "zen"]))
    mine.update(_mine_university([t for _, _, t, a in rows if a == "zen"]))
    return [{"day": d, "key": k, "thread": t} for d, k, t, _ in rows if mine.get(t)]


def once():
    with LOCK:
        done = 0
        for r in plan():
            try:
                import sync
                sync.cmd_mail_replied(r["day"], r["key"])
                done += 1
            except SystemExit:
                pass
        STATE.update(at=int(time.time()), closed=STATE["closed"] + done, error="")
        return done


def watch():
    time.sleep(90)
    while True:
        try:
            once()
        except Exception as e:  # keep the server alive; say it on the next status
            STATE["error"] = type(e).__name__
        time.sleep(EVERY)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["plan"]:
        print(json.dumps(plan(), ensure_ascii=False, indent=1))
    elif a == ["once"]:
        print(json.dumps({"closed": once()}))
    else:
        print(__doc__)
        sys.exit(2)
