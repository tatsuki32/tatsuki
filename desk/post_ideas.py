"""Tafer ideas: the list of post ideas inside Post Studio (desk/data/posts/ideas.json).

One idea per entry. The person (or Claude) adds them; "Make a post" in the page calls the
usual POST /api/posts and keeps the post id here. Scheduled and Posted come from that post
by themselves. Nothing here talks to go.tany.im or to Claude.
"""
import re
import secrets
import threading
import time
from datetime import datetime

import posts

STATUSES = ("idea", "shot", "editing", "queued", "posted")  # ネタ → 撮影済み → 編集中 → 予約済み → 投稿済み
AUTHORS = ("me", "claude")
TEXT = {"title": 200, "type": 80, "series": 80, "hook": 400, "flow": 2000, "takeaway": 600, "shots": 1000,
        "check": 1000, "hypothesis": 600, "priority": 4, "memo": 4000, "scriptUrl": 500, "refUrl": 500}
IDEA_ID = re.compile(r"^idea-\d{8}-[0-9a-f]{4,12}$")
_lock = threading.Lock()


def _path():
    return posts.dp("ideas.json")


def _all():
    v = posts._read(_path(), {})
    return v if isinstance(v, dict) else {}


def _now():
    return int(time.time() * 1000)


def _new_id():
    return f"idea-{datetime.now():%Y%m%d}-{secrets.token_hex(3)}"


def _clean(rec, base):
    out = dict(base)
    for k, n in TEXT.items():
        if k in rec:
            out[k] = str(rec.get(k) or "").strip()[:n]
    if "status" in rec and rec["status"] in STATUSES:
        out["status"] = rec["status"]
    if "author" in rec and rec["author"] in AUTHORS:
        out["author"] = rec["author"]
    if "postId" in rec:
        pid = str(rec.get("postId") or "")
        out["postId"] = pid if posts.POST_ID.match(pid) else ""
    if "deleted" in rec:
        out["deleted"] = bool(rec["deleted"])
    for k in ("scriptUrl", "refUrl"):
        if out.get(k) and not out[k].startswith(("https://", "http://")):
            out[k] = ""
    return out


def _from_post(post):
    """The status a linked post gives: posted beats queued. None when the post says nothing."""
    q = (post or {}).get("queue") or {}
    if (post or {}).get("posted") or any(x.get("status") == "posted" for x in q.values()):
        return "posted"
    if any(x.get("status") in ("waiting", "sending", "preparing", "processing") for x in q.values()):
        return "queued"
    if ((post or {}).get("site") or {}).get("status") == "live":
        return "posted"
    if ((post or {}).get("site") or {}).get("status") == "scheduled":
        return "queued"
    return None


def _sync(ideas):
    """Move ideas forward from their posts. Only forward: a cancelled post leaves the idea where it was."""
    all_posts = posts._all()
    changed = False
    for x in ideas.values():
        if x.get("deleted") or not x.get("postId"):
            continue
        s = _from_post(all_posts.get(x["postId"]))
        if s and STATUSES.index(s) > STATUSES.index(x.get("status") or "idea"):
            x["status"] = s
            x["updatedAt"] = _now()
            changed = True
    return changed


def view():
    with _lock:
        ideas = _all()
        if _sync(ideas):
            posts._write(_path(), ideas)
    all_posts = posts._all()
    items = []
    for x in ideas.values():
        if x.get("deleted"):
            continue
        p = all_posts.get(x.get("postId") or "")
        items.append({**x, "post": {"id": p["id"], "memo": (p.get("memo") or "")[:80]} if p else None})
    items.sort(key=lambda x: (x.get("no") or 10**6, x.get("createdAt") or 0))
    return {"items": items, "statuses": list(STATUSES)}


def add(rec):
    title = str(rec.get("title") or "").strip()
    if not title:
        return 400, {"error": "Write a title"}
    with _lock:
        ideas = _all()
        nos = [x.get("no") or 0 for x in ideas.values()]
        idea = _clean(rec, {"id": _new_id(), "no": max(nos, default=0) + 1, "status": "idea", "author": "me",
                            "createdAt": _now(), "deleted": False})
        idea["updatedAt"] = idea["createdAt"]
        ideas[idea["id"]] = idea
        posts._write(_path(), ideas)
    return 200, idea


def patch(idea_id, rec):
    if not IDEA_ID.match(idea_id or ""):
        return 404, {"error": "not found"}
    with _lock:
        ideas = _all()
        if idea_id not in ideas:
            return 404, {"error": "not found"}
        if "title" in rec and not str(rec.get("title") or "").strip():
            return 400, {"error": "The title can't be empty"}
        x = _clean(rec, ideas[idea_id])
        x["updatedAt"] = _now()
        ideas[idea_id] = x
        posts._write(_path(), ideas)
    return 200, x


def import_rows(rows):
    """Put ideas in once (from the old ops sheet). Rows with a `no` already here are left alone.
    No post is drafted and Claude is not called."""
    added = 0
    with _lock:
        ideas = _all()
        have = {x.get("no") for x in ideas.values()}
        for i, r in enumerate(rows):
            if r.get("no") in have:
                continue
            idea = _clean(r, {"id": _new_id(), "no": r.get("no"), "status": "idea", "author": "me",
                              "createdAt": _now() + i, "deleted": False})
            idea["updatedAt"] = idea["createdAt"]
            ideas[idea["id"]] = idea
            have.add(idea["no"])
            added += 1
        posts._write(_path(), ideas)
    return added


if __name__ == "__main__":
    import json
    import sys
    if len(sys.argv) == 3 and sys.argv[1] == "import":
        with open(sys.argv[2], encoding="utf-8") as f:
            print(json.dumps({"added": import_rows(json.load(f))}))
    else:
        print(json.dumps(view(), ensure_ascii=False, indent=1))
