#!/usr/bin/env python3
"""Tatsuki's Desk — a new Tany Blog post goes to X as a set of two (2026-12-19, Tatsuki's request).

Post 1: a short post in Tatsuki's voice that makes people want to read the article, with the cover picture and no
link (X shows link posts less). Post 2: a reply under it with the short link to the full article (go.tany.im, so
the clicks are counted). Both go through Post Studio's X connection on go.tany.im (the queue's `reply` field);
X charges each post (pay-per-use), so one article costs two posts.

Claude (Sonnet, through Claude Max) writes post 1 from the article only: no fact that is not in it, no hype words,
no other people's names, no link, no hashtags, within X's 280 (Japanese counts 2). The reply is fixed text made by
code. Before sending, code checks the length, that post 1 has no link, and that the article page answers 200.

`blog_note.watch` calls `sweep` every 30 minutes: live posts from START on that have no X set yet. Once per post
(desk/data/blog/admin/x.json). After sending, a Mac notification and Telegram with the link; a failure is told
once per reason and tried again next time. BLOG_X=0 stops it.

  python3 desk/blog_x.py preview <slug>   write post 1 and the reply, send nothing
  python3 desk/blog_x.py post <slug>      send the set now (once)
  python3 desk/blog_x.py sweep | status
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import blog  # noqa: E402
import blog_note  # noqa: E402
import claude_max  # noqa: E402  Claude calls go through Claude Code (Max), not the paid API
claude_max.install()

STATE = os.path.join(blog.DATA, "admin", "x.json")
START = "2026-12-20"  # the three posts before this were out before the X set existed
ACCOUNT_TARGET = "x"  # Post Studio's X target (desk/data/posts/targets.json)
API = "https://api.anthropic.com/v1/messages"
MODEL = "claude-sonnet-5-5"
HYPE = ("革命的", "圧倒的", "必ず", "絶対", "誰でも簡単", "するだけで", "いかがでしたか", "（出典が要る）")

SYSTEM = """あなたは三橋龍起（たつき）本人として、自分のブログ記事を X で紹介する投稿を1つだけ書く。
目的：読んだ人が「続き読みたい」と思って、リプ欄のリンクを開くこと。

声：本人のラフな話し言葉（「〜だよね」「〜じゃん」「マジ」「めちゃくちゃ」「普通に」）。一人称は記事に合わせる（俺／僕）。
毒・暗いところ・強い言葉は消さない。です・ます にしない。AI っぽい整った文にしない。

書き方：
- 1行目でつかむ。記事の中のいちばん意外な事実・数字・本音を使う（例：値段、失敗、矛盾、言われた一言）。
- 2〜4行、短い行で中身をちょっと見せる。全部は言わない。答えや結論は伏せて、気になる所で止める。
- 最後の行は「全文はリプに置いた」みたいに、リプ欄へ目を向ける一言（毎回同じ言い回しにしない）。
- 記事に書いてない事実・数字は絶対に足さない。盛らない。
- 他人の名前は出さない。リンク・URL・ハッシュタグは入れない。絵文字は0〜1個。
- 使わない言葉：革命的、圧倒的、必ず、絶対、誰でも簡単に、〜するだけで、いかがでしたか。
- 長さ：日本語で120字以内（X の上限）。改行は使ってよい。"""

SCHEMA = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"], "additionalProperties": False}


def _load():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save(s):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE)


def x_length(text):
    """X's weighted length: most Latin 1, Japanese and emoji 2, a link 23 (same rule as posts.x_length)."""
    n = 0
    rest = re.sub(r"https?://\S+", "\x00", text)
    n += 23 * rest.count("\x00")
    for ch in rest.replace("\x00", ""):
        c = ord(ch)
        n += 1 if (c <= 4351 or 8192 <= c <= 8205 or 8208 <= c <= 8223 or 8242 <= c <= 8247) else 2
    return n


def problem(text):
    """Why post 1 must not go out, or ''."""
    if not text.strip():
        return "empty"
    if re.search(r"https?://|www\.|\.com|tany\.im", text):
        return "post 1 has a link"
    if "#" in text or "＃" in text:
        return "post 1 has a hashtag"
    if x_length(text) > 280:
        return f"too long for X ({x_length(text)}/280)"
    for w in HYPE:
        if w in text:
            return f"has the word {w}"
    return ""


def _article(p):
    body = re.sub(r"^\[\^\d+\]:.*$", "", p.get("body") or "", flags=re.M)
    body = re.sub(r"\[\^\d+\]|!\[[^\]]*\]\([^)]*\)", "", body)
    return f"題：{p.get('title') or ''}\nリード：{p.get('lead') or ''}\n\n本文：\n{body.strip()[:9000]}"


def write(p, opener=urllib.request.urlopen):
    """Post 1 from the article. Asks once more when the first try breaks a rule."""
    msgs = [{"role": "user", "content": _article(p)}]
    last = ""
    for _ in range(2):
        body = {"model": MODEL, "max_tokens": 2000, "system": SYSTEM, "messages": msgs,
                "output_config": {"format": {"type": "json_schema", "schema": SCHEMA}}}
        req = urllib.request.Request(API, data=json.dumps(body).encode(), headers={
            "x-api-key": "max", "anthropic-version": "2023-06-01", "content-type": "application/json"})
        with opener(req, timeout=180) as r:
            res = json.load(r)
        raw = "".join(b.get("text", "") for b in res.get("content", []) if b.get("type") == "text")
        try:
            text = (json.loads(raw).get("text") or "").strip()
        except ValueError:
            text = raw.strip()
        why = problem(text)
        if not why:
            return text
        last = why
        msgs += [{"role": "assistant", "content": raw}, {"role": "user", "content": f"直して：{why}。ルールを守って書き直して。"}]
    raise RuntimeError(f"Claude's post broke a rule twice ({last})")


def reply_text(p, short):
    pics = len(re.findall(r"^!\[[^\]]*\]\(img/", p.get("body") or "", re.M))
    extra = f"写真{pics}枚つきで" if pics >= 3 else ""
    return f"全文はブログに{extra}書いた👇\n{short}"


def _cover(p):
    cov = (p.get("image") or "").replace("img/", "")
    path = os.path.join(blog.POSTS, p["slug"], "img", cov)
    return path if cov and os.path.exists(path) else None


def _post(slug):
    for p in blog.posts():
        if p["slug"] == slug:
            return p
    raise RuntimeError(f"{slug} is not a live post")


def _account():
    import posts
    t = posts.target(ACCOUNT_TARGET)
    if not t or not str(t.get("account") or "").startswith("x:"):
        raise RuntimeError("X is not connected in Post Studio")
    return t["account"]


def preview(slug, opener=urllib.request.urlopen):
    p = _post(slug)
    url = f"{blog.BASE}/blog/{slug}/"
    return {"text": write(p, opener), "reply": reply_text(p, url), "cover": bool(_cover(p))}


def post(slug, title="", go=None, opener=urllib.request.urlopen, live=None, mac=None, tg=None):
    """Sends the set once. Returns the link of post 1, or None (reason in x.json, told once per reason)."""
    if os.environ.get("BLOG_X", "1") == "0":
        return None
    rec = _load().get(slug) or {}
    if rec.get("link"):
        return rec["link"]
    if go is None:
        import golinks as go
    url = f"{blog.BASE}/blog/{slug}/"
    try:
        p = _post(slug)
        title = title or p.get("title") or slug
        if not (live or blog_note._live)(url):
            raise RuntimeError("the blog page does not answer yet")
        text = rec.get("text") or write(p, opener)
        why = problem(text)
        if why:
            raise RuntimeError(why)
        s = _load()
        s.setdefault(slug, {})["text"] = text  # the same words if it has to be tried again
        _save(s)
        try:
            short = go.shorten(url, "x", "blog", slug)
        except RuntimeError:
            short = url
        cov = _cover(p)
        media = [go.upload(cov)] if cov else []
        q = go.queue_add({"account": _account(), "kind": "post", "text": text, "reply": reply_text(p, short),
                          "media": media, "at": int(time.time() * 1000), "post": f"blog-{slug}"[:40], "target": ACCOUNT_TARGET})
        row = next((i for i in go.queue_list() if i.get("id") == q["id"]), {})
        if not row.get("reply"):
            go.queue_do(q["id"], "cancel")  # an older go.tany.im would post 1 without the reply: never send half
            raise RuntimeError("go.tany.im does not keep the reply yet (deploy golinks first)")
        r = go.queue_do(q["id"], "now")
        if r.get("error") or not r.get("link"):
            raise RuntimeError(r.get("error") or "X did not say where the post is")
    except Exception as e:  # noqa: BLE001 - the blog and note go on whatever X does
        reason = str(e)[:300]
        s = _load()
        r0 = s.setdefault(slug, {})
        first = r0.get("error") != reason
        r0["error"] = reason
        _save(s)
        if first:
            blog_note._tell(f"X に「{title}」を出せませんでした（{reason}）。次の見回りでもう一度やります。", mac, tg)
        print(f"blog_x: {slug}: {reason}", flush=True)
        return None
    s = _load()
    r0 = s.setdefault(slug, {})
    r0.update(link=r["link"], replyLink=r.get("replyLink") or "", replyError=r.get("replyError") or "", at=int(time.time() * 1000))
    r0.pop("error", None)
    _save(s)
    note = "" if r.get("replyLink") else f"\n（リンクの返信は出せませんでした：{r.get('replyError') or '理由不明'}）"
    blog_note._tell(f"X に投稿しました：「{title}」\n{r['link']}{note}", mac, tg)
    return r["link"]


def pending():
    s = _load()
    return [p for p in blog.posts() if str(p.get("date", "")) >= START and not (s.get(p["slug"]) or {}).get("link")]


def sweep(**kw):
    return {p["slug"]: post(p["slug"], p.get("title") or "", **kw) for p in pending()}


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["preview"] and len(a) == 2:
        print(json.dumps(preview(a[1]), ensure_ascii=False, indent=1))
    elif a[:1] == ["post"] and len(a) == 2:
        print(post(a[1]))
    elif a[:1] == ["sweep"]:
        print(json.dumps(sweep(), ensure_ascii=False, indent=1))
    elif a[:1] == ["status"]:
        print(json.dumps(_load(), ensure_ascii=False, indent=1))
    else:
        print(__doc__)
        sys.exit(1)
