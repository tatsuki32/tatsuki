"""AI notebook (2026-12-03): every Claude Code conversation becomes one article in Rhizome Box's AI project.
Requirements: https://claude.ai/artifact/TdUkUHm3i26X6TKWbeZpQ2

What it reads (on this Mac only): ~/.claude/projects/*/*.jsonl, one file per conversation (the file name is its id).
  - Left out: scheduled tasks (their first message is <scheduled-task ...>), side agents, conversations with fewer
    than 2 messages from Tatsuki, and ones touched in the last 2 hours (they may still be going on).
  - Sent to Claude (Sonnet 5.5): Tatsuki's messages, Claude's replies (text only, never tool output), the files
    changed and the first line of each commit; 30,000 characters at most. Lines that look like keys or passwords
    are dropped; mail addresses and phone numbers are blanked (aitatsuki_mind.scrub).
What it writes (Rhizome Box, project "ai", the owner's only and always private):
  - one article a conversation, in the house style: "だ" (never "である"), Japanese native words and old words with
    today's words in brackets, conclusion first (Amazon's way). The last lines hold `claude --resume <id>`.
  - pages the Desk keeps: "日録 <day>", "作った道具", "学んだこと", "まとめた資料", "AI の書庫". On the lists the
    owner's own lines above MARK stay; the Desk writes below it. An article is written once and never overwritten.
Money: a month stops at `cap` USD (settings.json, default 20); the first 30 days back have their own `backfillCap`.
Kept here (desk/data/ainote/, out of the backups): state.json = which conversations were written, the spend, the
last run. Nothing of the conversations themselves.

Runs: the server (4747 only) once a night after 3:30 (watch). By hand:
  python3 desk/ainote.py status | plan | write <id> [<id> ...] | run [n]
"""
import datetime
import glob
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
sys.path.append(os.path.dirname(os.path.abspath(__file__))) if os.path.dirname(os.path.abspath(__file__)) not in sys.path else None
import claude_max  # noqa: E402  Claude calls go through Claude Code (Max), not the paid API (2026-12-18)
claude_max.install()

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

DATA = os.environ.get("AINOTE_DIR") or os.path.join(ROOT, "data", "ainote")
PROJECTS = os.environ.get("AINOTE_PROJECTS") or os.path.expanduser("~/.claude/projects")
PROJECT = "ai"
API = "https://api.anthropic.com/v1/messages"
MODEL = "claude-sonnet-5-5"
PRICE = (2.0, 10.0)     # USD per million tokens, in / out (as aitatsuki_mind)
MAX_CHARS = 30000       # of one conversation sent to Claude
QUIET_HOURS = 2         # a conversation touched more recently may still be going on
BACK_DAYS = 30          # how far back the first run reaches
NIGHT_MAX = 80          # articles a night (the backlog takes a few nights)
RUN_AFTER = (3, 30)     # Mac time
MARK = "Desk はこの行より下を自分で書き足す。"
LISTS = {"tool": "作った道具", "learning": "学んだこと", "doc": "まとめた資料"}
LIBRARY = "AI の書庫"
DEFAULTS = {"cap": 20.0, "backfillCap": 20.0, "on": False}  # on once the Worker with projects is deployed (settings.json)

_lock = threading.Lock()
_job = {"running": False, "error": None, "step": ""}


class NoteError(Exception):
    pass


# ---------- small files ----------
def _path(name):
    return os.path.join(DATA, name)


def _read(name, default):
    try:
        with open(_path(name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(name, value):
    os.makedirs(DATA, exist_ok=True)
    tmp = _path(name) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _path(name))


def settings():
    return {**DEFAULTS, **_read("settings.json", {})}


def state():
    s = _read("state.json", {})
    s.setdefault("done", {})     # id -> {title, day, kind, tools, learned, at, usd}
    s.setdefault("spend", {})    # "YYYY-MM" -> USD (new conversations)
    s.setdefault("back", 0.0)    # USD spent on the first 30 days back
    if not s.get("since"):       # the moment this started: older conversations are the backlog
        s["since"] = int(time.time())
    return s


# ---------- reading a conversation ----------
KEY = re.compile(r"(sk-ant-|ghp_|github_pat_|xox[bp]-|AKIA|AIza)[\w-]{8,}|-----BEGIN|(password|passwd|パスワード|暗証番号)\s*[:：=は]\s*\S", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE = re.compile(r"\+?\d[\d ()-]{8,}\d")


def scrub(text):
    out = []
    for line in str(text or "").splitlines():
        if KEY.search(line):
            continue
        out.append(PHONE.sub("[phone]", EMAIL.sub("[email]", line)))
    return "\n".join(out).strip()


def _ts(s):
    try:
        return datetime.datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0


def _user_text(c):
    if isinstance(c, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
            return None
        c = " ".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    if not isinstance(c, str):
        return None
    c = re.sub(r"<system-reminder>.*?</system-reminder>", "", c, flags=re.S)
    c = re.sub(r"<pasted_content.*?</pasted_content[^>]*>", "[pasted text]", c, flags=re.S)
    return c.strip()


COMMIT = re.compile(r"git commit[^\n]*?-m\s+(?:\"\$\(cat <<'?EOF'?\n)?[\"']?([^\"'\n]{4,120})")


def read_session(path):
    """One conversation: {id, cwd, start, end, scheduled, turns:[(who, text)], files, commits} or None."""
    sid = os.path.splitext(os.path.basename(path))[0]
    out = {"id": sid, "cwd": "", "start": 0, "end": 0, "scheduled": False, "turns": [], "files": [], "commits": []}
    first = True
    try:
        f = open(path, encoding="utf-8", errors="ignore")
    except OSError:
        return None
    with f:
        for line in f:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("isSidechain"):
                continue
            t = _ts(d.get("timestamp"))
            if t:
                out["start"] = out["start"] or t
                out["end"] = max(out["end"], t)
            out["cwd"] = out["cwd"] or d.get("cwd") or ""
            msg = d.get("message") or {}
            if d.get("type") == "user" and not d.get("isMeta"):
                c = _user_text(msg.get("content"))
                if not c:
                    continue
                if first:
                    first = False
                    if c.startswith("<scheduled-task"):
                        out["scheduled"] = True
                if c.startswith("<command-message>") or c.startswith("<local-command"):
                    continue
                out["turns"].append(("me", c))
            elif d.get("type") == "assistant":
                for b in msg.get("content") or []:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "text" and b.get("text", "").strip():
                        out["turns"].append(("claude", b["text"].strip()))
                    elif b.get("type") == "tool_use":
                        inp = b.get("input") or {}
                        fp = inp.get("file_path") or inp.get("notebook_path")
                        if fp and b.get("name") in ("Edit", "Write", "MultiEdit", "NotebookEdit") and fp not in out["files"]:
                            out["files"].append(fp)
                        cmd = inp.get("command") or ""
                        for m in COMMIT.finditer(cmd):
                            if m.group(1) not in out["commits"]:
                                out["commits"].append(m.group(1).strip())
    return out


def _short(p):
    home = os.path.expanduser("~")
    return "~" + p[len(home):] if p.startswith(home) else p


def eligible(s, now=None):
    now = now or time.time()
    return (not s["scheduled"] and sum(1 for w, _ in s["turns"] if w == "me") >= 2
            and s["end"] and now - s["end"] > QUIET_HOURS * 3600)


def plan(now=None):
    """Conversations waiting for an article, newest first: [(path, session)]."""
    now = now or time.time()
    st = state()
    floor = st["since"] - BACK_DAYS * 86400
    out = []
    for path in glob.glob(os.path.join(PROJECTS, "*", "*.jsonl")):
        sid = os.path.splitext(os.path.basename(path))[0]
        if sid in st["done"]:
            continue
        try:
            if os.path.getmtime(path) < floor:
                continue
        except OSError:
            continue
        s = read_session(path)
        if s and s["end"] >= floor and eligible(s, now):
            out.append((path, s))
    out.sort(key=lambda x: -x[1]["end"])
    return out


def transcript(s):
    """What Claude reads: the turns (each cut short), the files and the commits, at most MAX_CHARS."""
    parts = []
    for who, text in s["turns"]:
        text = scrub(text)
        if not text:
            continue
        lim = 1500 if who == "me" else 800
        text = text if len(text) <= lim else text[:lim] + " …"
        parts.append(("本人: " if who == "me" else "Claude: ") + text)
    body = "\n\n".join(parts)
    if len(body) > MAX_CHARS:
        head, tail = MAX_CHARS * 2 // 5, MAX_CHARS * 3 // 5
        body = body[:head] + "\n\n[… 途中を省いた …]\n\n" + body[-tail:]
    extra = []
    if s["files"]:
        extra.append("変えたファイル: " + ", ".join(_short(f) for f in s["files"][:40]))
    if s["commits"]:
        extra.append("コミット: " + " / ".join(scrub(c) for c in s["commits"][:20]))
    return body + ("\n\n" + "\n".join(extra) if extra else "")


# ---------- writing it ----------
SYSTEM = """あなたは Tatsuki と Claude Code の1つの会話を読み、Tatsuki が後で振り返るための記事の材料を JSON で返す。

文体（必ず守る）：
- 「だ」調。「である」「であった」「であり」は使わない。
- 1文は短く。結論を先に（Amazon の文書の型）。誇張しない。詩のようにしない。
- 和語と古語を多めに使う。難しい語・古い言い方には、すぐ後に全角括弧で今の言葉を添える。例：いずれ（どれ）、言の葉（ことば）、縁（ゆかり）、ゆえよし（理由）、いにしえ（昔）、頁（ページ）。
- ただし道具の名前、ファイル名、技術の名前、数字は正確にそのまま書く。
- 大事な語（作った道具の名前、技術の名前、Tatsuki の関心の語。1つの記事で8つまで）は本文の中で [語] と角括弧で囲む。1文字の語は囲まない。
- 他人の名前、メールアドレス、電話番号、鍵、パスワードは書かない。

各項目：
- title: 何をしたかが分かる題。40字まで。[ ] や改行は入れない。
- kind: tool（道具や機能を作った・直した）/ learning（調べた・学んだ）/ doc（資料・文書・要件定義をまとめた）/ work（そのほかの作業）/ talk（話しただけ）
- conclusion: 結論を1〜2文。
- did: したことを短く、5つまで。
- made: 作った・変えたもの（道具の名前やファイル名）、6つまで。なければ空。
- learned: 学んだこと・分かったこと、4つまで。なければ空。
- left: 残り・次の一手、3つまで。なければ空。
- tools: 作った・直した道具の名前（短く）、3つまで。なければ空。
- terms: 本文で [ ] に囲んだ語の一覧。"""

SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["title", "kind", "conclusion", "did", "made", "learned", "left", "tools", "terms"],
    "properties": {
        "title": {"type": "string"}, "kind": {"type": "string", "enum": ["tool", "learning", "doc", "work", "talk"]},
        "conclusion": {"type": "string"},
        **{k: {"type": "array", "items": {"type": "string"}} for k in ("did", "made", "learned", "left", "tools", "terms")},
    },
}


def _ask(text):
    import lifelog
    key = lifelog.api_key()
    if not key:
        raise NoteError("No Anthropic API key on this Mac")
    body = {"model": MODEL, "max_tokens": 4000, "system": SYSTEM,
            "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            "messages": [{"role": "user", "content": "会話：\n\n" + text}]}
    req = urllib.request.Request(API, data=json.dumps(body).encode(), headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json", "user-agent": "tatsuki-desk"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            res = json.load(r)
    except urllib.error.HTTPError as e:
        raise NoteError(f"Claude is not available ({e.code})") from None
    except (OSError, ValueError):
        raise NoteError("Couldn't reach Claude") from None
    u = res.get("usage") or {}
    usd = ((u.get("input_tokens") or 0) * PRICE[0] + (u.get("output_tokens") or 0) * PRICE[1]) / 1e6
    if res.get("stop_reason") == "refusal":
        raise NoteError("Claude declined this conversation")
    raw = "".join(b.get("text", "") for b in res.get("content") or [] if b.get("type") == "text")
    try:
        return json.loads(raw), usd
    except ValueError:
        raise NoteError("Claude's answer could not be read") from None


DEARU = [("であった", "だった"), ("であります", "です"), ("である", "だ"), ("であり、", "で、"), ("であり", "で")]


def tidy(text):
    """One plain line in the house style: no "である", no stray brackets of the notation, nothing secret."""
    text = re.sub(r"\s+", " ", scrub(str(text or ""))).strip()
    for a, b in DEARU:
        text = text.replace(a, b)
    return text


def clean_title(t):
    t = re.sub(r"[\[\]\n#]", "", tidy(t)).strip()
    return t[:60] or "名もなき仕事（題のない作業）"


def link_known(line, titles):
    """Put [ ] around the first mention of a page that already exists in the AI project (2+ characters)."""
    for t in sorted(titles, key=len, reverse=True):
        if len(t) < 2 or ("[" + t) in line:
            continue
        parts = re.split(r"(\[[^\]]*\]|`[^`]*`)", line)
        for i, p in enumerate(parts):
            if i % 2 == 0 and t in p:
                parts[i] = p.replace(t, "[" + t + "]", 1)
                line = "".join(parts)
                break
    return line


def _day(ts):
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def article(s, a, known=()):
    """The lines of one article (Rhizome Box notation)."""
    title = a["_title"]
    day = _day(s["end"])
    t0 = datetime.datetime.fromtimestamp(s["start"] or s["end"]).strftime("%H:%M")
    t1 = datetime.datetime.fromtimestamp(s["end"]).strftime("%H:%M")
    lines = [title]

    def block(head, items):
        items = [tidy(x) for x in items if tidy(x)]
        if items:
            lines.append(f"[* {head}]")
            lines.extend(" " + link_known(x, known) for x in items)

    block("結論", [a.get("conclusion", "")])
    block("したこと", a.get("did") or [])
    block("作った・変えたもの", a.get("made") or [])
    block("学んだこと", a.get("learned") or [])
    block("残り", a.get("left") or [])
    lines.append("[* 元の会話]")
    lines.append(f" `claude --resume {s['id']}`")
    if s["cwd"]:
        lines.append(f" フォルダ `{_short(s['cwd'])}`（このフォルダで打つ）")
    lines.append(f" {day} {t0}–{t1}")
    lines.append(f"[日録 {day}] [{LIBRARY}]")
    return lines


# ---------- Rhizome Box ----------
def _rb(method, path, body=None):
    import reader_notes
    code, out = reader_notes._call(method, path, body)
    if code >= 500 and code != 503:
        raise NoteError(out.get("error") or f"Rhizome Box {code}")
    if code == 503:
        raise NoteError(out.get("error") or "Rhizome Box is not connected")
    return code, out


def rb_get(title):
    import urllib.parse
    code, out = _rb("GET", "/_/api/desk/note?" + urllib.parse.urlencode({"title": title, "project": PROJECT}))
    return out.get("page") if code == 200 else None


def rb_put(title, lines, base=None):
    body = {"title": title, "lines": lines, "project": PROJECT}
    if base is not None:
        body["baseRev"] = base
    code, out = _rb("PUT", "/_/api/desk/note", body)
    if code != 200:
        raise NoteError(f"Could not save {title} ({out.get('error') or code})")
    return out["page"]


def rb_titles():
    code, out = _rb("GET", "/_/api/desk/note/titles?project=" + PROJECT + "&all=1")
    return [t["title"] for t in out.get("titles", [])] if code == 200 else []


def free_title(title, taken):
    low = {t.lower() for t in taken}
    if title.lower() not in low:
        return title
    for n in range(2, 50):
        t = f"{title}（{n}）"
        if t.lower() not in low:
            return t
    return f"{title}（{int(time.time())}）"


def keep_mine(title, desk_lines, head):
    """A list page: the owner's lines above MARK stay; the Desk writes the lines below it."""
    old = rb_get(title)
    if old:
        cur = old.get("lines") or [title]
        above = cur[:cur.index(MARK)] if MARK in cur else cur + [""]
        new = above + [MARK] + desk_lines
        if new != cur:
            rb_put(title, new, old.get("rev"))
    else:
        rb_put(title, [title] + head + ["", MARK] + desk_lines)


def write_lists(done):
    """日録 for each day touched, the three lists and the library page, from what was written."""
    items = sorted(done.items(), key=lambda kv: kv[1].get("end", 0), reverse=True)
    days = {}
    for sid, d in items:
        days.setdefault(d["day"], []).append(d)
    return days


def refresh_pages(st, touched_days):
    done = st["done"]
    days = write_lists(done)
    for day in sorted(touched_days):
        rows = sorted(days.get(day, []), key=lambda d: d.get("end", 0))
        keep_mine(f"日録 {day}", [f" [{d['title']}]" for d in rows],
                  [f"この日、Claude と交わした仕事の目録（もくろく）だ。{len(rows)}つある。"])
    by = sorted(done.values(), key=lambda d: d.get("end", 0), reverse=True)
    tools = [f" [{t}] ← [{d['title']}]" for d in by for t in d.get("tools") or []]
    keep_mine(LISTS["tool"], tools, ["Claude と作り、また繕（つくろ）った（直した）道具の一覧だ。新しいものが上。"])
    learned = [f" {tidy(x)} ← [{d['title']}]" for d in by for x in (d.get("learned") or [])[:2]]
    keep_mine(LISTS["learning"], learned, ["Claude との仕事で知り得た（分かった）ことだ。新しいものが上。"])
    docs = [f" [{d['title']}]" for d in by if d.get("kind") == "doc"]
    keep_mine(LISTS["doc"], docs, ["Claude とまとめた資料の目録（もくろく）だ。"])
    recent = sorted(days)[::-1][:60]
    keep_mine(LIBRARY, [f" [{LISTS['tool']}]  [{LISTS['learning']}]  [{LISTS['doc']}]", "", "[* 日録]"] + [f" [日録 {d}]（{len(days[d])}）" for d in recent],
              ["Claude と重ねた（積み上げた）仕事の書庫（しょこ）だ。毎夜（毎晩）、Desk が書き足す。"])


def write_one(path, s, st, titles):
    text = transcript(s)
    if len(text) < 80:
        raise NoteError("Too little to write about")
    a, usd = _ask(text)
    a["_title"] = free_title(clean_title(a.get("title")), titles)
    lines = article(s, a, known=[t for t in titles if not t.startswith("日録 ")])
    rb_put(a["_title"], lines)
    titles.append(a["_title"])
    rec = {"title": a["_title"], "day": _day(s["end"]), "end": int(s["end"]), "kind": a.get("kind") or "work",
           "tools": [clean_title(t) for t in (a.get("tools") or [])[:3]], "learned": [tidy(x) for x in (a.get("learned") or [])[:4]],
           "at": int(time.time()), "usd": round(usd, 4)}
    st["done"][s["id"]] = rec
    if s["end"] < st["since"]:
        st["back"] = round(st["back"] + usd, 4)
    else:
        m = datetime.date.today().strftime("%Y-%m")
        st["spend"][m] = round(st["spend"].get(m, 0) + usd, 4)
    return rec


def room(st, s, cfg):
    if s["end"] < st["since"]:
        return st["back"] < cfg["backfillCap"]
    return st["spend"].get(datetime.date.today().strftime("%Y-%m"), 0) < cfg["cap"]


def run(n=NIGHT_MAX, only=None):
    """Write up to n articles (or the given ids), then the lists. Returns a short report."""
    with _lock:
        cfg = settings()
        st = state()
        todo = plan()
        if only:
            todo = [x for x in todo if x[1]["id"] in only]
        titles = rb_titles()
        wrote, days, errors = [], set(), []
        for path, s in todo:
            if len(wrote) >= n:
                break
            if not room(st, s, cfg):
                continue
            _job["step"] = f"Writing {len(wrote) + 1}"
            try:
                rec = write_one(path, s, st, titles)
            except NoteError as e:
                errors.append(f"{s['id'][:8]}: {e}")
                if "Rhizome Box" in str(e) or "API key" in str(e):
                    break
                continue
            wrote.append(rec["title"])
            days.add(rec["day"])
            _write("state.json", st)
        if days:
            refresh_pages(st, days)
        st["last"] = {"at": int(time.time()), "wrote": len(wrote), "errors": errors[:5], "left": max(0, len(todo) - len(wrote))}
        _write("state.json", st)
        return st["last"]


def status():
    st = _read("state.json", {})
    cfg = settings()
    m = datetime.date.today().strftime("%Y-%m")
    month = (st.get("spend") or {}).get(m, 0)
    return {"on": cfg["on"], "written": len(st.get("done") or {}), "last": st.get("last"), "month": round(month, 2),
            "cap": cfg["cap"], "back": round(st.get("back", 0), 2), "backfillCap": cfg["backfillCap"],
            "capped": month >= cfg["cap"], "running": _job["running"], "step": _job["step"]}


def watch():
    """Once a night after 3:30 (Mac time), 4747 only."""
    time.sleep(300)
    while True:
        try:
            st = _read("state.json", {})
            now = datetime.datetime.now()
            today = now.strftime("%Y-%m-%d")
            ran = datetime.datetime.fromtimestamp((st.get("last") or {}).get("at", 0)).strftime("%Y-%m-%d")
            if settings()["on"] and (now.hour, now.minute) >= RUN_AFTER and ran != today and not _job["running"]:
                _job.update(running=True, error=None)
                try:
                    run()
                except Exception as e:  # noqa: BLE001
                    _job["error"] = str(e)
                    print("ainote:", e, file=sys.stderr)
                finally:
                    _job.update(running=False, step="")
        except Exception as e:  # noqa: BLE001
            print("ainote watch:", e, file=sys.stderr)
        time.sleep(600)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "status":
        print(json.dumps(status(), ensure_ascii=False, indent=1))
    elif cmd == "plan":
        p = plan()
        print(f"{len(p)} conversations waiting")
        for path, s in p[:20]:
            print(_day(s["end"]), s["id"][:8], sum(1 for w, _ in s["turns"] if w == "me"), "messages", _short(s["cwd"]))
    elif cmd == "write":
        print(json.dumps(run(n=len(sys.argv) - 2, only=set(sys.argv[2:])), ensure_ascii=False, indent=1))
    elif cmd == "run":
        print(json.dumps(run(n=int(sys.argv[2]) if len(sys.argv) > 2 else NIGHT_MAX), ensure_ascii=False, indent=1))
    else:
        print(__doc__)
