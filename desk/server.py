#!/usr/bin/env python3
"""Tatsuki's Desk — Mac server.

Serves desk/index.html at http://localhost:4747 and keeps memos, due dates,
tasks (with their projects and sections) and Claude prompts in desk/data/*.json. Only the Python standard library is used.
POST /api/claude opens Terminal with a Claude Code command (Desk's ⌨️ buttons, macOS only).
/api/focus/* relays to FocusBlock (focusblock/, 127.0.0.1:47800); the password only passes through.

- Listens on 127.0.0.1 only; requests whose Host is not localhost are refused.
- index.html is read from disk on every request, so a `git pull` shows up on reload.
- Read-only data written by the hourly sync (tools, world news, mail, calendar,
  Google tasks, Claude reports) lives in desk/data/*.js and is inlined into the page.
- Nothing is ever hard-deleted: the page sends deleted:true, same as online.
"""
import glob
import hashlib
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

import bank
import accounts
import tabs  # the open tabs of Desk's tab bar (desk/tabs.py)
import study_time  # study minutes from screen time (desk/study_time.py)
import home_summary  # the numbers for Home's summary tiles (desk/home_summary.py)
import netspeed
import perf  # Settings -> Performance: the last measured run of desk/perf.py (desk-lighten)
import rakuten_room  # ROOM posts' likes and followers, read once a day (desk/rakuten_room.py)
import rakuten_aff  # Rakuten Affiliate (ROOM too) on the Money screen, read weekly by desk-rakuten-weekly (desk/rakuten_aff.py)
import poststats  # Post Stats: the numbers and new comments of the person's own posts, once a night (desk/poststats.py)
import reel_desk  # Reel Kit: tafer's Edit screen, short videos made step by step in ~/Reels (desk/reel.py)
def gallery():  # Tany Blog's photo record (desk/blog_gallery.py), loaded when first used
    import blog_gallery
    return blog_gallery


import blog_admin  # Tany Blog: posts queued on tany.im/blog/admin are published at their slot (desk/blog_admin.py)
import secretary  # AI Secretary: a phone-call screen when a task stopped moving (desk/secretary.py)
import ideaears  # Idea Ears: ideas heard while he talks -> research, spec, mock screens, Build (desk/ideaears.py)
import teamboard  # Team Board: one request, a small team of agents on a board a person can read and stop (desk/teamboard.py)
import team  # Agents: the roster of 100 roles, meeting prep, lead finder, watchman (desk/team.py)
import learnvid  # Learn videos: YouTube to learn from, summary by Gemini first (desk/learnvid.py)
import aitatsuki
import aitatsuki_persona
import aitatsuki_mind
import ainote
import aitatsuki_daily
import aitatsuki_talk
import lifebots  # Morning Log Bots: the spreadsheet's sleep, steps and meals, every round in the morning (desk/lifebots.py)
import day_recap  # Today recap: one silent notification at 20:30 with the day's done count and time worked
import daily_mail  # yesterday's record (sleep, steps, meals, money, tasks, screen, focus) -> one Japanese mail in the own inbox each morning
import music  # free songs for Study Focus: playlists and a song of the day (desk/music.py)
import nature  # real nature videos for Study Focus, fetched only when asked (desk/nature.py)
import wifi_login
import screen_nudge  # Screen Nudge: the screen turns gray on social media and video sites (desk/screen_nudge.py)
import menubar  # Menu Bar Next: today's events and tasks for the menu bar app (desk/menubar.py)
import footprint
import insights
import finder
import transcribe_desk
import voice  # Speak into a text box: the mic app records, whisper.cpp writes the text (desk/voice.py)
import reflect  # Reflections: late or missed things to reflect on, Claude's write-up, Rhizome Box (desk/reflect.py)
import voicetype_tidy  # Voice Type's Shift+F5: spoken words made readable; nothing is stored (desk/voicetype_tidy.py)
import talk  # Talk: a pasted conversation split into me / them / agreed / to think about; nothing is stored (desk/talk.py)
import meetcheck  # Should we meet?: the questions, Claude drafts and the pre-read Google Doc (desk/meetcheck.py)
import minutes_share  # Minutes → a Google Doc anyone with the link can read, and a thank-you Gmail draft (never sent)
import minutes_mail  # Minutes → one mail to the owner's own inbox, and the thank-you draft made by itself
import minutes  # 議事録: made from Transcribe recordings, linked to Calendar events (desk/minutes.py)
import minutes_insight  # Minutes: genre and client labels, the event found by itself, the month's totals, the speaking review
import notify
import bedtime  # Bedtime: a gentle word to stop for the day once the set hour has passed (desk/bedtime.py)
import once  # one-time changes to the Mac's data (desk/once.py)
import igfans  # Followers: who follows an Instagram account, who the fans are, what a lookup costs (desk/igfans.py)
import glance  # Glance: the day's focus in numbers (camera + screen sessions, all-day activity), or the older photo mode (desk/glance.py)
import checkin
import tg_notify
import study_notify
import tz_follow  # the daily Replies calendar events move to local time when the Mac changes country
import gcal_ics
import event_alarm
import pc_monitor
import startup_clean  # Startup Clean: the apps closed at the first login after the Mac starts, and reopening them
import wifi_qr  # a QR code that joins the Wi-Fi this Mac is on; the password is copied once into the login keychain
import routine_alarm
import routine_sync
import news_sync
import rhizomebox_backup
import anki
import gtts
import eo_tts
import cards
import floatcards  # Floating words: a few words to learn drift up in a corner, then fade (desk/floatcards.py)
import words
import cards_sync
import card_media  # flashcard photos from Wikimedia Commons (desk/card_media.py)
import reader
import reader_pages  # Reader "Pages": a PDF as printed, with notes written on top (app/pdfpages.swift)
import reader_drive  # Reader: books picked from Google Drive (read only, the Transcribe connection)
import reader_search  # Reader: the look-up box (typed words only, to Claude Haiku)
import reader_audio  # Reader: audio tracks from a Google Drive folder on a book (read only)
import langbook  # every word and sentence looked up -> one private Rhizome Box page per language pair, nightly
import reader_notes  # Reader: the Rhizome Box page beside a book (its own key; the page never sees it)
import reader_parallel  # Reader side by side: a chapter and its translation (sent to Claude only when asked)
import langmap  # Language Map: countries, languages, regions and peoples from public data (desk/langmap.py, langmap_build.py)
import translate  # Translate: lookups, concepts across languages, card candidates (desk/translate.py)
import chrome_web_sync
import gmail_clean
import unimail  # the university Gmail in Replies (desk/unimail.py)
import mail_replied  # Replies: mail you answered in Gmail closes by itself (desk/mail_replied.py)
import people  # People: business cards, Facebook, Instagram and friends in one list, the "People DB" sheet (desk/people.py)
import deadlines  # deadlines found in mail -> the "Deadlines" Google calendar, one mail to his own inbox (desk/deadlines.py)
import lifelog
import room_data  # 🏠 Room: money and spending for the 3D room (desk/room_data.py, read only)
import utilities
import posts
import post_ideas  # Tafer ideas: the list of post ideas in Post Studio (desk/post_ideas.py)
import golinks
import youtube
import instagram_dm  # Instagram DMs in Replies (read and sent through go.tany.im)
import showcase
import campus  # the newsletter 三橋龍起のSNSでは言えないこと: issues on this Mac, readers only in the tany.im Worker
import book  # Bookings: the rules behind tany.im/book; the page itself runs in the Worker (desk/data/tany/site/book.js)
import forms  # Forms on tany.im: made here, answered on tany.im, answers pulled back every 5 minutes (desk/forms.py)
import screentime_sync
import usage
import claude_usage
import site_sync
import wise_analysis
import wise_goals
import wise_sort
import wise_report
import wise_sync

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("DESK_DATA_DIR") or os.path.join(ROOT, "data")  # DESK_DATA_DIR: a throwaway data folder for tests
PORT = int(os.environ.get("DESK_PORT", "4747"))
COLLECTIONS = ("memos", "dues", "tasks", "prompts", "notes", "habits", "lifemap", "wins", "worldlog", "presents", "heritagelog", "routines", "routinelog", "rewards", "ideaslog", "gear", "projects", "sections", "jobapps", "replywin", "genres", "tasktypes", "mergeprops", "timelog", "genrelog", "typeprops", "wboards", "wcards", "okrs", "readmarks", "lookups", "concepts", "cards", "cardlog", "studylog", "wallet", "meetchecks", "reflections", "evmoves", "calls")
# file in data/, global the page reads, value when the file is missing
DATA_JS = [
    ("tools.js", "TOOLS", "[]"),
    ("world.js", "WORLD", "[]"),
    ("mail.js", "MAIL", "[]"),
    ("calendar.js", "CAL", "null"),
    ("gtasks.js", "GTASKS", "null"),
    ("reports.js", "REPORTS", "[]"),
    ("watch.js", "WATCH", "[]"),
    ("heritage.js", "HERITAGE", "[]"),
    ("ideas.js", "IDEAS", "[]"),
    ("autos.js", "AUTOS", "[]"),
]
# what the scheduled tasks and the tools view write: one file per doc in data/docs/<collection>/, joined into the page's
# data/*.js. collection -> (file, global, newest docs kept in the page; the docs stay on disk)
FEEDS = {
    "tools": ("tools.js", "TOOLS", None),
    "editions": ("world.js", "WORLD", 60),
    "days": ("mail.js", "MAIL", 30),
    "reports": ("reports.js", "REPORTS", 30),
    "watch": ("watch.js", "WATCH", 30),
    "heritage": ("heritage.js", "HERITAGE", None),
    "ideas": ("ideas.js", "IDEAS", 52),
    "autos": ("autos.js", "AUTOS", 52),  # automation ideas (desk/automation.py), weekly
    "calendar": ("calendar.js", "CAL", "upcoming"),
    "gtasks": ("gtasks.js", "GTASKS", "current"),
}
LOCK = threading.Lock()
# Task Desk Chrome extension (Applications/programming/Tatsuki Desk/task-desk-extension). Its id is fixed by the "key" in its manifest.
TASKDESK_ORIGIN = "chrome-extension://nofajepofefkhjckmgciabfjbeeenhlm"
MEMOLINK_LOCK = threading.Lock()
# Site Timer Chrome extension (Applications/programming/Tatsuki Desk/site-timer-extension): its idea box adds tasks
SITETIMER_ORIGIN = "chrome-extension://kjnkbnpoamaginmplgoeigbgeggdfmjb"
# Task Desk Chrome extension (Applications/programming/Tatsuki Desk/task-desk-extension). Its id is fixed by the "key" in its manifest.
TASKDESK_ORIGIN = "chrome-extension://nofajepofefkhjckmgciabfjbeeenhlm"
REPO = os.path.dirname(ROOT)
# commands that work in the person's Chrome (Claude in Chrome), started with --chrome
CLAUDE_CHROME = ("/joins-apply",)
# Desk's ⌨️ buttons may start only these Claude Code commands (POST /api/claude)
CLAUDE_CMDS = ("/morning-kickoff", "/begin", "/recap", "/rsd", "/learn", "/sync", "/knowledge", "/desk-feature", "/followup", "/newtool", "/kickoff", "/clarify", "/split", "/where", "/lowenergy", "/mail-send", "/money-review", "/joins-apply", "/learn-video", "/reel", "/champon", "/team")
CLAUDE_ARG_MAX = 6000
FOCUS_URL = "http://127.0.0.1:47800"
# no proxy: while websites are blocked the system proxy points at FocusBlock itself
FOCUS_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def path_of(col):
    return os.path.join(DATA, col + ".json")


def load(col):
    try:
        with open(path_of(col), encoding="utf-8") as f:
            v = json.load(f)
    except FileNotFoundError:
        return []
    return [x for x in v if isinstance(x, dict) and x.get("id")] if isinstance(v, list) else []


def save(col, items):
    os.makedirs(DATA, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=DATA, prefix="." + col, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path_of(col))


def safe_doc_id(doc_id):
    return bool(doc_id) and doc_id[0] != "." and "/" not in doc_id and "\\" not in doc_id


def doc_path(col, doc_id):
    return os.path.join(DATA, "docs", col, doc_id + ".json")


def write_atomic(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".doc", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def write_bytes_atomic(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".doc", suffix=".tmp")
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def put_doc(col, doc_id, rec):
    if col not in FEEDS or not safe_doc_id(doc_id):
        raise ValueError("bad doc")
    rec = {k: v for k, v in rec.items() if k != "id"}
    write_atomic(doc_path(col, doc_id), json.dumps(rec, ensure_ascii=False, indent=1))


def calendar_from_ical(doc):
    """gcal_ics.py: the Calendar view's doc, written like write_feed.py calendar."""
    put_doc("calendar", "upcoming", doc)
    rebuild_feed("calendar")


def calendar_range_from_ical(doc):
    """gcal_ics.py: a month back and a year ahead, for the Secretary's week, month and list views (secretary.cal_range)."""
    path = os.path.join(DATA, "calendar-range.json")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False)
    os.replace(tmp, path)


def feed_docs(col):
    d = os.path.join(DATA, "docs", col)
    out = []
    for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if not name.endswith(".json") or name.startswith("."):
            continue
        try:
            with open(os.path.join(d, name), encoding="utf-8") as f:
                out.append({"id": name[:-5], **json.load(f)})
        except (OSError, ValueError):
            continue  # one broken doc must not hide the rest
    return out


def by_date_desc(docs, key="date"):
    return sorted(docs, key=lambda d: str(d.get(key) or d.get("id") or ""), reverse=True)


def rebuild_feed(col):
    """Rewrites the page's data/*.js from the docs on disk."""
    name, var, keep = FEEDS[col]
    docs = feed_docs(col)
    strip = lambda d: {k: v for k, v in d.items() if k != "id"}
    if col == "tools":
        value = [d for d in docs if not d.get("deleted")]
    elif isinstance(keep, str):
        value = next((strip(d) for d in docs if d["id"] == keep), None)
    elif col in ("editions", "days"):
        value = [{"id": d["id"], "data": strip(d)} for d in by_date_desc(docs)[:keep]]
    elif col == "watch":
        value = [d for d in by_date_desc(docs)[:keep] if not d.get("deleted")]
    else:
        value = by_date_desc(docs)[:keep]
    text = json.dumps(value, ensure_ascii=False).replace("</", "<\\/")
    write_atomic(os.path.join(DATA, name), f"window.{var}={text};\n")


def set_tool_url(tool_id, url):
    """PUT /api/tools/<id>: only a tool marked urlEditable, and only its url."""
    if not safe_doc_id(tool_id) or not isinstance(url, str) or not url.startswith("https://"):
        return None
    with LOCK:
        try:
            with open(doc_path("tools", tool_id), encoding="utf-8") as f:
                rec = json.load(f)
        except (OSError, ValueError):
            return None
        if not rec.get("urlEditable"):
            return None
        rec.update(url=url, updatedAt=int(time.time() * 1000))
        put_doc("tools", tool_id, rec)
        rebuild_feed("tools")
    return {"id": tool_id, **rec}


def whatsapp_view():
    """Drafts and messages of the open WhatsApp tasks (desk/whatsapp_sync.py writes them; the page only reads)."""
    try:
        with open(os.path.join(DATA, "whatsapp", "items.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def line_view():
    """Drafts of the open LINE tasks and how the last check went (desk/line_sync.py writes them; the page only reads)."""
    out = {}
    for key, name in (("items", "items.json"), ("status", "status.json")):
        try:
            with open(os.path.join(DATA, "line", name), encoding="utf-8") as f:
                out[key] = json.load(f)
        except (OSError, ValueError):
            out[key] = {}
    return out


def keep_clear(old, new):
    """A page opened before the night's run saves the whole task: it must not erase what the run wrote."""
    cur = old.get("clear")
    if cur and (not new.get("clear") or (new["clear"].get("at") or 0) < (cur.get("at") or 0)):
        new["clear"] = cur


def keep_labels(old, new):
    """Same for what the nightly desk-task-skip writes: "If I don't do it" (skip) and the type and genre (cat, genre)."""
    cur = old.get("skip")
    if cur and (not new.get("skip") or (new["skip"].get("at") or 0) < (cur.get("at") or 0)):
        new["skip"] = cur
    if (old.get("tagAt") or 0) > (new.get("tagAt") or 0):
        for k in ("cat", "genre", "tagBy", "tagAt"):
            if k in old:
                new[k] = old[k]


def keep_kr(col, old, new):
    """Project OKRs: a page opened before a key-result link was made must not erase it (krAt / okrAt say which is newer)."""
    if col in ("tasks", "sections") and (old.get("krAt") or 0) > (new.get("krAt") or 0):
        for k in ("krId", "krAt", "bet"):
            if k in old:
                new[k] = old[k]
    if col == "projects" and (old.get("okrAt") or 0) > (new.get("okrAt") or 0):
        for k in ("okr", "okrAt"):
            if k in old:
                new[k] = old[k]


def keep_anki(col, old, new):
    """Flashcards: a page holding an older copy of a card must not erase what the Anki sender wrote (anki.at says which is newer)."""
    if col == "cards" and old.get("anki") and ((new.get("anki") or {}).get("at") or 0) < (old["anki"].get("at") or 0):
        new["anki"] = old["anki"]
    if col == "cards" and old.get("image") and ((new.get("image") or {}).get("at") or 0) < (old["image"].get("at") or 0):
        new["image"] = old["image"]  # the same for the photo card_media.py found


def keep_slot(old, new):
    """Day screen: a page holding an older copy of a task must not erase or bring back its timeline slot (slotAt says which is newer)."""
    if (old.get("slotAt") or 0) > (new.get("slotAt") or 0):
        for k in ("slot", "slotAt"):
            if k in old:
                new[k] = old[k]
            else:
                new.pop(k, None)


def note_due_move(old, new):
    """Reflections: a due date pushed later is remembered on the task (dueMoves), whoever saves it. Kept against older pages."""
    moves = list(old.get("dueMoves") or [])
    if len(new.get("dueMoves") or []) > len(moves):
        moves = list(new["dueMoves"])
    a, b = old.get("due"), new.get("due")
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and b - a >= 12 * 3600000 and old.get("status") in ("notyet", "doing", None):
        moves.append({"from": a, "to": b, "at": int(time.time() * 1000)})
    if moves:
        new["dueMoves"] = moves[-30:]


def upsert(col, doc_id, rec, merge):
    with LOCK:
        items = load(col)
        for i, x in enumerate(items):
            if x["id"] == doc_id:
                items[i] = {**x, **rec, "id": doc_id} if merge else {**rec, "id": doc_id}
                if col == "tasks":
                    keep_clear(x, items[i])
                    keep_labels(x, items[i])
                    note_due_move(x, items[i])
                    keep_slot(x, items[i])
                keep_kr(col, x, items[i])
                keep_anki(col, x, items[i])
                break
        else:
            if merge:
                return None
            items.append({**rec, "id": doc_id})
        save(col, items)
        return next(x for x in items if x["id"] == doc_id)


def room_complete(task_id):
    """🏠 Room: marks one task done and writes its "done" win (the same record the Tasks screen writes).
    Only the status, updatedAt and the win change. A task already done is left as it is."""
    task = next((x for x in load("tasks") if x.get("id") == task_id), None)
    if not task or task.get("deleted"):
        return 404, {"error": "no such task"}
    if task.get("status") == "done":
        return 200, task
    now = int(time.time() * 1000)
    done = upsert("tasks", task_id, {"status": "done", "updatedAt": now}, merge=True)
    win_id = "task-" + task_id
    if not any(w.get("id") == win_id for w in load("wins")):
        hcmc_day = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 7 * 3600))  # the date in Ho Chi Minh City
        upsert("wins", win_id, {
            "kind": "task", "title": str(task.get("title") or "Task"), "sub": "", "date": hcmc_day,
            "at": now, "ref": task_id, "createdAt": now, "updatedAt": now, "deleted": False,
        }, merge=False)
    return 200, done


def book_relang(book_id, lang):
    """A book's language was changed: its cards and its marks move with it. A card already in Anki goes to the new
    language's deck on the next round (anki.deck_for reads the card's language). Returns how many cards moved."""
    if not lang:
        return 0
    n = 0
    with LOCK:
        for col, mine in (("cards", lambda x: (x.get("book") or {}).get("id") == book_id),
                          ("readmarks", lambda x: x.get("bookId") == book_id)):
            items, changed = load(col), False
            for x in items:
                if mine(x) and not x.get("deleted") and x.get("lang") != lang:
                    x["lang"], x["updatedAt"], changed = lang, int(time.time() * 1000), True
                    n += col == "cards"
            if changed:
                save(col, items)
    return n


def load_locked(col):
    with LOCK:
        return load(col)


def lifeos_tools():
    """Life OS: lifeos/*/tool.json, read fresh every time. A broken file shows up as a problem in the
    list instead of taking the page down."""
    out = []
    for path in sorted(glob.glob(os.path.join(REPO, "lifeos", "[0-9][0-9]-*", "tool.json"))):
        slug = os.path.basename(os.path.dirname(path))
        try:
            with open(path, encoding="utf-8") as f:
                rec = json.load(f)
            if not isinstance(rec, dict):
                raise ValueError("object expected")
        except (OSError, ValueError):
            rec = {"no": slug[:2], "name": slug, "status": "blocked", "oneline": "Cannot read tool.json",
                   "blockers": [{"what": "tool.json", "why": "The file is malformed.", "needs": "Fix it in that tool's own work"}]}
        out.append({**rec, "id": slug})
    return out


def lifemap_ticks():
    """Life OS 14: the daily question. This server always runs, so no other scheduled job is needed.
    A failure here never touches the Desk: the next round simply tries again."""
    sys.path.insert(0, REPO)
    while True:
        try:
            from lifeos.lib.tools import load_tool
            core = load_tool("14-lifemap", "core")
            core.tick()
            wait = core.TICK_MINUTES * 60
        except Exception:
            wait = 900
        time.sleep(wait)


def followup_core():
    """Life OS 02's rules, or None in a checkout without lifeos/."""
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    try:
        from lifeos.lib.tools import load_tool
        return load_tool("02-followup", "core")
    except (ImportError, OSError):
        return None


def followup_answer(no, rec):
    """POST /api/followups/<no>/answer. Never sends mail: 送る only adds a Desk task."""
    core = followup_core()
    choice = rec.get("choice")
    if core is None or choice not in core.CHOICES or not no.isdigit():
        return 400, {"error": "bad answer"}
    return 200, {"message": core.answer(int(no), choice), "view": core.desk_view()}


def subs_core():
    """Life OS 18, or None in a checkout without lifeos/."""
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    try:
        from lifeos.lib.tools import load_tool
        return load_tool("18-subs", "core")
    except (ImportError, OSError):
        return None


def wise_query(path):
    """The period a request asks for, as wise_report.view() takes it."""
    q = parse_qs(urlsplit(path).query)
    one = lambda k: (q.get(k) or [None])[0]
    return {"period": one("period") or "month", "month": one("month"), "start": one("from"), "end": one("to")}


def wise_view(period=None):
    """GET /api/wise: one period of Wise activity, read from disk. Opening the page never calls Wise."""
    try:
        view = wise_report.view(**(period or {}))
    except ValueError:
        return 400, {"error": "bad period"}
    core = subs_core()
    known = {core.slug(core.view(v).get("name") or "") for v in core.load().values()} if core else set()
    for r in view["recurring"]:
        r["inSubs"] = bool(core) and core.slug(r["title"]) in known
    return 200, view


def wise_to_subs(rec):
    """POST /api/wise/subs: puts a monthly-charge candidate on Life OS 18's list. The amount comes from the
    statements, not the page. Nothing is cancelled: that stays with the person."""
    core = subs_core()
    hit = next((r for r in wise_sync.summary()["recurring"] if r["key"] == rec.get("key")), None)
    if core is None or hit is None:
        return 404, {"error": "no such candidate"}
    try:
        core.add_manual(hit["title"], hit["amount"], hit["currency"], "monthly")
    except ValueError:
        return 400, {"error": "cannot add"}
    return 200, {"ok": True}


def wise_number(v):
    """A non-negative number, or None for an empty field. ValueError for anything else."""
    if v is None or v == "":
        return None
    n = float(v)
    if not 0 <= n < 1e13:
        raise ValueError("bad number")
    return n


def wise_settings(parts, rec):
    """PUT /api/wise/category, /kind, /recurring, /seen, /close/<month>, /limits, /recon/<month>, /purpose and /plan: the person's own settings, kept with the statements."""
    try:
        if parts == ["category"]:
            # {title, category} for every payment with that name, or {id, category} for one payment only (2026-11-29)
            title = ("id:" + str(rec.get("id")).strip()) if rec.get("id") else str(rec.get("title") or "").strip().lower()
            name = rec.get("category")
            if not title or title == "id:" or len(title) > 300 or name not in wise_report.CATEGORIES:
                return 400, {"error": "bad category"}
            chosen = wise_sync.read_json("categories.json", {})
            chosen[title] = name
            wise_sync.write_json("categories.json", chosen)
            return 200, {"ok": True}
        if parts == ["kind"]:
            title, direction, kind = str(rec.get("title") or "").strip().lower(), rec.get("flow"), rec.get("kind")
            if not title or len(title) > 300 or direction not in ("in", "out") or kind not in wise_analysis.KINDS:
                return 400, {"error": "bad kind"}
            chosen = wise_sync.read_json("flows.json", {})
            chosen[direction + ":" + title] = kind
            wise_sync.write_json("flows.json", chosen)
            return 200, {"ok": True}
        if parts == ["recurring"]:
            key = str(rec.get("key") or "").strip()
            if not key or len(key) > 340 or rec.get("choice") not in ("keep", "later", "review", None) or not isinstance(rec.get("mark", True), bool):
                return 400, {"error": "bad recurring"}
            saved = wise_sync.read_json("recurring.json", {})
            entry = saved.setdefault(key, {})
            if "mark" in rec:
                entry["mark"] = rec["mark"]
            if rec.get("choice"):
                entry.update(choice=rec["choice"], reviewed=wise_report.today_hcmc().isoformat() if rec["choice"] == "keep" else entry.get("reviewed"))
            wise_sync.write_json("recurring.json", saved)
            return 200, {"ok": True}
        if parts == ["budget"]:
            wise_goals.put_budget(rec, wise_report.CATEGORIES)
            return 200, {"ok": True}
        if parts == ["purpose"]:  # a cafe: just food, a work space or a meeting (wise_sort)
            wise_sort.put_purpose(rec.get("id"), rec.get("purpose"))
            return 200, {"ok": True}
        if parts == ["plan"]:  # the monthly amount set aside to invest, the owner's own number
            wise_sort.put_plan(rec)
            return 200, {"ok": True}
        if len(parts) == 2 and parts[0] == "trips" and re.fullmatch(r"[\w-]{1,60}", parts[1]):
            wise_goals.put_trip(parts[1], rec)
            return 200, {"ok": True}
        if parts == ["goals"]:
            wise_goals.put_goals(rec)
            return 200, {"ok": True}
        if parts == ["sims"]:
            wise_goals.put_sims(rec)
            return 200, {"ok": True}
        if len(parts) == 2 and parts[0] == "learn":
            wise_goals.answer_lesson(parts[1], rec.get("choice"))
            return 200, {"ok": True}
        if parts == ["direct"]:
            title = str(rec.get("title") or "").strip().lower()
            if not title or len(title) > 300 or not isinstance(rec.get("on"), bool):
                return 400, {"error": "bad direct"}
            chosen = set(wise_sync.read_json("direct.json", []))
            (chosen.add if rec["on"] else chosen.discard)("out:" + title)
            wise_sync.write_json("direct.json", sorted(chosen))
            return 200, {"ok": True}
        if parts == ["upcoming-hide"]:
            item = str(rec.get("id") or "").strip()
            if not item or len(item) > 80:
                return 400, {"error": "bad id"}
            hidden = wise_sync.read_json("upcoming-hidden.json", [])
            wise_sync.write_json("upcoming-hidden.json", sorted(set(hidden) | {item}))
            return 200, {"ok": True}
        if parts == ["seen"]:
            today, seen = wise_report.today_hcmc().isoformat(), wise_sync.read_json("seen.json", {})
            if seen.get("last") != today:
                wise_sync.write_json("seen.json", {"previous": seen.get("last"), "last": today})
            return 200, {"ok": True}
        if len(parts) == 2 and parts[0] == "close" and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", parts[1]):
            saved = wise_sync.read_json("close.json", {})
            saved[parts[1]] = {k: bool(rec.get(k)) for k in ("recon", "review", "next")}
            wise_sync.write_json("close.json", saved)
            return 200, {"ok": True}
        if parts == ["limits"]:
            wise_sync.write_json("limits.json", {"week": wise_number(rec.get("week")), "month": wise_number(rec.get("month"))})
        elif len(parts) == 2 and parts[0] == "recon" and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", parts[1]):
            currency = str(rec.get("currency") or "USD").upper()
            if not re.fullmatch(r"[A-Z]{3}", currency):
                return 400, {"error": "bad currency"}
            saved = wise_sync.read_json("recon.json", {})
            saved[parts[1]] = {"in": wise_number(rec.get("in")), "out": wise_number(rec.get("out")), "currency": currency}
            wise_sync.write_json("recon.json", saved)
        else:
            return 404, {"error": "not found"}
    except (TypeError, ValueError):
        return 400, {"error": "bad number"}
    return 200, {"ok": True}


def memolink_core():
    """Life OS 11, or None in a checkout without lifeos/."""
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    try:
        from lifeos.lib.tools import load_tool
        return load_tool("11-notes", "core")
    except (ImportError, OSError):
        return None


def memolink_run():
    """POST /api/memolink/run: one pass, never two at once. The answer holds counts only, never a memo's words."""
    core = memolink_core()
    if core is None:
        return 404, {"error": "Memo link is not installed in this Desk"}
    if not MEMOLINK_LOCK.acquire(blocking=False):
        return 409, {"error": "Linking is in progress. Please wait for it to finish"}
    try:
        core.run()
        return 200, core.desk_view()
    except core.desk_notes.NoteStoreError as e:
        return 500, {"error": str(e)}
    except Exception:
        return 500, {"error": "Linking did not complete. The original memos are unchanged"}
    finally:
        MEMOLINK_LOCK.release()


def page():
    with open(os.path.join(ROOT, "index.html"), encoding="utf-8") as f:
        html = f.read()
    parts = []
    for name, var, default in DATA_JS:
        try:
            with open(os.path.join(DATA, name), encoding="utf-8") as f:
                parts.append(f.read().replace("</script", "<\\/script"))
        except FileNotFoundError:
            parts.append(f"window.{var}={default};")
    try:  # what I was doing: read memory/ fresh on every page load (Desk's 🧭 button)
        import kickoff
        mem = json.dumps(kickoff.memory_doc(), ensure_ascii=False).replace("</", "<\\/")
    except Exception:
        mem = "null"
    parts.append(f"window.MEMORY={mem};")
    los = json.dumps(lifeos_tools(), ensure_ascii=False).replace("</", "<\\/")
    parts.append(f"window.LIFEOS={los};")
    try:
        with open(os.path.join(ROOT, "heritage_countries.json"), encoding="utf-8") as f:
            parts.append("window.HERITAGE_COUNTRIES=" + json.dumps(json.load(f), ensure_ascii=False).replace("</", "<\\/") + ";")
    except (OSError, ValueError):
        parts.append("window.HERITAGE_COUNTRIES=[];")
    try:  # how the menu and the Home cards are arranged this week (desk/usage.py); the page shows the first arrangement without it
        lay = json.dumps(usage.public(usage.read_layout(), usage.enabled(PORT)), ensure_ascii=False).replace("</", "<\\/")
    except Exception:
        lay = "null"
    parts.append(f"window.LAYOUT={lay};")
    inject = "<script>\n" + "\n".join(parts) + "\n</script>\n"
    i = html.find("<script>")
    return html[:i] + inject + html[i:] if i >= 0 else html + inject


def open_claude(cmd, arg):
    """Open Terminal and start `claude "<cmd> <arg>"` in the repo (macOS only).

    The text never goes into a shell line: it is written to a private temp file that the
    .command script reads and deletes before starting claude, so quotes or `$` in a pasted
    message cannot run anything.
    """
    text = cmd + ("" if not arg else ("" if arg.startswith("\n") else " ") + arg)
    d = tempfile.mkdtemp(prefix="desk-claude-")  # 0700
    msg = os.path.join(d, "prompt.txt")
    script = os.path.join(d, "start.command")
    with open(msg, "w", encoding="utf-8") as f:
        f.write(text)
    with open(script, "w", encoding="utf-8") as f:
        f.write(
            "#!/bin/bash\n"
            'export PATH="$HOME/.local/bin:$HOME/.claude/local:/opt/homebrew/bin:/usr/local/bin:$PATH"\n'
            f"cd {shlex.quote(REPO)} || exit 1\n"
            f'P="$(cat {shlex.quote(msg)})"\n'
            f"rm -rf {shlex.quote(d)}\n"
            'if ! command -v claude >/dev/null; then echo "claude was not found (install Claude Code)"; read -r; exit 1; fi\n'
            + ('exec claude --chrome "$P"\n' if cmd in CLAUDE_CHROME else 'exec claude "$P"\n')
        )
    os.chmod(script, 0o700)
    subprocess.run(["open", "-a", "Terminal", script], check=True, timeout=10)


def focus_call(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(FOCUS_URL + path, data=data, headers={"Content-Type": "application/json"})
    try:
        try:
            with FOCUS_OPENER.open(req, timeout=10) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)
    except (OSError, ValueError):
        return 502, {"error": "Cannot reach FocusBlock"}


def focus_state():
    code, st = focus_call("/api/state")
    if code != 200:
        return code, st
    own = [{"name": x.get("name") or "Schedule", "start": x.get("start"), "end": x.get("end"),
            "days": x.get("days", []), "enabled": x.get("enabled", True),
            "appList": x.get("appList") or [], "siteList": x.get("siteList") or []}
           for x in st.get("schedules", []) if x.get("appList") or x.get("siteList")]
    sites = sorted({d for x in own for d in x["siteList"]})
    return 200, {"hasPassword": st["hasPassword"], "active": st["active"],
                 "apps": {"mode": st["apps"]["mode"], "count": len(st["apps"]["list"])},
                 "web": {"mode": st["web"]["mode"], "count": len(st["web"]["list"])},
                 "own": own, "attempts": st.get("attempts"), "opens": focus_opens(sites)}


def focus_opens(sites):
    """Times each watched site was opened in Chrome today (Web history). A visit after
    10 minutes away counts as a new open. Only site names and counts leave this function."""
    path = os.path.join(DATA, "webhistory", "history.db")
    if not sites or not os.path.exists(path):
        return {}
    import sqlite3
    t = time.localtime()
    start = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))
    try:
        con = sqlite3.connect("file:%s?mode=ro" % path, uri=True, timeout=2)
        rows = con.execute("select at, site from visits where deleted=0 and at>=? order by at", (start,)).fetchall()
        con.close()
    except sqlite3.Error:
        return {}
    out, last = {}, {}
    for at, site in rows:
        hit = next((d for d in sites if site == d or site.endswith("." + d)), None)
        if not hit:
            continue
        if at - last.get(hit, 0) > 600:
            out[hit] = out.get(hit, 0) + 1
        last[hit] = at
    return out


UPLOADS = os.path.join(DATA, "uploads")
HERITAGE_PHOTO = re.compile(r"^[0-9a-f]{16}\.(jpg|png)$")
UPLOAD_MAX = 20 * 1024 * 1024
UPLOAD_NAME = re.compile(r"^[0-9a-f]{32}\.(png|jpg|gif|webp|heic|pdf)$")
UPLOAD_TYPES = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "webp": "image/webp",
                "heic": "image/heic", "pdf": "application/pdf"}
# Videos for the Workout Board: kept in data/videos/ (out of the private backup, they are large), streamed with byte ranges.
VIDEOS = os.path.join(DATA, "videos")
VIDEO_MAX = 2 * 1024 ** 3
VIDEO_NAME = re.compile(r"^[0-9a-f]{32}\.(mp4|mov|webm|mp3)$")  # mp3: Study Focus songs (desk/music.py)
VIDEO_TYPES = {"mp4": "video/mp4", "mov": "video/quicktime", "webm": "video/webm", "mp3": "audio/mpeg"}


def video_kind(head):
    """mp4 / mov / webm from the first bytes, or None. HEIC also uses the ftyp box, so its brands are left to upload_kind."""
    if head[4:8] == b"ftyp" and head[8:12] not in (b"heic", b"heix", b"hevc", b"mif1", b"msf1"):
        return "mov" if head[8:12] == b"qt  " else "mp4"
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "webm"
    return None


def upload_kind(data):
    """What a file really is, from its first bytes. The name and declared type are not trusted, and SVG (which can hold scripts) is not accepted."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[4:8] == b"ftyp" and data[8:12] in (b"heic", b"heix", b"hevc", b"mif1", b"msf1"):
        return "heic"
    if data.startswith(b"%PDF-"):
        return "pdf"
    return None


def save_upload(data):
    """Stores a file under a name made from its content, so the same file is kept once. Returns its URL."""
    kind = upload_kind(data)
    if not kind:
        raise ValueError("Only images and PDFs can be uploaded")
    name = hashlib.sha256(data).hexdigest()[:32] + "." + kind
    os.makedirs(UPLOADS, exist_ok=True)
    path = os.path.join(UPLOADS, name)
    if not os.path.exists(path):
        tmp = path + "." + secrets.token_hex(4) + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    return "/uploads/" + name


def lifelog_put(parts, rec):
    """parts after /api/: body records <id> | body targets <key> | body settings | receipts <id>"""
    parts = [unquote(x) for x in parts]
    if parts[:2] == ["body", "records"] and len(parts) == 3:
        out = lifelog.update_record(parts[2], rec.get("action"), rec)
    elif parts[:2] == ["body", "targets"] and len(parts) == 3:
        out = lifelog.set_target(parts[2], rec.get("target"), rec.get("dir"))
    elif parts[:2] == ["body", "repeat"] and len(parts) == 3:
        out = lifelog.repeat_meal(parts[2])
    elif parts[:2] == ["body", "exercises"] and len(parts) == 3:
        out = lifelog.set_muscle(parts[2], rec.get("muscle"))
    elif parts == ["body", "settings"]:
        try:
            out = lifelog.set_settings(rec)
        except (TypeError, ValueError):
            return 400, {"error": "The value has the wrong shape"}
    elif parts[0] == "receipts" and len(parts) == 2:
        out = lifelog.settle_receipt(parts[1], rec.get("state"), rec.get("wiseId"))
    else:
        return 404, {"error": "not found"}
    if out is None:
        return 404, {"error": "not found"}
    if isinstance(out, dict) and out.get("error"):
        return 400, out
    return 200, out


class Handler(BaseHTTPRequestHandler):
    server_version = "TatsukiDesk/2"

    def log_message(self, fmt, *args):
        if os.environ.get("DESK_LOG"):
            super().log_message(fmt, *args)

    def send(self, code, body, ctype="application/json; charset=utf-8"):
        if not isinstance(body, (bytes, str)):
            body = json.dumps(body, ensure_ascii=False)
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        if host not in ("localhost", "127.0.0.1"):
            return False
        origin = self.headers.get("Origin")
        if self.command != "GET" and origin:
            if origin == TASKDESK_ORIGIN:
                # the Task Desk Chrome extension may only save tasks, add memos and log the time it measured
                p = urlsplit(self.path).path
                return (self.command == "PUT" and p.startswith(("/api/tasks/", "/api/timelog/"))) or (self.command == "POST" and p == "/api/memos")
            if origin == SITETIMER_ORIGIN:
                # the Site Timer Chrome extension may only add new tasks from its idea box (ids it makes, "idea-…")
                p = urlsplit(self.path).path
                # and press OK / Got it on a floating word (desk/floatcards.py)
                return (self.command == "PUT" and re.fullmatch(r"/api/tasks/idea-[a-z0-9]{6,24}", p) is not None) or \
                    (self.command == "POST" and re.fullmatch(r"/api/floatcards/[A-Za-z0-9_-]{1,80}/(ok|known|skip|new|seen|mostly|know)", p) is not None)
            if origin == igfans.EXTENSION_ORIGIN:
                # the Followers side panel may only save the owner's decisions about who to keep
                return self.command == "POST" and urlsplit(self.path).path == "/api/igfans/cleanup"
            return urlsplit(origin).hostname in ("localhost", "127.0.0.1")
        return True

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        v = json.loads(self.rfile.read(n) or b"{}") if n else {}
        if not isinstance(v, dict):
            raise ValueError("object expected")
        return v

    def utility_file(self, token):
        entry = utilities.get_file(token)
        if not entry:
            return self.send(404, {"error": "not found"})
        try:
            size = len(entry["data"]) if "data" in entry else os.path.getsize(entry["path"])
            self.send_response(200)
            self.send_header("Content-Type", entry["ctype"])
            self.send_header("Content-Length", str(size))
            self.send_header("Content-Disposition", utilities.disposition(entry["name"]))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if "data" in entry:
                self.wfile.write(entry["data"])
            else:
                with open(entry["path"], "rb") as f:
                    shutil.copyfileobj(f, self.wfile)
        except OSError:
            self.close_connection = True

    def utilities_post(self, path):
        """小さな道具: QR, is.gd and the PDF. Same protection as uploads and the other JSON posts: another site cannot send these."""
        step = path.split("/")[3:]
        if step == ["pdf"]:
            if self.headers.get("X-Desk-Upload") != "1":
                return self.send(415, {"error": "upload header required"})
            n = int(self.headers.get("Content-Length") or 0)
            if n > utilities.PDF_MAX:
                self.close_connection = True
                return self.send(413, {"error": "The limit is 500MB"})
            q = parse_qs(urlsplit(self.path).query)
            return self.send(*utilities.start_pdf(self.rfile, n, q.get("name", [""])[0], q.get("level", [""])[0]))
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self.send(415, {"error": "json only"})
        try:
            rec = self.body()
        except (ValueError, json.JSONDecodeError):
            return self.send(400, {"error": "bad json"})
        if step == ["qr"]:
            return self.send(*utilities.qr(rec.get("text")))
        if step == ["file"]:
            return self.send(*utilities.text_file(rec.get("name"), rec.get("text"), rec.get("kind")))
        if step == ["shorten"]:
            return self.send(*utilities.shorten(rec.get("url")))
        if len(step) == 3 and step[0] == "pdf" and step[2] == "run":
            return self.send(*utilities.run_pdf(step[1], rec.get("level")))
        if len(step) == 3 and step[0] == "pdf" and step[2] == "clear":
            return self.send(*utilities.clear_pdf(step[1]))
        return self.send(404, {"error": "not found"})

    def posts_get(self, step):
        """Post Studio: the list, one post, its pictures. Photos are served only by their own hashed names."""
        if not step:
            return self.send(200, posts.view())
        if step == ["links"]:  # go.tany.im counts, read from the Worker
            try:
                days = int(parse_qs(urlsplit(self.path).query).get("days", ["30"])[0])
                return self.send(200, golinks.stats(days))
            except (RuntimeError, ValueError) as e:
                return self.send(502, {"error": str(e)})
        if step == ["schedule"]:  # the Buffer-like list of queued posts and empty routine times
            try:
                days = int(parse_qs(urlsplit(self.path).query).get("days", ["7"])[0] or 7)
                return self.send(200, posts.schedule(days))
            except (RuntimeError, ValueError) as e:
                return self.send(502, {"error": str(e)})
        if len(step) == 2 and step[0] == "photo":
            p = posts.photo_path(step[1].removesuffix(".jpg"), "api") or posts.photo_path(step[1].removesuffix(".jpg"))
            return self.image_file(p)
        post = posts.get(unquote(step[0]))
        if not post:
            return self.send(404, {"error": "not found"})
        if len(step) == 1:
            return self.send(200, posts.public(posts.sync(post["id"]) or post))  # brings back what go.tany.im sent
        if len(step) == 3 and step[1] == "vimg":
            return self.image_file(posts.video_frame(post["id"], step[2].removesuffix(".jpg")))
        if step[1:] == ["news.html"]:  # the company-site article as it will look
            src = posts.news_preview(post["id"])
            if not src:
                return self.send(404, {"error": "not found"})
            data = src.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return
        if len(step) == 3 and step[1] == "src" and step[2].removesuffix(".jpg").isdigit():  # the whole photo, for the crop box
            return self.image_file(posts.source(post["id"], int(step[2].removesuffix(".jpg"))))
        if len(step) == 4 and step[1] == "img" and step[3].removesuffix(".jpg").isdigit():
            return self.image_file(posts.image(post["id"], step[2], int(step[3].removesuffix(".jpg"))))
        return self.send(404, {"error": "not found"})

    def image_file(self, p):
        if not p:
            return self.send(404, {"error": "not found"})
        with open(p, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "private, max-age=3600")
        self.end_headers()
        self.wfile.write(data)

    def posts_write(self, method, step):
        """Post Studio writes. Nothing here posts to any site; the person does that from each site."""
        if method == "POST" and step == ["photo"]:
            if self.headers.get("X-Desk-Upload") != "1":
                return self.send(415, {"error": "upload header required"})
            n = int(self.headers.get("Content-Length") or 0)
            if n > posts.VIDEO_MAX:
                self.close_connection = True
                return self.send(413, {"error": "A file can be up to 1 GB"})
            name = unquote(self.headers.get("X-File-Name") or "")[:200]
            return self.send(*posts.add_file(self.rfile, n, name))
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self.send(415, {"error": "json only"})
        try:
            rec = self.body()
        except (ValueError, json.JSONDecodeError):
            return self.send(400, {"error": "bad json"})
        if method == "POST" and not step:
            return self.send(*posts.create(rec))
        if method == "POST" and step == ["connect"]:  # LinkedIn or Threads: the platform's own sign-in page; X: checks the keys on go.tany.im
            try:
                if rec.get("provider") == "x":
                    return self.send(200, {"handle": golinks.connect_x()})
                if rec.get("provider") in ("linkedin", "threads", "meta"):
                    return self.send(200, {"url": golinks.sign_in_link(rec["provider"])})
            except RuntimeError as e:
                return self.send(400, {"error": str(e)})
            return self.send(400, {"error": "unknown"})
        if method == "POST" and step == ["youtube-connect"]:  # opens Google's page in the default browser
            threading.Thread(target=youtube.auth, daemon=True).start()
            return self.send(200, {"ok": True})
        if method == "POST" and step == ["links"]:  # a short link made by hand on the Links tab
            try:
                return self.send(200, {"short": golinks.shorten(str(rec.get("dest") or ""), str(rec.get("source") or "other"),
                                                                 str(rec.get("campaign") or "")[:60], str(rec.get("label") or "")[:120])})
            except RuntimeError as e:
                return self.send(400, {"error": str(e)})
        if method == "POST" and len(step) == 3 and step[0] == "links" and step[2] == "off":
            try:
                return self.send(200, golinks.turn_off(step[1]))
            except RuntimeError as e:
                return self.send(502, {"error": str(e)})
        if method == "PUT" and step == ["settings"]:
            return self.send(*posts.save_settings(rec))
        if method == "POST" and step == ["copy"]:
            return self.send(*posts.copy_html(rec.get("html"), rec.get("plain")))
        pid = unquote(step[0]) if step else ""
        if method == "PUT" and len(step) == 1:
            return self.send(*posts.change(pid, rec))
        if method == "POST" and step[1:] == ["regen"]:
            return self.send(*posts.regen(pid, rec))
        if method == "POST" and step[1:] == ["rest"]:  # the first draft is good: the other places from it
            return self.send(*posts.rest_from_first(pid, rec))
        if method == "POST" and step[1:] == ["approve"]:  # the person pressed Post now, Schedule or Next slot
            return self.send(*posts.approve(pid, rec))
        if method == "POST" and step[1:] == ["unqueue"]:
            return self.send(*posts.cancel_queued(pid, str(rec.get("target") or "")))
        if method == "POST" and step[1:] == ["move"]:  # the queue (#queue): a waiting post goes to another time
            return self.send(*posts.move_queued(pid, str(rec.get("target") or ""), rec.get("at")))
        if method == "POST" and step[1:] == ["retry"]:  # the queue: a failed post goes in again
            return self.send(*posts.retry(pid, str(rec.get("target") or "")))
        if method == "POST" and step[1:] == ["save"]:
            return self.send(*posts.save_image(pid, str(rec.get("target") or ""), int(rec.get("n") or 0)))
        if method == "POST" and step[1:] == ["savevideo"]:
            return self.send(*posts.save_video(pid, str(rec.get("target") or "")))
        if method == "POST" and step[1:] == ["note"]:  # saves a draft on note; never publishes
            return self.send(*posts.note_save(pid))
        if method == "POST" and step[1:] == ["savedoc"]:
            return self.send(*posts.save_doc(pid, str(rec.get("doc") or "")))
        if method == "POST" and step[1:] == ["publish"]:  # the company site: the person pressed Publish or Schedule
            return self.send(*posts.news_publish(pid, rec))
        if method == "POST" and step[1:] == ["unpublish"]:
            return self.send(*posts.news_unpublish(pid))
        return self.send(404, {"error": "not found"})

    def glance_shot(self, name):
        """A Glance picture, kept 24 hours. Only this page may load it: another site cannot embed or read it."""
        p = glance.shot_path(name)
        if not p:
            return self.send(404, {"error": "not found"})
        with open(p, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def lifelog_photo(self, name):
        p = lifelog.photo_path(name)
        if not p:
            return self.send(404, {"error": "not found"})
        with open(p, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", lifelog.MEDIA.get(os.path.splitext(p)[1], "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def route(self):
        p = urlsplit(self.path).path.rstrip("/").split("/")[1:]  # ['api','memos','id']
        if len(p) >= 2 and p[0] == "api" and p[1] in COLLECTIONS:
            return p[1], (unquote(p[2]) if len(p) > 2 else None)
        return None, None

    ROUTINE_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".png": "image/png",
                     ".webmanifest": "application/manifest+json", ".svg": "image/svg+xml"}

    CAL_FILES = {"": ("cal.html", "text/html; charset=utf-8"), "nunito.woff2": ("nunito.woff2", "font/woff2")}

    def cal_file(self, path):
        """The Calendar page (secretary/public/cal.html: Dial and Path) at /cal/. Here it asks /api/secretary/cal, so it
        reads and writes this Desk directly, with no cloud in between. Only the two files it needs are served."""
        if path == "/cal":
            self.send_response(301)
            self.send_header("Location", "/cal/")
            self.end_headers()
            return
        hit = self.CAL_FILES.get(path[len("/cal/"):])
        if not hit:
            return self.send(404, {"error": "not found"})
        try:
            with open(os.path.join(ROOT, "..", "secretary", "public", hit[0]), "rb") as f:
                return self.send(200, f.read(), hit[1])
        except OSError:
            return self.send(404, {"error": "not found"})

    APP_FILES = {"": ("index.html", "text/html; charset=utf-8"), "chat.js": ("chat.js", "text/javascript; charset=utf-8"), "nunito.woff2": ("nunito.woff2", "font/woff2"),
                 "qr/work.svg": ("qr/work.svg", "image/svg+xml"), "qr/blog.svg": ("qr/blog.svg", "image/svg+xml"),
                 "qr/casual.svg": ("qr/casual.svg", "image/svg+xml"), "qr/company.svg": ("qr/company.svg", "image/svg+xml")}

    def app_file(self, path):
        """The Secretary app (secretary/public/index.html, five tabs) at /app/ for the Mac window (Secretary.app). Here its
        tabs read this Desk directly: /api/secretary/tasks, /api/secretary/cal, /cal/ and /routine/. Only these files."""
        if path == "/app":
            self.send_response(301)
            self.send_header("Location", "/app/")
            self.end_headers()
            return
        hit = self.APP_FILES.get(path[len("/app/"):])
        if not hit:
            return self.send(404, {"error": "not found"})
        try:
            with open(os.path.join(ROOT, "..", "secretary", "public", hit[0]), "rb") as f:
                return self.send(200, f.read(), hit[1])
        except OSError:
            return self.send(404, {"error": "not found"})

    def routine_file(self, path):
        """The Routine app (secretary/public/routine) at /routine/. Here it reads and writes this Desk's routines directly.
        Only plain file names in that one folder are served."""
        if path == "/routine":
            self.send_response(301)
            self.send_header("Location", "/routine/")
            self.end_headers()
            return
        name = path[len("/routine/"):] or "index.html"
        ext = os.path.splitext(name)[1]
        if "/" in name or name.startswith(".") or ext not in self.ROUTINE_TYPES:
            return self.send(404, {"error": "not found"})
        try:
            with open(os.path.join(ROOT, "..", "secretary", "public", "routine", name), "rb") as f:
                return self.send(200, f.read(), self.ROUTINE_TYPES[ext])
        except OSError:
            return self.send(404, {"error": "not found"})

    def vendor_file(self, path):
        """Libraries kept on this Mac (desk/vendor: three.js and three-vrm for AI Tatsuki's 3D model). JavaScript only,
        no '..', so nothing outside that folder is served."""
        rel = path[len("/vendor/"):]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_\-./]*\.js", rel) or ".." in rel:
            return self.send(404, {"error": "not found"})
        base = os.path.realpath(os.path.join(ROOT, "vendor"))
        full = os.path.realpath(os.path.join(base, rel))
        if not full.startswith(base + os.sep):
            return self.send(404, {"error": "not found"})
        try:
            with open(full, "rb") as f:
                body = f.read()
        except OSError:
            return self.send(404, {"error": "not found"})
        self.send_response(200)
        self.send_header("Content-Type", "text/javascript; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "private, max-age=86400")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.allowed():
            return self.send(403, {"error": "forbidden"})
        path = urlsplit(self.path).path
        if path in ("/", "/index.html"):
            return self.send(200, page(), "text/html; charset=utf-8")
        if path.startswith("/vendor/"):
            return self.vendor_file(path)
        if path == "/routine" or path.startswith("/routine/"):
            return self.routine_file(path)
        if path == "/cal" or path.startswith("/cal/"):
            return self.cal_file(path)
        if path == "/app" or path.startswith("/app/"):
            return self.app_file(path)
        if path == "/api/routine-link":  # the phone's one-time setup link; the passphrase rides in the # part, never sent to a server
            k = routine_sync.key()
            return self.send(200, {"url": routine_sync.APP + ("#key=" + urllib.parse.quote(k, safe="") if k else ""), "sync": bool(k)})
        if path.startswith("/uploads/"):
            return self.upload_get(path.rsplit("/", 1)[1])
        if path.startswith("/card-images/"):  # flashcard photos saved from Wikimedia Commons
            p = card_media.image_path(path.rsplit("/", 1)[1])
            if not p:
                return self.send(404, {"error": "no such file"})
            with open(p, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "image/png" if p.endswith(".png") else "image/jpeg")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "max-age=31536000, immutable")
            self.end_headers()
            self.wfile.write(data)
            return
        if path.startswith("/videos/"):
            return self.video_get(path.rsplit("/", 1)[1])
        if path == "/api/reel":
            return self.send(200, reel_desk.view())
        m = re.match(r"^/api/reel/([A-Za-z0-9_-]{1,40})(/file)?$", path)
        if m and not m.group(2):
            return self.send(*reel_desk.detail(m.group(1)))
        if m:
            info = reel_desk.file_info(m.group(1), parse_qs(urlsplit(self.path).query).get("p", [""])[0])
            if not info:
                return self.send(404, {"error": "no such file"})
            return self.range_file(*info)
        if path == "/api/gallery":
            return self.send(200, gallery().desk_view())
        if path.startswith("/gallery-photos/"):
            f = gallery().desk_photo(path.rsplit("/", 1)[1])
            if not f:
                return self.send(404, {"error": "no such file"})
            with open(f, "rb") as fh:
                data = fh.read()
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "max-age=86400")
            self.end_headers()
            return self.wfile.write(data)
        if path.startswith("/heritage-photos/"):
            return self.heritage_photo(path.rsplit("/", 1)[1])
        col, doc_id = self.route()
        if col and doc_id is None:
            with LOCK:
                return self.send(200, load(col))
        if path == "/api/focus/state":
            return self.send(*focus_state())
        if path == "/health":
            return self.send(200, {"ok": True})
        if path == "/api/followups":
            core = followup_core()
            return self.send(200, core.desk_view()) if core else self.send(404, {"error": "not found"})
        if path == "/api/whatsapp":
            return self.send(200, whatsapp_view())
        if path == "/api/line":
            return self.send(200, line_view())
        if path == "/api/instagram":
            return self.send(200, instagram_dm.view())
        if path == "/api/bank":
            try:
                return self.send(200, bank.view())
            except bank.BankError:
                return self.send(500, {"error": "read"})
        if path.startswith("/api/voice/"):
            return self.send(*voice.handle("GET", path.split("/")[3:], {}))
        if path == "/api/reflect":
            return self.send(200, reflect.state(load, LOCK))
        if path == "/api/meetcheck/status":
            return self.send(200, meetcheck.status())
        if path == "/api/minutes":
            return self.send(200, {**minutes_insight.decorate(minutes.view()), "mail": minutes_mail.status()})
        if path in ("/api/minutes/insights", "/api/minutes/events"):  # the month's meetings and hours; past events around a day
            return self.send(*minutes_insight.handle_get(path, parse_qs(urlsplit(self.path).query)))
        if path.startswith("/api/minutes/") and path.count("/") == 3:
            try:
                return self.send(200, minutes.get(path.split("/")[3]))
            except minutes.MinutesError as e:
                return self.send(404, {"error": str(e)})
        if path == "/api/accounts":
            try:
                return self.send(200, accounts.view())
            except accounts.AccountsError:
                return self.send(500, {"error": "read"})
        if path == "/api/langmap":  # Language Map: everything the map draws with (public data only)
            return self.send(200, langmap.summary())
        if path == "/api/langmap/world":
            return self.send(200, langmap.world())
        if path.startswith("/api/langmap/country/"):
            return self.send(*langmap.country(unquote(path.rsplit("/", 1)[1])))
        if path.startswith("/api/langmap/language/"):
            return self.send(*langmap.language(unquote(path.rsplit("/", 1)[1])))
        if path == "/api/translate/state":  # which engine translates now, the month's characters, the card candidates
            return self.send(200, translate.state())
        if path == "/api/menubar":  # the menu bar app: today's events and Home's Today tasks, read only
            return self.send(200, menubar.state(DATA, load))
        if path == "/api/news/today":  # Sift Daily's headlines, kept by news_sync every 5 minutes
            return self.send(200, news_sync.today())
        if path == "/floatwords-overlay.html":  # Floating words over every app: the Mac app TatsukiWords shows this page
            with open(os.path.join(ROOT, "floatwords-overlay.html"), "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        if path == "/floatcards.js":  # Floating words: the corner card the Desk and Transcribe pages draw
            with open(os.path.join(ROOT, "floatcards.js"), "rb") as f:
                return self.send(200, f.read(), "text/javascript; charset=utf-8")
        if path in ("/langmix.js", "/langmix.json"):  # Mixed languages: a few labels per screen in another language
            with open(os.path.join(ROOT, path[1:]), "rb") as f:
                return self.send(200, f.read(), ("text/javascript" if path.endswith(".js") else "application/json") + "; charset=utf-8")
        if path == "/rb-notation.js":  # Rhizome Box's notation, so the Reader draws a page as Rhizome Box does
            body = reader_notes.notation()
            return self.send(200, body, "text/javascript; charset=utf-8") if body else self.send(404, {"error": "not found"})
        if path == "/api/reader/rb/page":
            return self.send(*reader_notes.page((parse_qs(urlsplit(self.path).query).get("title") or [""])[0]))
        if path == "/api/reader/rb/titles":
            return self.send(*reader_notes.titles((parse_qs(urlsplit(self.path).query).get("q") or [""])[0]))
        if path == "/api/reader/drive":  # Reader: one folder, the recent files or a search in Google Drive (not saved)
            q = parse_qs(urlsplit(self.path).query)
            return self.send(*reader_drive.listing((q.get("folder") or [""])[0], (q.get("view") or ["mine"])[0], (q.get("q") or [""])[0]))
        if path == "/api/reader/books":  # Desk Reader: the books on this Mac (desk/reader.py); titles and progress only
            return self.send(200, reader.list_books())
        m = re.fullmatch(r"/api/reader/books/([a-z0-9]+)/parallel/(\d+)", path)
        if m:
            return self.send(*reader_parallel.state(m.group(1), int(m.group(2))))
        m = re.fullmatch(r"/api/reader/books/([a-z0-9]+)/audio/find", path)
        if m:  # Drive folders with audio for this book (desk/reader_audio.py); read only, not saved
            return self.send(*reader_audio.find(m.group(1), (parse_qs(urlsplit(self.path).query).get("q") or [""])[0]))
        m = re.fullmatch(r"/api/reader/books/([a-z0-9]+)/audio/([A-Za-z0-9_-]{1,200})", path)
        if m:  # one track of the book, taken from Drive the first time and kept on this Mac
            got = reader_audio.track(m.group(1), m.group(2))
            return self.range_file(*got) if isinstance(got[0], str) else self.send(*got)
        m = re.fullmatch(r"/api/reader/books/([a-z0-9]+)/pdfinfo", path)
        if m:
            return self.send(*reader_pages.info(m.group(1)))
        m = re.fullmatch(r"/api/reader/books/([a-z0-9]+)/page/(\d+)/words", path)
        if m:
            return self.send(*reader_pages.words(m.group(1), int(m.group(2))))
        m = re.fullmatch(r"/api/reader/books/([a-z0-9]+)/page/(\d+)\.png", path)
        if m:  # a page of a PDF as a picture, made once per sharpness and kept 30 days after it was last opened
            code, out = reader_pages.render(m.group(1), int(m.group(2)), parse_qs(urlsplit(self.path).query).get("scale", ["2"])[0])
            if code != 200:
                return self.send(code, out)
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(out)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "private, max-age=86400")
            self.end_headers()
            self.wfile.write(out)
            return
        if path.startswith("/api/reader/books/") and path.count("/") == 4:
            return self.send(*reader.get(path.rsplit("/", 1)[1]))
        if path == "/api/reader/gvoices":  # Google's natural voices for a language (desk/gtts.py); empty without a key
            lang = parse_qs(urlsplit(self.path).query).get("lang", ["en"])[0]
            try:
                return self.send(200, {"voices": eo_tts.voices(lang) + gtts.voices(lang), **gtts.status()})
            except gtts.Unavailable as e:
                return self.send(200, {"voices": eo_tts.voices(lang), "error": str(e), **gtts.status()})
        if path == "/api/reader/voices":
            return self.send(200, reader.voices_for(parse_qs(urlsplit(self.path).query).get("lang", ["en"])[0]))
        if path == "/api/rhizomebox":  # how much of Rhizome Box's room is used (numbers only)
            return self.send(200, {**rhizomebox_backup.usage(), "ainote": ainote.status()} if PORT == 4747 else {})
        if path == "/api/langbook":  # the language notebook pages in Rhizome Box (desk/langbook.py)
            return self.send(200, langbook.status(load_locked("lookups"), load_locked("cards")))
        if path == "/api/words":  # every word looked up or put in Anki, per language (desk/words.py)
            return self.send(200, words.state(load_locked))
        if path.split("?")[0] == "/api/words/preview":  # what the Rhizome Box pages would say
            return self.send(200, {"pages": words.preview(words.book_from(load_locked), parse_qs(urlsplit(self.path).query).get("lang", [""])[0][:12] or None)})
        if path.startswith("/api/words/lang/"):
            return self.send(200, {"words": words.word_list(words.book_from(load_locked), path.rsplit("/", 1)[1][:12])})
        if path == "/api/anki":  # Desk words -> Anki (desk/anki.py): is Anki open, what waits, Anki's due count
            with LOCK:
                all_cards = load("cards")
            return self.send(200, anki.status(all_cards))
        if path == "/api/floatcards":  # Floating words: settings, today's counts, languages (desk/floatcards.py)
            return self.send(200, floatcards.view(load_locked("cards")))
        if path == "/api/floatcards/speak":  # Floating words: the word read aloud (English is American, and Russian)
            q = parse_qs(urlsplit(self.path).query)
            code, body = floatcards.speak_card(load_locked("cards"), (q.get("id") or [""])[0])
            if code != 200:
                return self.send(code, body)
            self.send_response(200)
            self.send_header("Content-Type", "audio/mp4")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "max-age=86400")
            self.end_headers()
            return self.wfile.write(body)
        if path == "/api/floatcards/next":  # one clock for the Desk, Transcribe and Chrome: the first to ask gets the round
            q = parse_qs(urlsplit(self.path).query)
            return self.send(200, floatcards.next_round(load_locked("cards"), (q.get("surface") or ["desk"])[0],
                                                        force=(q.get("force") or [""])[0] == "1"))
        if path == "/api/cards/due":  # flashcards waiting today (desk/cards.py)
            with LOCK:
                return self.send(200, cards.due(load("cards"), load("cardlog")))
        if path == "/api/cards-link":  # the phone's one-time setup link for the Cards app; the passphrase rides in the # part
            k = cards_sync.key()
            return self.send(200, {"url": cards_sync.APP + ("#key=" + urllib.parse.quote(k, safe="") if k else ""), "sync": bool(k)})
        if path == "/api/music":
            return self.send(200, music.view())
        if path == "/api/nature":
            return self.send(200, nature.view())
        if path == "/api/perf":
            return self.send(200, perf.public())
        if path == "/api/netspeed":
            return self.send(200, netspeed.view())
        if path == "/api/secretary" or path.startswith("/api/secretary/"):  # AI Secretary: state, one call, the iPhone link
            return self.send(*secretary.handle("GET", path.split("/")[3:], {}))
        if path == "/api/ideaears" or path.startswith("/api/ideaears/"):  # Idea Ears: listening, the ideas, the menu bar's answer
            return self.send(*ideaears.handle("GET", path.split("/")[3:], {}))
        if path.startswith("/ideaears-mocks/"):  # Idea Ears: a mock screen of an idea (PNG made on this Mac)
            bits = path.split("/")
            p = ideaears.mock_file(bits[2], bits[3]) if len(bits) == 4 else None
            if not p:
                return self.send(404, {"error": "no such file"})
            with open(p, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)
            return
        if path == "/api/teamboard" or path.startswith("/api/teamboard/"):  # Team Board: the goals, one goal with its jobs and posts
            return self.send(*teamboard.handle("GET", path.split("/")[3:], {}))
        if path == "/api/team":  # Agents: the roster, the briefs and what looks stopped (desk/team.py)
            return self.send(200, team.view())
        if path == "/api/learnvids":  # Learn videos: the list and each summary (desk/learnvid.py)
            return self.send(*learnvid.handle("GET", ["learnvids"], {}))
        if path == "/api/aitatsuki":  # AI Tatsuki: the picked voice and the clips to pick from (desk/aitatsuki.py)
            return self.send(200, aitatsuki.view())
        if path == "/api/aitatsuki/talk":  # which model talks, this month's spend and the cap (desk/aitatsuki_talk.py)
            return self.send(200, aitatsuki_talk.view())
        if path == "/api/aitatsuki/filler":  # a ready-made short answer ("うん。") in his voice, while Claude thinks
            code, out = aitatsuki.filler(parse_qs(urlsplit(self.path).query).get("lang", ["ja"])[0])
            return self.send(code, out, "audio/mp4") if code == 200 else self.send(code, out)
        if path == "/api/aitatsuki/model.vrm":  # the 3D model (VRM), made in VRoid and Blender on this Mac
            code, out = aitatsuki.model_file()
            return self.send(code, out, "model/gltf-binary") if code == 200 else self.send(code, out)
        if path == "/api/aitatsuki/daily":  # the evening talk in his voice: topics, made days, Drive links (desk/aitatsuki_daily.py)
            return self.send(200, aitatsuki_daily.view())
        m = re.match(r"^/api/aitatsuki/daily/(\d{4}-\d{2}-\d{2})\.mp3$", path)
        if m:
            code, out = aitatsuki_daily.audio(m.group(1))
            return self.send(code, out, "audio/mpeg") if code == 200 else self.send(code, out)
        if path == "/api/aitatsuki/mind":  # the mind notes: worries, thinking habits, what he values (desk/aitatsuki_mind.py)
            return self.send(200, aitatsuki_mind.view())
        if path == "/api/aitatsuki/persona":  # the persona note and Tatsuki's own notes (desk/aitatsuki_persona.py)
            return self.send(200, aitatsuki_persona.view())
        m = re.match(r"^/api/aitatsuki/clip/([0-9a-f]{32}-\d+)\.wav$", path)
        if m:  # one candidate clip of Tatsuki's own voice, cut from a Transcribe recording on the fly
            code, out = aitatsuki.clip(m.group(1))
            return self.send(code, out, "audio/wav") if code == 200 else self.send(code, out)
        if path == "/api/lifebots":
            return self.send(200, {**lifebots.view(), "mail": daily_mail.status()})
        if path == "/api/dayrecap":  # Today recap's evening notification: settings and what it would say (desk/day_recap.py)
            return self.send(200, day_recap.view())
        if path == "/api/dailymail/preview":  # the mail as it would go now; nothing is sent
            return self.send(200, daily_mail.preview())
        if path == "/api/startclean":  # the apps closed at startup (desk/startup_clean.py); names only
            return self.send(200, startup_clean.view())
        if path == "/api/wifi-login":  # what Wi-Fi this Mac is on and whether it needs a sign-in (desk/wifi_login.py); opens nothing
            return self.send(200, wifi_login.view())
        if path == "/api/footprint":  # rough daily CO2e from records already here (desk/footprint.py); nothing is sent anywhere
            return self.send(200, footprint.view(parse_qs(urlsplit(self.path).query).get("period", ["7"])[0]))
        if path == "/api/footprint/home":
            return self.send(200, footprint.home())
        if path == "/api/insights":  # every number on one screen (desk/insights.py); reads the other screens' records
            return self.send(200, insights.view(load_locked))
        if path == "/api/transcribe":
            return self.send(200, transcribe_desk.view())
        if re.match(r"^/api/transcribe/[0-9a-f]{32}/text$", path):  # Copy text on the list (the transcriber's own text)
            return self.send(*transcribe_desk.text(path.split("/")[3]))
        if path == "/api/transcribe/auto":  # auto-recording: on or off, and the one going on
            return self.send(*transcribe_desk.auto(check="check=1" in urlsplit(self.path).query))
        if path.startswith("/api/utilities/file/"):
            return self.utility_file(path.rsplit("/", 1)[1])
        if path == "/api/ideas":  # Tafer ideas (desk/post_ideas.py)
            return self.send(200, post_ideas.view())
        if path == "/api/posts" or path.startswith("/api/posts/"):
            return self.posts_get(path.split("/")[3:])
        if path == "/api/showcase":
            return self.send(200, showcase.view())
        if path.startswith("/api/campus/issues/") and path.endswith("/preview"):
            page_ = campus.preview(path.split("/")[4])
            return self.send(200, page_, "text/html; charset=utf-8") if page_ else self.send(404, {"error": "not found"})
        if path == "/api/campus" or path.startswith("/api/campus/"):
            return self.send(*campus.handle("GET", [x for x in path.split("/")[3:] if x], {}))
        if path == "/api/book" or path.startswith("/api/book/"):
            q = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
            return self.send(*book.handle("GET", [x for x in path.split("/")[3:] if x], q))
        if path == "/api/forms" or path.startswith("/api/forms/"):
            return self.send(*forms.handle("GET", [x for x in path.split("/")[3:] if x], {}))
        if path == "/api/mailclean":
            return self.send(200, gmail_clean.view())
        if path == "/api/people" or path.startswith("/api/people/"):
            if PORT != 4747 and not people.TEST:
                return self.send(200, {"people": [], "companies": [], "duplicates": [], "check": [], "hi": None, "test": True})
            return self.send(*people.handle("GET", [x for x in path.split("/")[3:] if x], {}))
        if path == "/api/deadlines":
            return self.send(*deadlines.handle("GET", [], {}))
        if path == "/api/unimail":
            return self.send(200, {k: v for k, v in unimail.status().items() if k != "url"})
        if path == "/api/body":
            return self.send(200, lifelog.view())
        if path == "/api/receipts":
            return self.send(200, lifelog.receipts_view(parse_qs(urlsplit(self.path).query).get("month", [None])[0]))
        if path.startswith("/lifelog-photos/"):
            return self.lifelog_photo(path.rsplit("/", 1)[1])
        if path == "/api/igfans":  # Followers: other people's data, only to this page
            return self.send(200, igfans.view(parse_qs(urlsplit(self.path).query).get("account", [""])[0]))
        if path == "/api/igfans/cleanup":  # the unfollow list, also for the Chrome side panel (chrome-followers/)
            return self.send(200, igfans.cleanup(parse_qs(urlsplit(self.path).query).get("account", [""])[0]))
        if path == "/api/igfans/status":
            return self.send(200, igfans.status(parse_qs(urlsplit(self.path).query).get("account", [""])[0]))
        if path == "/api/room":  # 🏠 Room numbers for one period (week, month, prevmonth); read only
            period = parse_qs(urlsplit(self.path).query).get("period", ["month"])[0]
            try:
                return self.send(200, room_data.view(period, load=load))
            except ValueError:
                return self.send(400, {"error": "bad period"})
        if path == "/room/room.js":  # 🏠 Room: the 3D room view (desk/room/room.js, three.js from desk/vendor)
            with open(os.path.join(ROOT, "room", "room.js"), encoding="utf-8") as f:
                return self.send(200, f.read(), "text/javascript; charset=utf-8")
        if path == "/igfans/core.js":  # the analysis itself, shared with a page outside the Desk later
            with open(igfans.CORE, encoding="utf-8") as f:
                return self.send(200, f.read(), "text/javascript; charset=utf-8")
        if path == "/api/glance":
            return self.send(200, {**glance.view(), "nudge": screen_nudge.view()})
        if path.startswith("/glance-shots/"):
            return self.glance_shot(path.rsplit("/", 1)[1])
        if path == "/api/notify":
            return self.send(200, {**notify.view(), "telegram": tg_notify.view()})
        if path == "/api/pc":
            brief = "summary" in parse_qs(urlsplit(self.path).query)
            return self.send(200, pc_monitor.summary() if brief else pc_monitor.snapshot())
        if path == "/api/wifi":  # the name of the current Wi-Fi only; the password is not touched here
            return self.send(200, wifi_qr.current())
        if path.startswith("/api/web/"):
            return self.web_get(path.rsplit("/", 1)[1], parse_qs(urlsplit(self.path).query))
        if path == "/api/usage":
            return self.send(200, {**usage.view(parse_qs(urlsplit(self.path).query).get("period", ["14"])[0]), "on": usage.enabled(PORT)})
        if path == "/api/tabs":
            return self.send(200, tabs.read())  # the tab bar's open tabs (desk/tabs.py); a test run reads its own folder
        if path == "/api/layout":
            return self.send(200, usage.public(usage.read_layout(), usage.enabled(PORT)))
        if path == "/api/site":
            # tany.im analytics (desk/site_sync.py): read from desk/data/site/, nothing is fetched here
            q = parse_qs(urlsplit(self.path).query)
            return self.send(200, site_sync.view(q.get("period", ["7"])[0], q.get("from", [None])[0], q.get("to", [None])[0]))
        if path == "/api/site/home":
            return self.send(200, site_sync.home_line() or {})
        if path == "/api/rakuten":
            return self.send(200, rakuten_aff.view(parse_qs(urlsplit(self.path).query).get("month", [None])[0]))
        if path == "/api/rakuten/room":
            return self.send(200, rakuten_room.view())
        if path == "/api/rakuten/home":
            return self.send(200, rakuten_aff.home())
        if path == "/api/poststats":
            return self.send(200, poststats.view(parse_qs(urlsplit(self.path).query).get("period", ["1"])[0]))
        if path == "/api/poststats/home":
            return self.send(200, poststats.home())
        if path == "/api/claude-usage":
            return self.send(200, claude_usage.view())
        if path == "/api/summary":
            return self.send(200, home_summary.summary())  # Home's summary tiles; reads the Desk's files, keeps nothing (desk/home_summary.py)
        if path == "/api/studytime":
            return self.send(200, study_time.view())  # study minutes from screen time, nothing new is tracked (desk/study_time.py)
        if path == "/api/screentime":
            q = parse_qs(urlsplit(self.path).query)
            return self.send(200, screentime_sync.view(q.get("period", ["week"])[0], q.get("device", ["mac"])[0]))
        if path == "/api/wise":
            return self.send(*wise_view(wise_query(self.path)))
        if path == "/api/wise/world":
            return self.send(200, wise_report.world())
        if path == "/api/wise/export":
            return self.wise_export()
        if path == "/api/memolink":
            core = memolink_core()
            return self.send(200, core.desk_view()) if core else self.send(404, {"error": "not found"})
        self.send(404, {"error": "not found"})

    def heritage_photo(self, name):
        m = HERITAGE_PHOTO.match(name)
        try:
            with open(os.path.join(DATA, "heritage", "photos", name), "rb") as f:
                data = f.read() if m else None
        except OSError:
            data = None
        if data is None:
            return self.send(404, {"error": "no such file"})
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg" if m.group(1) == "jpg" else "image/png")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "max-age=31536000, immutable")
        self.end_headers()
        self.wfile.write(data)

    def upload_get(self, name):
        m = UPLOAD_NAME.match(name)
        try:
            with open(os.path.join(UPLOADS, name), "rb") as f:
                data = f.read() if m else None
        except OSError:
            data = None
        if data is None:
            return self.send(404, {"error": "no such file"})
        self.send_response(200)
        self.send_header("Content-Type", UPLOAD_TYPES[m.group(1)])
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Disposition", "inline")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "max-age=31536000, immutable")
        self.end_headers()
        self.wfile.write(data)

    def video_post(self, head, n):
        """A video, written to disk as it arrives (never whole in memory) and named by its content."""
        if n > VIDEO_MAX:
            self.close_connection = True
            return self.send(413, {"error": "The limit is 2GB"})
        os.makedirs(VIDEOS, exist_ok=True)
        tmp = os.path.join(VIDEOS, ".up-" + secrets.token_hex(6) + ".tmp")
        h, left = hashlib.sha256(head), n - len(head)
        try:
            with open(tmp, "wb") as f:
                f.write(head)
                while left > 0:
                    chunk = self.rfile.read(min(1 << 20, left))
                    if not chunk:
                        break
                    h.update(chunk)
                    f.write(chunk)
                    left -= len(chunk)
            if left:
                os.remove(tmp)
                return self.send(400, {"error": "The upload stopped part way"})
            name = h.hexdigest()[:32] + "." + video_kind(head)
            path = os.path.join(VIDEOS, name)
            if os.path.exists(path):
                os.remove(tmp)
            else:
                os.replace(tmp, path)
            return self.send(200, {"url": "/videos/" + name, "size": n})
        except OSError:
            try:
                os.remove(tmp)
            except OSError:
                pass
            return self.send(500, {"error": "Could not save"})

    def range_file(self, path, ctype):
        """A file of a reel (desk/reel_desk.py already checked it is inside ~/Reels/<reel>/), with byte ranges for video."""
        size = os.path.getsize(path)
        start, end = 0, size - 1
        r = re.match(r"^bytes=(\d*)-(\d*)$", self.headers.get("Range") or "")
        if r and (r[1] or r[2]):
            if r[1]:
                start, end = int(r[1]), min(int(r[2]), size - 1) if r[2] else size - 1
            else:
                start = max(0, size - int(r[2]))
            if start > end or start >= size:
                self.send_response(416)
                self.send_header("Content-Range", "bytes */%d" % size)
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")  # a new render keeps the name of nothing, but a re-made thumbnail does
        self.end_headers()
        try:
            with open(path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def video_get(self, name):
        """Byte ranges: Safari and the Desk window will not play an MP4 without them, and seeking uses them everywhere."""
        m = VIDEO_NAME.match(name)
        path = os.path.join(VIDEOS, name) if m else ""
        if not m or not os.path.isfile(path):
            return self.send(404, {"error": "no such file"})
        size = os.path.getsize(path)
        start, end = 0, size - 1
        r = re.match(r"^bytes=(\d*)-(\d*)$", self.headers.get("Range") or "")
        if r and (r[1] or r[2]):
            if r[1]:
                start, end = int(r[1]), min(int(r[2]), size - 1) if r[2] else size - 1
            else:
                start = max(0, size - int(r[2]))
            if start > end or start >= size:
                self.send_response(416)
                self.send_header("Content-Range", "bytes */%d" % size)
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        else:
            self.send_response(200)
        self.send_header("Content-Type", VIDEO_TYPES[m.group(1)])
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "max-age=31536000, immutable")
        self.end_headers()
        try:
            with open(path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def upload_post(self):
        # the custom header needs a CORS preflight this server never answers, so another site's page cannot post here
        if self.headers.get("X-Desk-Upload") != "1":
            return self.send(415, {"error": "upload header required"})
        n = int(self.headers.get("Content-Length") or 0)
        head = self.rfile.read(min(n, 64))
        if video_kind(head) and not upload_kind(head):
            return self.video_post(head, n)
        if n > UPLOAD_MAX:
            self.close_connection = True
            return self.send(413, {"error": "The limit is 20MB"})
        try:
            return self.send(200, {"url": save_upload(head + self.rfile.read(n - len(head)))})
        except ValueError as e:
            return self.send(415, {"error": str(e)})
        except OSError:
            return self.send(500, {"error": "Could not save"})

    def web_get(self, what, q):
        one = lambda k, default="": q.get(k, [default])[0]
        num = lambda k: float(one(k)) if re.fullmatch(r"\d+(\.\d+)?", one(k)) else None
        scope = (one("period", "week"), one("from") or None, one("to") or None)
        moment = (num("after"), num("before"))
        offset = int(num("offset") or 0)
        if what == "sites":
            return self.send(200, chrome_web_sync.sites_view(*scope, one("q")))
        if what == "visits":
            return self.send(200, chrome_web_sync.visits_view(*scope, one("q"), one("site"), *moment, offset))
        if what == "searches":
            return self.send(200, chrome_web_sync.searches_view(*scope, one("q"), offset))
        if what == "export":
            data = chrome_web_sync.export_csv(one("tab", "sites"), *scope, one("q"), one("site"), *moment).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Disposition", 'attachment; filename="web-history.csv"')
            self.end_headers()
            return self.wfile.write(data)
        return self.send(404, {"error": "not found"})

    def web_time(self):
        # the one write that comes from outside localhost: only this Desk's own extension, by its fixed id
        host = (self.headers.get("Host") or "").split(":")[0]
        if host not in ("localhost", "127.0.0.1") or self.headers.get("Origin") != "chrome-extension://" + chrome_web_sync.EXTENSION_ID:
            return self.send(403, {"error": "forbidden"})
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self.send(415, {"error": "json only"})
        try:
            rec = self.body()
            added = chrome_web_sync.add_spans(rec.get("spans"), rec.get("diag"))
        except (ValueError, json.JSONDecodeError):
            return self.send(400, {"error": "bad json"})
        return self.send(400, {"error": "bad spans"}) if added is None else self.send(200, {"added": added})

    def web_put(self, parts, rec):
        if parts == ["exclude"]:
            out = chrome_web_sync.set_excluded(rec.get("site"), rec.get("on") is not False)
            return self.send(400, {"error": "bad site"}) if out is None else self.send(200, {"excluded": out})
        if len(parts) == 2 and parts[0] in ("visits", "searches"):
            ok = chrome_web_sync.hide(parts[0], unquote(parts[1]))
            return self.send(200, {"ok": True}) if ok else self.send(404, {"error": "not found"})
        return self.send(404, {"error": "not found"})

    def write(self, method):
        if method == "POST" and urlsplit(self.path).path == "/api/web/time":
            return self.web_time()
        if not self.allowed():
            return self.send(403, {"error": "forbidden"})
        if method == "POST" and urlsplit(self.path).path == "/api/uploads":
            return self.upload_post()
        if method == "POST" and urlsplit(self.path).path == "/api/aitatsuki/file" and self.headers.get("X-Desk-Upload") == "1":
            # AI Tatsuki: an audio or video file of Tatsuki's own (a YouTube video from YouTube Studio) to find his voice in
            n = int(self.headers.get("Content-Length") or 0)
            if n > aitatsuki.FILE_MAX:
                self.close_connection = True
                return self.send(413, {"error": "A file can be up to 4 GB"})
            return self.send(*aitatsuki.add_file(self.rfile, n, unquote(self.headers.get("X-File-Name") or "")))
        ru = re.match(r"^/api/reel/([A-Za-z0-9_-]{1,40})/upload$", urlsplit(self.path).path)
        if method == "POST" and ru and self.headers.get("X-Desk-Upload") == "1":
            # Reel Kit: a video or sound dropped on tafer's Edit screen goes into the reel's 01_素材 (the header needs a preflight no other site gets)
            n = int(self.headers.get("Content-Length") or 0)
            if n > reel_desk.UPLOAD_MAX:
                self.close_connection = True
                return self.send(413, {"error": "A file can be up to 8 GB"})
            return self.send(*reel_desk.upload(ru.group(1), self.rfile, n, unquote(self.headers.get("X-File-Name") or "")))
        if method == "POST" and urlsplit(self.path).path == "/api/reader/books" and self.headers.get("X-Desk-Upload") == "1":
            # a book file (.txt, .epub, PDF with text): the custom header needs a CORS preflight this server never answers
            n = int(self.headers.get("Content-Length") or 0)
            if n > reader.BOOK_MAX:
                self.close_connection = True
                return self.send(413, {"error": "A file can be up to 50 MB"})
            return self.send(*reader.add_file(self.rfile.read(n), unquote(self.headers.get("X-File-Name") or "")))
        if urlsplit(self.path).path in ("/api/words/hide", "/api/words/publish") and method in ("PUT", "POST"):
            return self.words_write(urlsplit(self.path).path)
        if method == "POST" and urlsplit(self.path).path == "/api/langbook/push":  # "Send now": the changed pages, whatever the hour
            st = langbook.push(load_locked("lookups"), load_locked("cards"))
            return self.send(200 if not st.get("error") else 502, {**langbook.status(load_locked("lookups"), load_locked("cards")), "error": st.get("error", "")})
        if method == "POST" and urlsplit(self.path).path == "/api/routine/open":
            return self.routine_open()
        if urlsplit(self.path).path.startswith("/api/floatcards/"):  # Floating words: OK / Got it / settings
            return self.floatcards_write(method, urlsplit(self.path).path.split("/")[3:])
        if method == "POST" and urlsplit(self.path).path in ("/api/anki/open", "/api/anki/sync"):
            return self.anki_post(urlsplit(self.path).path)
        if urlsplit(self.path).path.startswith("/api/reader/") or urlsplit(self.path).path in ("/api/cards/add", "/api/cards/lookup", "/api/cards/enrich", "/api/cards/suggest", "/api/cards/image"):
            return self.reader_write(method, urlsplit(self.path).path.split("/")[2:])  # PUT /api/cards/<id> stays an ordinary collection write
        if method == "POST" and urlsplit(self.path).path.startswith("/api/utilities/"):
            return self.utilities_post(urlsplit(self.path).path)
        if method == "POST" and urlsplit(self.path).path == "/api/wifi/qr":
            # same protection as claude(): Host/Origin checked, and JSON from another origin needs a preflight.
            # macOS asks the person before the keychain answers; only the rows of the code go back, never the password
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            try:
                rec = self.body()
            except (ValueError, json.JSONDecodeError):
                return self.send(400, {"error": "bad json"})
            return self.send(*wifi_qr.make(rec.get("password"), rec.get("ssid")))
        if urlsplit(self.path).path == "/api/ideas" or urlsplit(self.path).path.startswith("/api/ideas/"):  # Tafer ideas
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            try:
                rec = self.body()
            except (ValueError, json.JSONDecodeError):
                return self.send(400, {"error": "bad json"})
            if not isinstance(rec, dict):
                return self.send(400, {"error": "bad json"})
            parts_ = urlsplit(self.path).path.split("/")[3:]
            if method == "POST" and not parts_:
                return self.send(*post_ideas.add(rec))
            if method in ("PATCH", "PUT") and len(parts_) == 1:
                return self.send(*post_ideas.patch(parts_[0], rec))
            return self.send(405, {"error": "not allowed"})
        if urlsplit(self.path).path == "/api/posts" or urlsplit(self.path).path.startswith("/api/posts/"):
            return self.posts_write(method, urlsplit(self.path).path.split("/")[3:])
        if urlsplit(self.path).path.startswith("/api/ideaears/"):  # Idea Ears: listen, stop, Build, Open talk, redraw a screen
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):  # also bodiless posts: no form from a web page can start the mic
                return self.send(415, {"error": "json only"})
            try:
                rec = self.body()
            except (ValueError, json.JSONDecodeError):
                return self.send(400, {"error": "bad json"})
            return self.send(*ideaears.handle(method, urlsplit(self.path).path.split("/")[3:], rec))
        if urlsplit(self.path).path.startswith("/api/secretary/"):  # AI Secretary: answer, talk, hang up, settings, test call
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            try:
                rec = self.body()
            except (ValueError, json.JSONDecodeError):
                return self.send(400, {"error": "bad json"})
            code, out = secretary.handle(method, urlsplit(self.path).path.split("/")[3:], rec)
            if isinstance(out, (bytes, bytearray)):
                return self.send(code, out, "audio/mp4")
            return self.send(code, out)
        if urlsplit(self.path).path == "/api/teamboard" or urlsplit(self.path).path.startswith("/api/teamboard/"):  # Team Board: start, stop, go on, a note
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            try:
                rec = self.body()
            except (ValueError, json.JSONDecodeError):
                return self.send(400, {"error": "bad json"})
            return self.send(*teamboard.handle(method, urlsplit(self.path).path.split("/")[3:], rec))
        if urlsplit(self.path).path.startswith("/api/team/"):  # Agents: retire a role, mark a brief as read
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            try:
                rec = self.body()
            except (ValueError, json.JSONDecodeError):
                return self.send(400, {"error": "bad json"})
            return self.send(*team.handle(method, urlsplit(self.path).path.split("/")[3:], rec))
        if urlsplit(self.path).path.startswith("/api/learnvids/"):  # Learn videos: add a link, mark, remove, summarize again
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            try:
                rec = self.body()
            except (ValueError, json.JSONDecodeError):
                return self.send(400, {"error": "bad json"})
            return self.send(*learnvid.handle(method, urlsplit(self.path).path.split("/")[2:], rec))
        if method == "POST" and urlsplit(self.path).path == "/api/instagram/send":  # the person pressed Send on an Instagram reply
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            try:
                rec = self.body()
            except (ValueError, json.JSONDecodeError):
                return self.send(400, {"error": "bad json"})
            return self.send(*instagram_dm.send(str(rec.get("task") or ""), rec.get("text")))
        if method == "POST" and re.fullmatch(r"/api/room/tasks/[A-Za-z0-9_-]{4,64}/done", urlsplit(self.path).path):
            # 🏠 Room: the one write the room makes. It marks one task done and writes its "done" win, as the Tasks screen does.
            return self.send(*room_complete(urlsplit(self.path).path.split("/")[4]))
        col, doc_id = self.route()
        try:
            rec = self.body()
        except (ValueError, json.JSONDecodeError):
            return self.send(400, {"error": "bad json"})
        if method == "PUT" and urlsplit(self.path).path.startswith("/api/web/"):
            return self.web_put(urlsplit(self.path).path.split("/")[3:], rec)
        if urlsplit(self.path).path in ("/api/langmap/build", "/api/langmap/hide"):
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            if method == "POST" and urlsplit(self.path).path == "/api/langmap/build":
                return self.send(*langmap.start_build())
            if method == "PUT" and urlsplit(self.path).path == "/api/langmap/hide":
                return self.send(*langmap.set_hidden(rec))
            return self.send(405, {"error": "method not allowed"})
        if urlsplit(self.path).path == "/api/translate" or urlsplit(self.path).path.startswith(("/api/translate/", "/api/concepts/merge", "/api/concepts/split")):
            return self.translate_write(method, urlsplit(self.path).path, rec)
        if urlsplit(self.path).path.startswith("/api/bank/"):
            return self.bank_write(method, rec)
        if urlsplit(self.path).path.startswith("/api/accounts/"):
            return self.accounts_write(method, rec)
        if urlsplit(self.path).path.startswith("/api/voice/"):  # speak into a text box (local whisper)
            if method != "POST" or not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415 if method == "POST" else 405, {"error": "json only" if method == "POST" else "method not allowed"})
            return self.send(*voice.handle("POST", urlsplit(self.path).path.split("/")[3:], rec if isinstance(rec, dict) else {}))
        if urlsplit(self.path).path.startswith("/api/reflect/"):  # Reflections (the records are the reflections collection)
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            if method == "PUT" and urlsplit(self.path).path == "/api/reflect/settings":
                return self.send(*reflect.put_settings(rec if isinstance(rec, dict) else {}))
            if method == "POST" and urlsplit(self.path).path == "/api/reflect/scan":
                return self.send(200, {"new": reflect.scan(load, save, LOCK)})
            if method != "POST":
                return self.send(405, {"error": "method not allowed"})
            return self.send(*reflect.handle(urlsplit(self.path).path, rec if isinstance(rec, dict) else {}, load, upsert, LOCK))
        if urlsplit(self.path).path.startswith("/api/voicetype/"):  # Voice Type (Shift+F5): only an answer, never a record
            if method != "POST" or not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415 if method == "POST" else 405, {"error": "json only" if method == "POST" else "method not allowed"})
            return self.send(*voicetype_tidy.handle(urlsplit(self.path).path.split("/")[3], rec if isinstance(rec, dict) else {}))
        if urlsplit(self.path).path.startswith("/api/talk/"):  # Talk: only an answer, never a record
            if method != "POST" or not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415 if method == "POST" else 405, {"error": "json only" if method == "POST" else "method not allowed"})
            return self.send(*talk.handle(urlsplit(self.path).path.split("/")[3], rec if isinstance(rec, dict) else {}))
        if urlsplit(self.path).path.startswith("/api/meetcheck/"):  # Should we meet? (the records are the meetchecks collection)
            if method != "POST" or not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415 if method == "POST" else 405, {"error": "json only" if method == "POST" else "method not allowed"})
            return self.send(*meetcheck.handle(urlsplit(self.path).path.split("/")[3], rec if isinstance(rec, dict) else {}))
        if urlsplit(self.path).path == "/api/minutes" or urlsplit(self.path).path.startswith("/api/minutes/"):
            return self.minutes_write(method, rec)
        if urlsplit(self.path).path == "/api/dayrecap" and method == "PUT":  # Today recap: notification on/off and time
            return self.send(200, day_recap.put_settings(rec if isinstance(rec, dict) else {}))
        if urlsplit(self.path).path in ("/api/dailymail", "/api/dailymail/send"):  # yesterday's record mail: on/off, or put it in the inbox now
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            if urlsplit(self.path).path == "/api/dailymail" and method == "PUT":
                return self.send(200, daily_mail.put_settings(rec if isinstance(rec, dict) else {}))
            if urlsplit(self.path).path == "/api/dailymail/send" and method == "POST":
                try:
                    return self.send(200, daily_mail.send(daily_mail.preview()["day"]))
                except daily_mail.MailError as e:
                    return self.send(502, {"error": str(e)})
            return self.send(405, {"error": "method not allowed"})
        if method == "POST" and urlsplit(self.path).path == "/api/usage":
            # counts only; a test server on another port answers and keeps nothing
            return self.send(200, {"ok": usage.enabled(PORT) and usage.record(rec)})
        if method == "PUT" and urlsplit(self.path).path == "/api/studytime/settings":
            return self.send(200, {"ok": True, "settings": study_time.save(rec)})
        if method == "PUT" and urlsplit(self.path).path == "/api/tabs":
            return self.send(200, tabs.write(rec))
        if method == "PUT" and urlsplit(self.path).path == "/api/layout":
            return self.send(200, usage.change(rec, usage.enabled(PORT)))
        if urlsplit(self.path).path.startswith("/api/site/") and method in ("POST", "PUT"):
            return self.site_action(method, urlsplit(self.path).path.rsplit("/", 1)[1], rec)
        if method == "POST" and urlsplit(self.path).path == "/api/claude-usage/refresh":
            claude_usage.refresh()  # counts the local records again; nothing is sent anywhere
            return self.send(200, claude_usage.view())
        if method == "POST" and urlsplit(self.path).path == "/api/claude":
            return self.claude(rec)
        if method == "POST" and urlsplit(self.path).path in ("/api/focus/start", "/api/focus/stop",
                                                                  "/api/focus/pass", "/api/focus/passend"):
            return self.focus(urlsplit(self.path).path.rsplit("/", 1)[1], rec)
        if method == "POST" and urlsplit(self.path).path == "/api/finder":
            # Ask Desk: the page sends the list of places; Claude picks from it (desk/finder.py). Nothing is saved
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            try:
                return self.send(200, finder.handle(rec))
            except ValueError as e:
                return self.send(400, {"error": str(e)})
        if method == "POST" and urlsplit(self.path).path == "/api/wifi-login/open":
            # the person pressed Wi-Fi Login: find the Wi-Fi's sign-in page and open it in Safari. Only ever a page; nothing is pressed for them
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            return self.send(200, wifi_login.run())
        if method == "POST" and urlsplit(self.path).path in ("/api/music/fetch", "/api/music/daily", "/api/music/hide"):
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            sub = urlsplit(self.path).path.rsplit("/", 1)[1]
            if sub == "hide":
                return self.send(200, music.hide(str(rec.get("id") or "")))
            music.start(sub)
            return self.send(200, music.view())
        if method == "POST" and urlsplit(self.path).path in ("/api/nature/fetch", "/api/nature/hide"):
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            if self.path.endswith("/hide"):
                return self.send(200, nature.hide(str(rec.get("id") or "")))
            nature.start()
            return self.send(200, nature.view())
        if method == "POST" and urlsplit(self.path).path == "/api/lifebots/import":
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            lifebots.run(force=True)
            return self.send(200, lifebots.view())
        if method == "POST" and urlsplit(self.path).path in ("/api/aitatsuki/scan", "/api/aitatsuki/voice", "/api/aitatsuki/say",
                                                             "/api/aitatsuki/length", "/api/aitatsuki/remove-file",
                                                             "/api/aitatsuki/persona", "/api/aitatsuki/persona-build",
                                                             "/api/aitatsuki/chat", "/api/aitatsuki/talk",
                                                             "/api/aitatsuki/steps", "/api/aitatsuki/warm",
                                                             "/api/aitatsuki/chat-stream", "/api/aitatsuki/record", "/api/aitatsuki/engine",
                                                             "/api/aitatsuki/mind-read", "/api/aitatsuki/daily-make",
                                                             "/api/aitatsuki/daily-settings"):
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            sub = urlsplit(self.path).path.rsplit("/", 1)[1]
            if sub == "scan":
                aitatsuki.start_scan()
                return self.send(200, aitatsuki.view())
            if sub == "voice":
                return self.send(*aitatsuki.use(rec.get("id"), rec.get("lang")))
            if sub == "record":  # "Record my voice": the mic recording (desk/voice.py) becomes the reference voice
                return self.send(*aitatsuki.use_recording(rec.get("id")))
            if sub == "length":
                return self.send(*aitatsuki.set_length(rec.get("length")))
            if sub == "persona":
                return self.send(*aitatsuki_persona.save(rec))
            if sub == "steps":
                return self.send(*aitatsuki.set_steps(rec.get("steps")))
            if sub == "engine":  # OmniVoice copying one clip, or the voice trained on his speech (GPT-SoVITS)
                return self.send(*aitatsuki.set_engine(rec.get("engine")))
            if sub == "warm":
                aitatsuki.warm()
                return self.send(200, {"ok": True})
            if sub == "chat":
                return self.send(*aitatsuki_talk.talk(rec.get("text"), rec.get("history")))
            if sub == "chat-stream":  # one JSON line per finished sentence, so the voice starts before Claude is done
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                try:
                    for ev in aitatsuki_talk.talk_stream(rec.get("text"), rec.get("history")):
                        self.wfile.write((json.dumps(ev, ensure_ascii=False) + "\n").encode("utf-8"))
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    pass
                return
            if sub == "talk":
                return self.send(*aitatsuki_talk.set_settings(rec))
            if sub == "daily-make":  # make today's talk now (put in Drive; the mail still comes at 20:30)
                return self.send(*aitatsuki_daily.start_now())
            if sub == "daily-settings":
                return self.send(*aitatsuki_daily.put_settings(rec))
            if sub == "mind-read":  # read all unread words now, then write the mind note again
                aitatsuki_mind.start(max_parts=50)
                return self.send(200, aitatsuki_mind.view())
            if sub == "persona-build":
                aitatsuki_persona.start()
                return self.send(200, aitatsuki_persona.view())
            if sub == "remove-file":
                return self.send(*aitatsuki.remove_file(rec.get("id")))
            code, out = aitatsuki.say(rec.get("text"), rec.get("lang"))
            return self.send(code, out, "audio/mp4") if code == 200 else self.send(code, out)
        gp = re.match(r"^/api/gallery/(publish|[0-9a-f]{12})$", urlsplit(self.path).path)
        if gp:  # his photo record: swipe each photo in or out, a memo, then publish (desk/blog_gallery.py)
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            if gp.group(1) == "publish" and method == "POST":
                return self.send(*gallery().desk_publish())
            if method == "PUT":
                return self.send(*gallery().desk_put(gp.group(1), rec))
            return self.send(405, {"error": "method"})
        rp = re.match(r"^/api/reel(?:/([A-Za-z0-9_-]{1,40})(?:/(run|open))?)?$", urlsplit(self.path).path)
        if rp:  # Reel Kit (tafer → Edit): make a reel, fix its captions, run one step at a time
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            rid, act = rp.group(1), rp.group(2)
            if not rid and method == "POST":
                return self.send(*reel_desk.create(rec))
            if rid and act == "run" and method == "POST":
                return self.send(*reel_desk.run(rid, rec))
            if rid and act == "open" and method == "POST":
                return self.send(*reel_desk.open_folder(rid))
            if rid and not act and method == "PUT":
                return self.send(*reel_desk.put(rid, rec))
            return self.send(405, {"error": "not allowed"})
        if method == "POST" and urlsplit(self.path).path == "/api/poststats/refresh":
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            threading.Thread(target=poststats.run, daemon=True).start()  # a minute or two; the page asks again
            return self.send(200, {"started": True})
        if method == "POST" and urlsplit(self.path).path == "/api/netspeed/run":
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            netspeed.start()
            return self.send(200, netspeed.view())
        if method == "POST" and re.match(r"^/api/transcribe/[0-9a-f]{32}/copy$", urlsplit(self.path).path):
            return self.send(*transcribe_desk.copy(urlsplit(self.path).path.split("/")[3]))
        if method == "POST" and urlsplit(self.path).path == "/api/transcribe/start":
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            transcribe_desk.start()
            return self.send(200, transcribe_desk.view())
        if method == "POST" and urlsplit(self.path).path == "/api/transcribe/auto":
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            return self.send(*transcribe_desk.auto(rec if isinstance(rec, dict) else {}))
        if urlsplit(self.path).path.startswith("/api/campus/") and method in ("POST", "PUT"):
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            return self.send(*campus.handle(method, [x for x in urlsplit(self.path).path.split("/")[3:] if x], rec if isinstance(rec, dict) else {}))
        if urlsplit(self.path).path.startswith("/api/people/") and method in ("POST", "PUT"):
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            parts = [x for x in urlsplit(self.path).path.split("/")[3:] if x]
            if PORT != 4747 and not people.TEST:
                return self.send(400, {"error": "The test server does not touch the real People data."})
            return self.send(*people.handle(method, parts, rec if isinstance(rec, dict) else {}))
        if urlsplit(self.path).path.startswith("/api/deadlines/") and method in ("POST", "PUT"):
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            parts = [x for x in urlsplit(self.path).path.split("/")[3:] if x]
            if PORT != 4747 and not deadlines.fake() and parts != ["settings"]:
                return self.send(400, {"error": "The test server does not touch Google."})
            return self.send(*deadlines.handle(method, parts, rec if isinstance(rec, dict) else {}))
        if urlsplit(self.path).path.startswith("/api/book/") and method in ("POST", "PUT"):
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            return self.send(*book.handle(method, [x for x in urlsplit(self.path).path.split("/")[3:] if x], rec if isinstance(rec, dict) else {}))
        if urlsplit(self.path).path.startswith("/api/forms") and method in ("POST", "PUT"):
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            return self.send(*forms.handle(method, [x for x in urlsplit(self.path).path.split("/")[3:] if x], rec if isinstance(rec, dict) else {}))
        if method == "POST" and urlsplit(self.path).path == "/api/showcase/open-local":
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            return self.send(200, {"ok": showcase.open_local()})
        if method == "POST" and urlsplit(self.path).path == "/api/unimail/connect":
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            if PORT != 4747:
                return self.send(400, {"error": "The test server does not connect to Google."})
            try:
                unimail.connect()
            except unimail.MailError as e:
                return self.send(400, {"error": str(e)})
            return self.send(200, {k: v for k, v in unimail.status().items() if k != "url"})
        if method == "POST" and urlsplit(self.path).path.startswith("/api/mailclean/"):
            # same protection as claude(): Host/Origin checked, and JSON from another origin needs a preflight
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            step = urlsplit(self.path).path.rsplit("/", 1)[1]
            if step == "scan":
                gmail_clean.scan()
                return self.send(200, gmail_clean.view())
            if step == "act":
                return self.send(*gmail_clean.act(rec.get("id"), rec.get("action"), rec.get("confirm") is True))
            if step == "undo":
                return self.send(*gmail_clean.undo(rec.get("id")))
            if step == "block":
                return self.send(*gmail_clean.block(rec.get("target"), rec.get("confirm") is True))
            return self.send(404, {"error": "not found"})
        if method == "PUT" and urlsplit(self.path).path.startswith(("/api/body/", "/api/receipts/")):
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            return self.send(*lifelog_put(urlsplit(self.path).path.split("/")[2:], rec))
        if urlsplit(self.path).path.startswith("/api/igfans/"):
            # same protection as claude(): Host/Origin checked, and JSON from another origin needs a preflight
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            return self.send(*igfans.handle(method, urlsplit(self.path).path.split("/")[3:], rec))
        if urlsplit(self.path).path.startswith("/api/glance/"):
            # same protection as claude(): Host/Origin checked, and JSON from another origin needs a preflight
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            step = (method, urlsplit(self.path).path.rsplit("/", 1)[1])
            if step == ("PUT", "settings"):
                return self.send(*glance.put_settings(rec))
            if step == ("PUT", "bedtime"):
                bedtime.put_settings(rec)
                return self.send(200, glance.view())
            if step == ("POST", "pause"):
                return self.send(*glance.pause(rec))
            if step == ("POST", "setup"):  # builds the capture app once and lets macOS ask for Camera and Screen Recording
                return self.send(*glance.check("setup"))
            if step == ("POST", "check"):
                return self.send(*glance.check("status"))
            if step == ("POST", "now"):  # the person pressed "Take one now"
                return self.send(*glance.take_now())
            if step == ("POST", "forget"):
                return self.send(*glance.forget(rec))
            if step == ("POST", "bedtest"):
                return self.send(*bedtime.test())
            if step == ("POST", "enroll"):  # "Register my face": five frames, kept as numbers only
                return self.send(*glance.enroll())
            if step == ("POST", "calibrate"):  # 45 seconds: the page shows nine dots, the person clicks each one
                return self.send(*glance.calibrate_start())
            if step == ("POST", "mailtest"):  # today's mail now, marked as a test
                return self.send(*glance.mail_test())
            if step == ("POST", "record"):  # "Record 5 min now"
                return self.send(*glance.record_now())
            if step == ("POST", "rate"):
                return self.send(*glance.put_rating(rec))
            if step == ("PUT", "app"):  # Work / Not work / Either for one app or site
                return self.send(*glance.put_app(rec))
            if step[1] in ("nudge", "nudgetest", "nudgesetup", "nudgetitle"):  # Screen Nudge (desk/screen_nudge.py)
                code, _ = {"nudge": lambda: screen_nudge.put_settings(rec), "nudgetest": screen_nudge.demo,
                           "nudgetitle": lambda: screen_nudge.put_title(rec),
                           "nudgesetup": screen_nudge.setup}[step[1]]()
                return self.send(code, {**glance.view(), "nudge": screen_nudge.view()} if code == 200 else _)
            return self.send(404, {"error": "not found"})
        if urlsplit(self.path).path.startswith("/api/notify/"):
            # same protection as claude(): Host/Origin checked, and JSON from another origin needs a preflight
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            step = (method, urlsplit(self.path).path.rsplit("/", 1)[1])
            if step == ("PUT", "settings"):
                return self.send(*notify.put_settings(rec))
            if step == ("POST", "pause"):
                return self.send(*notify.pause(rec))
            if step == ("POST", "test"):
                return self.send(*notify.test())
            if step == ("PUT", "telegram"):  # Telegram: which kinds, sent by desk/tg_notify.py
                return self.send(*tg_notify.put_settings(rec))
            if step == ("POST", "tgtest"):
                return self.send(*tg_notify.test())
            if step == ("POST", "tgconnect"):
                return self.send(*tg_notify.connect())
            return self.send(404, {"error": "not found"})
        if method == "POST" and urlsplit(self.path).path in ("/api/startclean/reopen", "/api/startclean/dismiss"):
            # reopen only what startup_clean closed and listed itself; the page sends which ones, never a path to run
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            if urlsplit(self.path).path.endswith("/dismiss"):
                return self.send(200, startup_clean.dismiss())
            keys = rec.get("apps")
            if keys is not None and not (isinstance(keys, list) and all(isinstance(k, str) for k in keys)):
                return self.send(400, {"error": "bad request"})
            return self.send(200, startup_clean.reopen(keys))
        if method == "POST" and urlsplit(self.path).path == "/api/pc/close":
            # same protection as claude(): Host/Origin checked, and JSON from another origin needs a preflight
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            return self.send(*pc_monitor.close(rec.get("pid"), rec.get("started"), rec.get("force") is True))
        if method == "POST" and urlsplit(self.path).path == "/api/memolink/run":
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            return self.send(*memolink_run())
        if method in ("POST", "PUT") and urlsplit(self.path).path in ("/api/insights/refresh", "/api/insights/goals", "/api/insights/manual"):
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            what = urlsplit(self.path).path.rsplit("/", 1)[1]
            if what == "refresh":
                return self.send(200, insights.refresh(load_locked))
            return self.send(*(insights.put_goals(rec) if what == "goals" else insights.put_manual(rec)))
        if method == "PUT" and urlsplit(self.path).path.startswith("/api/footprint/trips/"):
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            return self.send(*footprint.put_trip(urlsplit(self.path).path.rsplit("/", 1)[1], rec))
        if method == "PUT" and urlsplit(self.path).path.startswith("/api/wise/"):
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            return self.send(*wise_settings(urlsplit(self.path).path.split("/")[3:], rec))
        if method == "POST" and urlsplit(self.path).path == "/api/wise/subs":
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            return self.send(*wise_to_subs(rec))
        parts = urlsplit(self.path).path.split("/")
        if method == "POST" and len(parts) == 5 and parts[1:3] == ["api", "followups"] and parts[4] == "answer":
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, {"error": "json only"})
            return self.send(*followup_answer(parts[3], rec))
        if method == "PUT" and len(parts) == 4 and parts[1:3] == ["api", "tools"]:
            out = set_tool_url(unquote(parts[3]), rec.get("url"))
            return self.send(200, out) if out else self.send(400, {"error": "bad tool"})
        rec.pop("id", None)
        rec.setdefault("updatedAt", int(time.time() * 1000))
        if method == "POST" and col == "memos" and doc_id is None:
            doc_id = "m" + str(int(time.time() * 1000)) + secrets.token_hex(2)
            return self.send(200, upsert(col, doc_id, rec, merge=False))
        if method == "PUT" and col in COLLECTIONS and doc_id:
            return self.send(200, upsert(col, doc_id, rec, merge=False))
        if method == "PATCH" and col == "memos" and doc_id:
            out = upsert(col, doc_id, rec, merge=True)
            return self.send(200, out) if out else self.send(404, {"error": "no such memo"})
        self.send(405, {"error": "method not allowed"})

    def translate_write(self, method, path, rec):
        """Translate (desk/translate.py). Only the text being translated leaves this Mac; the keys stay in the keychain."""
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self.send(415, {"error": "json only"})
        if method == "POST" and path == "/api/translate":
            return self.send(*translate.handle_translate(rec))
        if method == "POST" and path == "/api/translate/enrich":  # lemma, examples, the other languages, the concept (Claude)
            return self.send(*translate.handle_enrich(rec))
        if method == "POST" and path == "/api/translate/cards":  # Add to Anki / Not now
            code, out = translate.handle_cards(rec)
            anki.kick()
            return self.send(code, out)
        if method == "PUT" and path == "/api/translate/settings":
            return self.send(*translate.put_settings(rec))
        if method == "POST" and path in ("/api/concepts/merge", "/api/concepts/split"):
            return self.send(*translate.handle_concepts(path.rsplit("/", 1)[1], rec))
        return self.send(404, {"error": "not found"})

    def wise_export(self):
        """A file the person asked for. Made fresh and not kept here."""
        q = parse_qs(urlsplit(self.path).query)
        try:
            data, ctype, name = wise_report.export((q.get("format") or ["csv"])[0], (q.get("kind") or ["report"])[0], **wise_query(self.path))
        except ValueError:
            return self.send(400, {"error": "bad export"})
        if data is None:
            return self.send(503, "Could not create the PDF. Run xcode-select --install, then try again.", "text/plain; charset=utf-8")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Disposition", f'attachment; filename="{name}"')
        self.end_headers()
        self.wfile.write(data)

    def words_write(self, path):
        """Words (desk/words.py): take a word off the public pages, or start / run publishing. JSON only."""
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self.send(415, {"error": "json only"})
        try:
            rec = self.body()
        except (ValueError, json.JSONDecodeError):
            return self.send(400, {"error": "bad json"})
        if path == "/api/words/hide":
            return self.send(*words.set_hidden(rec))
        lang = str(rec.get("lang") or "")[:12]
        if lang and "on" in rec and not words.set_lang(lang, bool(rec["on"])):
            return self.send(400, {"error": "lang"})
        st = words.publish(words.book_from(load_locked), only=lang or None)
        return self.send(200, {"error": st.get("error", ""), "langs": words.preview(words.book_from(load_locked))})

    def routine_open(self):
        """Open the Routine app in the default browser (2026-11-29). Inside the Desk window the Routine page froze,
        so the Desk asks this server to `open` it, the same way routine_alarm.py does. JSON only."""
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self.send(415, {"error": "json only"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except ValueError:
            return self.send(400, {"error": "bad json"})
        when, mode = str(body.get("when") or ""), "alarm" if body.get("mode") == "alarm" else "start"
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", when):
            return self.send(400, {"error": "unknown routine"})
        if sys.platform != "darwin":
            return self.send(501, {"error": "macOS only"})
        subprocess.run(["/usr/bin/open", f"http://localhost:{PORT}/routine/#{mode}/{when}"], capture_output=True, timeout=10)
        return self.send(200, {"ok": True})

    def floatcards_write(self, method, step):
        """Floating words (desk/floatcards.py). JSON only, like every write here."""
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self.send(415, {"error": "json only"})
        try:
            rec = self.body()
        except (ValueError, json.JSONDecodeError):
            return self.send(400, {"error": "bad json"})
        if method == "PUT" and step == ["settings"]:
            return self.send(200, floatcards.put_settings(rec))
        if method == "POST" and len(step) == 2 and step[1] in ("ok", "known", "skip", "new", "seen", "mostly", "know"):
            return self.send(*floatcards.act(unquote(step[0]), step[1], str(rec.get("surface") or "")))
        return self.send(404, {"error": "not found"})

    def anki_post(self, path):
        """Anki (desk/anki.py): bring Anki to the front, or send what waits now. JSON only, like every write here."""
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self.send(415, {"error": "json only"})
        if path == "/api/anki/open":
            return self.send(*anki.open_anki())
        try:
            out = anki.round_(cards.Store(load_locked, upsert))
        except anki.Closed:
            return self.send(503, {"error": "Anki is not open"})
        return self.send(200, out)

    def reader_write(self, method, step):
        """Desk Reader and flashcards (desk/reader.py, desk/cards.py). JSON only, so another origin would need a preflight.
        A book's text goes nowhere but `say`, except a chapter Tatsuki asks to see side by side (reader_parallel); one word and its sentence go to Claude for the meaning."""
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self.send(415, {"error": "json only"})
        try:
            rec = self.body()
        except (ValueError, json.JSONDecodeError):
            return self.send(400, {"error": "bad json"})
        if step[0] == "reader":
            if method == "POST" and step[1:] == ["books"]:
                return self.send(*reader.add_text(rec.get("text"), rec.get("title") or "", rec.get("author") or "", rec.get("lang") or ""))
            if method == "POST" and len(step) == 4 and step[1] == "books" and step[3] == "area":  # a boxed area read by Vision (Mac only)
                try:
                    page = int(rec.get("page"))
                except (TypeError, ValueError):
                    return self.send(400, {"error": "Which page?"})
                lang = str(rec.get("lang") or "")[:8]
                return self.send(*reader_pages.read_area(step[2], page, rec.get("rect") or [], lang))
            if method == "POST" and step[1:] == ["search"]:  # look a word up yourself: only the typed words go to Claude
                return self.send(*reader_search.search(rec))
            if method == "PUT" and len(step) == 4 and step[1] == "books" and step[3] == "done":  # a page (or chapter) marked done
                return self.send(*reader.set_done(step[2], rec))
            if method == "POST" and len(step) == 4 and step[1] == "books" and step[3] == "audio":  # put Drive audio on the book
                return self.send(*reader_audio.attach(step[2], rec))
            if method == "PUT" and len(step) == 4 and step[1] == "books" and step[3] == "audio":
                return self.send(*reader_audio.settings(step[2], rec))
            if method == "PUT" and len(step) == 4 and step[1] == "books" and step[3] == "pos":
                return self.send(*reader.set_pos(step[2], rec))
            if method == "PUT" and len(step) == 3 and step[1] == "books":
                code, out = reader.edit(step[2], rec)
                if code == 200 and "lang" in rec:
                    out["moved"] = book_relang(step[2], out.get("lang"))
                return self.send(code, out)
            if method == "POST" and len(step) == 5 and step[1] == "books" and step[3] == "parallel" and step[4].isdigit():
                return self.send(*reader_parallel.start(step[2], int(step[4]), again=bool(rec.get("again"))))
            if method == "POST" and len(step) == 4 and step[1] == "books" and step[3] == "export":  # the PDF with its notes, as a copy
                return self.send(*reader_pages.export(step[2], load_locked("readmarks")))
            if method == "POST" and len(step) == 4 and step[1] == "books" and step[3] == "remove":
                return self.send(*reader.remove(step[2]))
            if method == "PUT" and step[1:] == ["rb", "page"]:  # a Rhizome Box page written from the Reader's side panel
                return self.send(*reader_notes.save(rec))
            if method == "POST" and len(step) == 4 and step[1] == "books" and step[3] == "rbpage":
                return self.send(*reader_notes.set_book_page(step[2], rec.get("title")))
            if method == "POST" and step[1:] == ["drive", "import"]:  # a file from Google Drive becomes a book (once)
                return self.send(*reader_drive.take(rec.get("id")))
            if method == "POST" and step[1:] == ["drive", "connect"]:
                return self.send(*reader_drive.connect())
            if method == "POST" and step[1:] == ["speak"]:
                code, out = reader.speak(rec)
                kind = "audio/mpeg" if code == 200 and (out[:3] == b"ID3" or out[:1] == b"\xff") else "audio/mp4"  # Google sends MP3, say makes m4a
                return self.send(code, out, kind) if code == 200 else self.send(code, out)
            return self.send(404, {"error": "not found"})
        store = cards.Store(load_locked, upsert)
        if method == "POST" and step[1:] == ["add"]:
            code, out = cards.add(store, rec)
            anki.kick()  # on to Anki within seconds when it is open
            return self.send(code, out)
        if method == "POST" and step[1:] == ["lookup"]:
            try:
                term, lang = str(rec.get("term") or "")[:cards.TERM_MAX], str(rec.get("lang") or "en")[:8]
                info = cards.lookup(term, lang, str(rec.get("context") or "")[:cards.CONTEXT_MAX])
                if rec.get("log", True):
                    words.reader_lookup(upsert, term, lang, info)  # the Words page counts the Reader's words too
                return self.send(200, info)
            except cards.Unavailable as e:
                return self.send(503, {"error": str(e)})
        if method == "POST" and step[1:] == ["enrich"]:
            return self.send(*cards.enrich_one(store, str(rec.get("id") or "")))
        if method == "POST" and step[1:] == ["suggest"]:
            return self.send(*cards.suggest(store, rec))
        if method == "POST" and step[1:] == ["image"]:  # Next / Off / On for a card's photo; Anki follows on its next round
            code, out = card_media.act(store, rec)
            anki.kick()
            return self.send(code, out)
        return self.send(404, {"error": "not found"})

    def focus(self, action, rec):
        # same protection as claude(): Host/Origin checked, and JSON from another origin needs a preflight
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self.send(415, {"error": "json only"})
        # pass: the Mac password typed 3 times only passes through to FocusBlock (PAM check); never saved or logged
        keys = {"start": ("end", "apps", "web"), "stop": ("passwords",),
                "pass": ("passwords",), "passend": ()}[action]
        body = {k: rec.get(k) for k in keys}
        if action == "stop":
            body["scope"] = "focus"  # schedules with their own lists (night SNS, Brave) keep running
        code, out = focus_call("/api/" + action, body)
        if code != 200:
            return self.send(code, out)
        return self.send(*focus_state())

    def claude(self, rec):
        # a page on another site cannot get here: allowed() checks Host/Origin, and a JSON body
        # from another origin needs a CORS preflight this server never answers
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self.send(415, {"error": "json only"})
        cmd, arg = rec.get("cmd"), rec.get("arg") or ""
        if cmd not in CLAUDE_CMDS or not isinstance(arg, str) or len(arg) > CLAUDE_ARG_MAX:
            return self.send(400, {"error": "unknown command"})
        if sys.platform != "darwin":
            return self.send(501, {"error": "mac only"})
        try:
            open_claude(cmd, arg)
        except (OSError, subprocess.SubprocessError):
            return self.send(500, {"error": "could not open Terminal"})
        return self.send(200, {"ok": True})

    def minutes_write(self, method, rec):
        # JSON only, like the other writes; the answers carry no text of a minute, only its id and the errors
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self.send(415, {"error": "json only"})
        p = urlsplit(self.path).path.split("/")[2:]  # [minutes] or [minutes, <id>] or [minutes, <id>, <action>]
        try:
            if p == ["minutes"] and method == "POST":
                return self.send(200, minutes.create(rec))
            if p == ["minutes", "mail"] and method == "PUT":  # the mail to the owner: on/off
                return self.send(200, minutes_mail.put_settings(rec if isinstance(rec, dict) else {}))
            extra = minutes_insight.handle(method, p, rec)  # labels, "not this meeting", "didn't happen", the review
            if extra:
                return self.send(*extra)
            if len(p) == 2 and method == "PUT":
                return self.send(200, minutes.put(p[1], rec))
            if len(p) == 3 and method == "POST" and p[2] == "remove":
                if not minutes_share.forget(p[1]):  # its Google Doc goes to the trash first, so the public link stops working
                    return self.send(502, {"error": "Couldn't take down its Google Doc. Check the internet connection and try again"})
                return self.send(200, minutes.remove(p[1]))
            if len(p) == 3 and method == "POST" and p[2] == "calendar":
                return self.send(200, minutes.write_calendar(p[1]))
            if len(p) == 3 and method == "POST" and p[2] in ("gdoc", "people", "thanks", "thanks-text", "selfmail"):  # share: Google Doc, addresses, Gmail draft
                return self.send(*minutes_share.handle(p[1], p[2], rec if isinstance(rec, dict) else {}))
            if len(p) == 3 and method == "POST" and p[2] == "make":  # a note from Transcribe: ask it for minutes (Claude, once)
                return self.send(200, minutes.make_from_notes(p[1]))
            return self.send(405, {"error": "method not allowed"})
        except minutes.MinutesError as e:
            return self.send(404 if str(e) == "Not found" else 400, {"error": str(e)})

    def accounts_write(self, method, rec):
        # the same guard as bank_write: JSON only, so another origin needs a preflight. Errors carry no value.
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self.send(415, {"error": "json only"})
        p = urlsplit(self.path).path.split("/")[3:]  # <id> or <id>/remove
        acct = unquote(p[0]) if p else ""
        try:
            if method == "PUT" and len(p) == 1:
                return self.send(200, accounts.put(acct, rec))
            if method == "POST" and len(p) == 2 and p[1] == "remove":
                return self.send(200, accounts.view()) if accounts.remove(acct) else self.send(404, {"error": "not found"})
            return self.send(404, {"error": "not found"})
        except ValueError as e:
            return self.send(400, {"error": str(e)})
        except accounts.AccountsError:
            return self.send(500, {"error": "storage"})

    def bank_write(self, method, rec):
        # same protection as claude(): Host/Origin checked, and JSON from another origin needs a preflight.
        # The answers and errors carry no value; only reveal returns a whole number.
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self.send(415, {"error": "json only"})
        p = urlsplit(self.path).path.split("/")[3:]  # <id> or <id>/<action>
        acct = unquote(p[0]) if p else ""
        action = p[1] if len(p) == 2 else None
        try:
            if method == "PUT" and len(p) == 1:
                return self.send(200, bank.put(acct, rec))
            if method != "POST" or not action:
                return self.send(404, {"error": "not found"})
            if action == "reveal":
                r = bank.reveal(acct)
                return self.send(200, r) if r else self.send(404, {"error": "not found"})
            if action == "copy":
                ok = bank.copy(acct, rec.get("what") if isinstance(rec.get("what"), str) else "")
                return self.send(200, {"ok": True}) if ok else self.send(404, {"error": "not found"})
            if action == "remove":
                return self.send(200, bank.view()) if bank.remove(acct) else self.send(404, {"error": "not found"})
            return self.send(404, {"error": "not found"})
        except ValueError as e:
            return self.send(400, {"error": str(e)})
        except bank.BankError:
            return self.send(500, {"error": "storage"})

    def site_action(self, method, what, rec):
        # tany.im analytics: pull now, Search Console, the SEO check, UTM links and the Clarity id
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self.send(415, {"error": "json only"})
        if method == "POST" and what == "refresh":
            site_sync.pull()
            return self.send(200, {"ok": True})
        if method == "POST" and what == "gsc":
            site_sync.gsc_pull()
            return self.send(200, {"ok": True})
        if method == "POST" and what == "gsc-connect":
            threading.Thread(target=site_sync.gsc_auth, daemon=True).start()  # opens Google's page in the default browser
            return self.send(200, {"ok": True})
        if method == "POST" and what == "audit":
            return self.send(200, site_sync.audit())
        if method == "POST" and what == "utm":
            if not str(rec.get("source") or "").strip():
                return self.send(400, {"error": "source"})
            return self.send(200, {"url": site_sync.utm(str(rec.get("source")), str(rec.get("medium") or ""), str(rec.get("campaign") or ""), str(rec.get("content") or ""), str(rec.get("path") or "/"))})
        if method == "PUT" and what == "settings":
            cid = str(rec.get("clarity") or "").strip()
            if cid and not re.fullmatch(r"[a-z0-9]{6,16}", cid):
                return self.send(400, {"error": "clarity id"})
            s = site_sync.settings()
            s["clarity"] = cid
            site_sync._save(site_sync.SETTINGS, s)
            return self.send(200, s)
        return self.send(404, {"error": "not found"})

    def do_POST(self):
        self.write("POST")

    def do_PUT(self):
        self.write("PUT")

    def do_PATCH(self):
        self.write("PATCH")


if __name__ == "__main__":
    os.makedirs(DATA, exist_ok=True)
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Tatsuki's Desk: http://localhost:{PORT}", flush=True)
    threading.Thread(target=lifemap_ticks, daemon=True).start()
    threading.Thread(target=pc_monitor.watch, daemon=True).start()
    secretary.bind(load, save, LOCK)  # the secretary adds tasks under the same lock
    if PORT == 4747 or os.environ.get("SECRETARY_DIR"):  # AI Secretary: may it call now, every minute (a test server only with its own folder)
        threading.Thread(target=secretary.watch, daemon=True).start()
    translate.bind(load, save, LOCK)  # lookups, concepts and cards are ordinary collections written under the same lock
    if PORT != 4747 and os.environ.get("ANKI_URL"):  # a test server sends to a fake AnkiConnect only (desk/tests/fake_ankiconnect.py)
        threading.Thread(target=anki.watch, args=(cards.Store(load_locked, upsert),), daemon=True).start()
    if PORT == 4747 or os.environ.get("REFLECT_DIR"):  # Reflections: what ran late, every 10 minutes (a test server only with its own folder)
        threading.Thread(target=reflect.watch, args=(load, save, LOCK), daemon=True).start()
    if PORT == 4747 or teamboard.FAKE or os.environ.get("BOARD_DIR"):
        teamboard.watch()  # Team Board: two workers wait for a request
    if PORT == 4747:  # a test server on another port shows nothing
        try:
            # 2026-11-29: once.py gained "2026-11-29-habits" (Claude-command habit out; sleep, steps and spending habits in)
            print("once:", once.run(load, save, LOCK), flush=True)  # one-time data changes (desk/once.py; a new step needs this file to change so pull.sh restarts the server)
        except Exception as e:  # never stop the server for it
            print("once failed:", e, flush=True)
        threading.Thread(target=notify.watch, daemon=True).start()
        threading.Thread(target=day_recap.watch, daemon=True).start()  # Today recap: 20:30, once a day, silent
        threading.Thread(target=campus.watch, daemon=True).start()  # Campus Letter: the welcome and day-2 letters on tany.im stay current
        threading.Thread(target=tz_follow.watch, daemon=True).start()
        threading.Thread(target=study_notify.watch, daemon=True).start()  # Study Focus: a notification at each break and focus
        threading.Thread(target=music.watch, daemon=True).start()  # Study Focus: one song of the day from the next country
        threading.Thread(target=ideaears.watch, daemon=True).start()  # Idea Ears: the 💡 hour, meetings' words, research and mocks, notifications
        threading.Thread(target=team.watch, daemon=True).start()  # Agents: the watchman every hour, a brief before a client meeting
        threading.Thread(target=learnvid.watch, daemon=True).start()  # Learn videos: summaries cut off by a restart, or waiting while Gemini was busy
        threading.Thread(target=blog_admin.blog_note.watch, daemon=True).start()  # note: the trailer of each new blog post, published by Desk (desk/blog_note.py)
        threading.Thread(target=blog_admin.watch, daemon=True).start()  # Tany Blog: queued posts from tany.im/blog/admin, translated and published at their slot
        threading.Thread(target=lambda: gallery().watch(), daemon=True).start()  # Photo Picker: a task when photos wait for his swipe
        threading.Thread(target=bedtime.watch, daemon=True).start()  # after 21:30, while the Mac is in use: time for bed
        threading.Thread(target=screen_nudge.watch, daemon=True).start()  # Screen Nudge: its rules every minute (the app itself runs under launchd)
        threading.Thread(target=glance.watch, daemon=True).start()  # camera + screen every 15 minutes, once turned on in the Desk
        threading.Thread(target=checkin.watch, args=(load, save, LOCK), daemon=True).start()  # in-progress timers: ask every 10 minutes
        threading.Thread(target=tg_notify.watch, daemon=True).start()  # tasks and events to Telegram
        threading.Thread(target=gcal_ics.watch, args=(calendar_from_ical, calendar_range_from_ical), daemon=True).start()  # Calendar view: Google's secret iCal every 5 minutes
        threading.Thread(target=event_alarm.watch, daemon=True).start()  # alarm 3 minutes before each calendar event
        threading.Thread(target=instagram_dm.watch, daemon=True).start()  # Instagram DMs to Replies, every 5 minutes
        threading.Thread(target=igfans.watch, daemon=True).start()  # Followers: comments, tags and messages once a day, profile checks the owner asked for
        threading.Thread(target=posts.watch, daemon=True).start()  # Post Studio: company-site news scheduled for later
        threading.Thread(target=routine_alarm.watch, daemon=True).start()  # routine start alarm (quiet 22:00-07:00)
        threading.Thread(target=minutes.watch, daemon=True).start()  # 議事録: a minute for each ready recording, every minute
        threading.Thread(target=minutes_insight.watch, daemon=True).start()  # their labels, calendar events and reviews, every minute
        threading.Thread(target=minutes_share.watch, daemon=True).start()  # every minute gets its Google Doc (anyone with the link can view), kept in step with the text
        threading.Thread(target=routine_sync.watch, daemon=True).start()  # routines <-> the Routine app on the phone
        threading.Thread(target=cards_sync.watch, daemon=True).start()  # flashcards <-> the Cards app on the phone
        threading.Thread(target=cards.watch, args=(cards.Store(load_locked, upsert),), daemon=True).start()  # fills missing meanings every 30 minutes
        threading.Thread(target=anki.watch, args=(cards.Store(load_locked, upsert),), daemon=True).start()  # words -> Anki, every minute
        threading.Thread(target=card_media.watch, args=(cards.Store(load_locked, upsert),), daemon=True).start()  # photos for cards, every 2 minutes
        threading.Thread(target=floatcards.fill_watch, args=(lambda: load_locked("cards"),), daemon=True).start()  # IPA + Japanese for floating words
        threading.Thread(target=words.watch, args=(load_locked,), daemon=True).start()  # Anki's learned words, Rhizome Box word pages
        threading.Thread(target=langbook.watch, args=(load_locked,), daemon=True).start()  # language notebook -> Rhizome Box, once a night after 4:10  # Anki's learned words, Rhizome Box word pages
        try:
            lifelog.ensure_log_habits()  # "Log sleep" / "Log meals": tick themselves when a record arrives
        except Exception as e:
            print("log habits:", e, file=sys.stderr)
        threading.Thread(target=lifebots.watch, daemon=True).start()  # Morning Log Bots: the spreadsheet's rows once a day after 5:00, the Mac's time zone to the bots
        threading.Thread(target=aitatsuki_daily.watch, daemon=True).start()  # AI Tatsuki's evening talk: made at 19:00, mailed at 20:30
        threading.Thread(target=aitatsuki_mind.watch, daemon=True).start()  # AI Tatsuki's mind notes: new words he typed, a little at a time
        threading.Thread(target=ainote.watch, daemon=True).start()  # AI notebook: last day's Claude conversations -> Rhizome Box's AI project, once a night after 3:30
        threading.Thread(target=insights.watch, args=(load_locked,), daemon=True).start()  # Insights: follower counts and the day's numbers once a day after 5:00
        threading.Thread(target=daily_mail.watch, daemon=True).start()  # yesterday's record mail: once the morning answers and Wise are in, at noon at the latest
        threading.Thread(target=mail_replied.watch, daemon=True).start()  # Replies: a mail you answered in Gmail closes by itself, every 10 minutes
        threading.Thread(target=news_sync.watch, daemon=True).start()  # Sift Daily's "Make it a task" -> Desk tasks, every 5 minutes
        threading.Thread(target=rhizomebox_backup.watch, daemon=True).start()  # a daily copy of Rhizome Box (all pages and pictures)
        threading.Thread(target=transcribe_desk.watch, daemon=True).start()  # the transcriber on 8791, kept running
        threading.Thread(target=claude_usage.watch, daemon=True).start()  # Claude usage counted again every 5 minutes
        threading.Thread(target=site_sync.watch, daemon=True).start()  # tany.im analytics pulled every 15 minutes
        threading.Thread(target=rakuten_room.watch, daemon=True).start()  # Rakuten ROOM: likes per post and followers, once a day after 5:00
        threading.Thread(target=poststats.watch, daemon=True).start()  # Post Stats: once a night after 3:30
        threading.Thread(target=people.watch, daemon=True).start()  # People: the sheet's edits every 5 minutes, the sources once a month, a few titles checked online a day
        threading.Thread(target=deadlines.watch, daemon=True).start()  # Deadlines: retry what waits, notice events deleted in Google Calendar, every 30 minutes
        threading.Thread(target=book.watch, daemon=True).start()  # bookings from tany.im/book every 5 minutes (notify.py tells about new ones)
        forms.STORE.update(load=load, upsert=upsert)  # a form for yourself can write a line into the day's note
        threading.Thread(target=forms.watch, daemon=True).start()  # answers to tany.im forms pulled every 5 minutes
        threading.Thread(target=lambda: (time.sleep(600), reader_pages.sweep()), daemon=True).start()  # Reader page pictures not opened for 30 days
        threading.Thread(target=langmap.watch, daemon=True).start()  # Language Map: fetch the public data again once a month
        threading.Thread(target=translate.watch, daemon=True).start()  # Google Translate pages and 「〜とは」 searches from the web history, hourly; concepts at night
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
