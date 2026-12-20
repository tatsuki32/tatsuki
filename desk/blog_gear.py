#!/usr/bin/env python3
"""Tatsuki's Desk — the belongings list (gear) as a Tany Blog post, one volume per month.

Reads the Desk's belongings (desk/data/gear.json) and desk/data/blog/gear/links.json (brand, model, where to buy,
when bought, why, which photos may go on the web, and each month's words), and writes one draft post:
  desk/data/blog/posts/<slug>.md          the article (draft: yes until the person removes it)
  desk/data/blog/posts/<slug>/img/*        the photos (metadata stripped) and the charts (SVG)
It prints what is still missing (photo, brand, link, purchase date, reason) so the person can fill it in.

A month is frozen with `snapshot`: desk/data/blog/gear/snapshots/<YYYY-MM>.json keeps that month's belongings and
words, so rebuilding an old volume after the Desk list has changed gives the same post. A volume with --since
<YYYY-MM> starts with what changed since that month (added, let go) and the reasons.

  python3 desk/blog_gear.py snapshot <YYYY-MM>
  python3 desk/blog_gear.py build <vol> <slug> <YYYY-MM> [--since <YYYY-MM> --prev <slug>]
  python3 desk/blog_gear.py missing
  python3 desk/blog_gear.py translate <slug>   the 7 translations (Claude Sonnet), once the volume is final
                                              (draft: yes removed). Run it again after changing the Japanese post.

Rakuten links use the person's affiliate id (links.json "hgc") and tracking ID ("rtlink"): hb.afl.rakuten.co.jp/hgc/<id>/<rtlink>?pc=<url>.
A photo that is not the person's own (links.json item "img" + "credit") goes in with its own credit line.
Nothing is sent anywhere; publishing stays with `python3 desk/blog.py deploy`, run only when asked.
"""
import copy
import html
import json
import os
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
GEAR = os.path.join(DATA, "gear.json")
LINKS = os.path.join(DATA, "blog", "gear", "links.json")
SNAPS = os.path.join(DATA, "blog", "gear", "snapshots")
POSTS = os.path.join(DATA, "blog", "posts")
UPLOADS = os.path.join(DATA, "uploads")

CATS = [("bag", "かばん"), ("tech", "電子機器"), ("wear", "服・靴"), ("wash", "洗面・身だしなみ"),
        ("doc", "書類・ノート・財布"), ("med", "薬"), ("other", "その他")]
CAT_NAME = dict(CATS)
# one color per genre, the same in every chart and every volume
CAT_COLOR = {"bag": "#3b7dd8", "tech": "#d8743b", "wear": "#3ba86b", "wash": "#9a5bd0",
             "doc": "#c9a227", "med": "#d04f6a", "other": "#6b7480"}
SRC = {"spec": "公式の値", "measured": "実測（他人）", "est": "目安"}


def _sorted(items):
    return sorted(items, key=lambda i: (i.get("cat", ""), i.get("order", 0), i["id"]))


def live():
    d = json.load(open(GEAR, encoding="utf-8"))
    items = list(d.values()) if isinstance(d, dict) else d
    items = [i for i in items if isinstance(i, dict) and not i.get("deleted")]
    return _sorted(items), json.load(open(LINKS, encoding="utf-8"))


def snap_path(month):
    return os.path.join(SNAPS, month + ".json")


def load(month=None):
    """The belongings and words of a frozen month, or today's when that month is not frozen yet."""
    items, links = live()
    if month and os.path.exists(snap_path(month)):
        s = json.load(open(snap_path(month), encoding="utf-8"))
        links = dict(links, items=s["links"], photo_ok=s.get("photo_ok", []), photo_bad=s.get("photo_bad", {}),
                     months=dict(links.get("months", {}), **{month: s.get("words", {})}))
        items = _sorted(s["items"])
    return items, links


def snapshot(month):
    items, links = live()
    os.makedirs(SNAPS, exist_ok=True)
    s = {"month": month, "items": items, "links": copy.deepcopy(links["items"]),
         "photo_ok": links.get("photo_ok", []), "photo_bad": links.get("photo_bad", {}),
         "words": links.get("months", {}).get(month, {})}
    json.dump(s, open(snap_path(month), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("froze", month, len(items), "items")


RAKUTEN_UT = "eyJwYWdlIjoidXJsIiwidHlwZSI6InRleHQiLCJjb2wiOjF9"  # Rakuten's own "URL link, text" setting


def rakuten(links, url):
    """links.json "rtlink" (a tracking ID like _RTLink123) gives the exact link Rakuten's link maker writes for it,
    so the report can tell blog sales apart (desk/rakuten_aff.py)."""
    q = urllib.parse.quote(url, safe="")
    if links.get("rtlink"):
        return f"https://hb.afl.rakuten.co.jp/hgc/{links['hgc']}/{links['rtlink']}?pc={q}&link_type=text&ut={RAKUTEN_UT}"
    return f"https://hb.afl.rakuten.co.jp/hgc/{links['hgc']}/?pc={q}&m={q}"


def buy_link(i, links):
    """(label, url) for the item, or (None, None)."""
    L = links["items"].get(i["id"], {})
    if L.get("rakuten"):
        return "楽天で見る" + (f"（{L['linknote']}）" if L.get("linknote") else ""), rakuten(links, L["rakuten"])
    if L.get("rakuten_search"):
        u = "https://search.rakuten.co.jp/search/mall/" + urllib.parse.quote(L["rakuten_search"]) + "/"
        return "楽天で探す", rakuten(links, u)
    if L.get("official"):
        return f"{L.get('brand') or '公式'}の公式サイト", L["official"]
    return None, None


def yen(n):
    return f"{int(round(n)):,}円"


def grams(n):
    return f"{n/1000:.2f}kg" if n >= 1000 else f"{int(n)}g"


def short(name, n=16):
    return name if len(name) <= n else name[:n - 1] + "…"


# ---------- charts (plain SVG, no library) ----------

def bar_svg(rows, title, unit_fmt, total_label, left=130, share=True):
    """Horizontal bars: rows = [(label, value, color)], largest first, with the share of the total."""
    rows = [r for r in rows if r[1] > 0]
    tot = sum(r[1] for r in rows) or 1
    top = max(r[1] for r in rows) if rows else 1
    W, lh, right = 640, 34, 150
    H = 56 + lh * len(rows) + 16
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" font-family="Hiragino Sans, Noto Sans JP, sans-serif">',
           f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
           f'<text x="16" y="28" font-size="17" font-weight="700" fill="#1c1d21">{html.escape(title)}</text>',
           f'<text x="{W-16}" y="28" font-size="13" text-anchor="end" fill="#555">{html.escape(total_label)}</text>']
    for n, (label, v, color) in enumerate(rows):
        y = 48 + n * lh
        w = max(2, (W - left - right) * v / top)
        out.append(f'<text x="{left-10}" y="{y+19}" font-size="13" text-anchor="end" fill="#1c1d21">{html.escape(label)}</text>')
        out.append(f'<rect x="{left}" y="{y+5}" width="{w:.1f}" height="20" rx="3" fill="{color}"/>')
        out.append(f'<text x="{left+w+8:.1f}" y="{y+19}" font-size="13" fill="#1c1d21">{html.escape(unit_fmt(v))}{f" · {v*100/tot:.0f}%" if share else ""}</text>')
    out.append("</svg>")
    return "\n".join(out)


def totals(keep):
    w_by, p_by, n_by, unknown_w = {}, {}, {}, []
    for i in keep:
        c, q = i.get("cat", "other"), i.get("qty") or 1
        n_by[c] = n_by.get(c, 0) + q
        p_by[c] = p_by.get(c, 0) + (i.get("price") or 0) * q
        if i.get("grams"):
            w_by[c] = w_by.get(c, 0) + i["grams"] * q
        else:
            unknown_w.append(i)
    return w_by, p_by, n_by, unknown_w


# ---------- the post ----------

def photos(keep, links, out_dir):
    """{id: (src, credit or None)}. Own photos are copied without metadata; others stay where they are."""
    sys.path.insert(0, ROOT)
    import blog  # strip_meta: photos go out without location or camera data
    ok = set(links.get("photo_ok", []))
    pics = {}
    for i in keep:
        L = links["items"].get(i["id"], {})
        im = L.get("photo") or i.get("img") or ""   # "photo": the Desk photo of another item shows this one
        src = os.path.join(UPLOADS, im + ".jpg")
        if L.get("img"):
            pics[i["id"]] = (L["img"], L.get("credit") or "画像：販売元")
        elif i["id"] in ok and len(im) == 32 and os.path.exists(src):
            open(os.path.join(out_dir, i["id"] + ".jpg"), "wb").write(blog.strip_meta(open(src, "rb").read()))
            pics[i["id"]] = (f"img/{i['id']}.jpg", None)
    return pics


def build(vol, slug, month, since=None, prev=None):
    items, links = load(month)
    keep = [i for i in items if not i.get("gone")]
    out_dir = os.path.join(POSTS, slug, "img")
    os.makedirs(out_dir, exist_ok=True)
    pics = photos(keep, links, out_dir)
    words = links.get("months", {}).get(month, {})

    added, let_go = [], []
    if since:
        before, before_links = load(since)
        had = {i["id"] for i in before if not i.get("gone")}
        now = {i["id"] for i in keep}
        added = [i for i in keep if i["id"] not in had]
        let_go = [i for i in before if i["id"] in had and i["id"] not in now]
        gone_list = let_go
    else:
        gone_list = [i for i in items if i.get("gone")]

    w_by, p_by, n_by, unknown_w = totals(keep)
    W, P, N = sum(w_by.values()), sum(p_by.values()), sum(n_by.values())
    order = sorted(CAT_NAME, key=lambda c: -w_by.get(c, 0))
    open(os.path.join(out_dir, "weight.svg"), "w").write(bar_svg(
        [(CAT_NAME[c], w_by.get(c, 0), CAT_COLOR[c]) for c in order], "ジャンルごとの重さ", grams, f"合計 約{grams(W)}", left=150))
    order_p = sorted(CAT_NAME, key=lambda c: -p_by.get(c, 0))
    open(os.path.join(out_dir, "price.svg"), "w").write(bar_svg(
        [(CAT_NAME[c], p_by.get(c, 0), CAT_COLOR[c]) for c in order_p], "ジャンルごとの金額", yen, f"合計 約{yen(P)}", left=150))
    heavy = sorted([i for i in keep if i.get("grams")], key=lambda i: -(i["grams"] * (i.get("qty") or 1)))[:10]
    open(os.path.join(out_dir, "heavy.svg"), "w").write(bar_svg(
        [(short(i["name"], 15), i["grams"] * (i.get("qty") or 1), CAT_COLOR[i["cat"]]) for i in heavy], "重いもの トップ10", grams, "数量込み", left=230))
    rows = [(CAT_NAME[c], p_by.get(c, 0) / w_by[c], CAT_COLOR[c]) for c in CAT_NAME if w_by.get(c)]
    open(os.path.join(out_dir, "yen-per-gram.svg"), "w").write(bar_svg(
        sorted(rows, key=lambda r: -r[1]), "1gあたりの金額", lambda v: f"{v:.0f}円/g", "高いほど小さくて高価", left=150, share=False))
    if since:
        bw, bp, _, _ = totals([i for i in before if not i.get("gone")])
        cats = [c for c in CAT_NAME if w_by.get(c) or bw.get(c)]
        diff = [(CAT_NAME[c], w_by.get(c, 0) - bw.get(c, 0)) for c in cats]
        open(os.path.join(out_dir, "weight-change.svg"), "w").write(change_svg(diff, "先月からの重さの変化"))

    y, m = month.split("-")
    first = next((s for s, c in pics.values() if c is None), "")
    L = ["---",
         f"title: {words.get('title') or '持ち物リスト'} Vol.{vol}（{int(y)}年{int(m)}月）｜全{len(keep)}品・約{W/1000:.1f}kg",
         f"slug: {slug}", f"date: {words.get('date') or (y + '-' + m + '-28')}", "updated: ", "place: 世界各地",
         f"when: {int(y)}年{int(m)}月", "cost: ", "days: ", "tags: 持ち物, ノマド", "genre: 旅・国, お金・暮らし費",
         "lead: " + (words.get("lead") or "今持っている物を全部、写真・重さ・値段つきで並べました。毎月この形で更新して、何が増えて何が減ったかを残していきます。"),
         f"image: {words.get('image') or first}", "note: ", "draft: yes", "---"]
    for para in words.get("intro") or [
            f"{int(y)}年{int(m)}月の時点で持っている物を、全部並べました。",
            "毎月1本、Vol.1、Vol.2、Vol.3 と同じ形で更新します。何を足して、何を手放したかが、あとから追えるようにするためです。"]:
        L += [para, ""]
    if prev:
        L += [f"前の号：[持ち物リスト（先月）](/blog/{prev}/)", ""]
    elif not since:
        L += ["8月に書いた[世界一周持ち物編](/blog/world-trip-packing-list/)が、この連載の前の版です。", ""]

    if since:
        L += [f"## {int(m)}月に変えたこと", ""]
        if let_go:
            L += [f"### 手放した物（{len(let_go)}品）", ""]
            for i in let_go:
                why = before_links.get(i["id"], {}).get("gone_why") or links["items"].get(i["id"], {}).get("gone_why")
                L.append(f"- **{i['name']}**" + (f"：{why}" if why else ""))
            L.append("")
        if added:
            L += [f"### 足した物（{len(added)}品）", ""]
            for i in added:
                why = links["items"].get(i["id"], {}).get("why")
                L.append(f"- **{i['name']}**" + (f"：{why}" if why else ""))
            L.append("")
        for para in words.get("after") or []:
            L += [para, ""]
        L += ["![先月からの重さの変化](img/weight-change.svg)", ""]

    L += ["## 数字で見る", "",
          f"- 品数：{len(keep)}品（数量込みで{N}個）",
          f"- 重さ：約{grams(W)}（重さの分からない{len(unknown_w)}品を除く）",
          f"- 金額：約{yen(P)}（定価か、同じ型の今の相場。目安です）"]
    if since:
        bW, bP = sum(bw.values()), sum(bp.values())
        L.append(f"- 先月から：重さ {sign(W - bW, grams)}、金額 {sign(P - bP, yen)}")
    else:
        L.append(f"- この月に手放した物：{len(gone_list)}品")
    L += ["", "重さは量った値ではありません。公式の値があるものはそれを、ないものは同じ型の目安を使っています。", "",
          "![ジャンルごとの重さ](img/weight.svg)", "", "![ジャンルごとの金額](img/price.svg)", "",
          "![重いもの トップ10](img/heavy.svg)", "", "![1gあたりの金額](img/yen-per-gram.svg)", ""]
    for c, cname in CATS:
        group = [i for i in keep if i.get("cat") == c]
        if not group:
            continue
        L += [f"## {cname}（{len(group)}品・約{grams(w_by.get(c, 0))}・約{yen(p_by.get(c, 0))}）", ""]
        for i in group:
            L += item_block(i, links, pics)
    if gone_list and not since:
        L += [f"## {int(m)}月に手放した物（{len(gone_list)}品）", "",
              "いったん外した物です。Desk の持ち物から「もう持っていない」にしたものを並べています。", ""]
        for i in gone_list:
            L.append(f"- {i['name']}" + (f"：{i['note']}" if i.get("note") else ""))
        L.append("")
    L += ["## 次の号", "", "来月は、この表から増えた物・減った物・替えた物を先に書きます。", ""]
    path = os.path.join(POSTS, slug + ".md")
    open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("wrote", path)
    print_missing(keep, links, pics)


def sign(v, f):
    return ("+" if v > 0 else "−" if v < 0 else "±") + f(abs(v))


def change_svg(rows, title):
    """Bars either side of zero: lighter to the left (green), heavier to the right (orange)."""
    W, lh, mid = 640, 34, 360
    top = max([abs(v) for _, v in rows] + [1])
    H = 56 + lh * len(rows) + 16
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" font-family="Hiragino Sans, Noto Sans JP, sans-serif">',
           f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
           f'<text x="16" y="28" font-size="17" font-weight="700" fill="#1c1d21">{html.escape(title)}</text>',
           f'<line x1="{mid}" y1="44" x2="{mid}" y2="{H-12}" stroke="#999"/>']
    for n, (label, v) in enumerate(rows):
        y = 48 + n * lh
        w = 150 * abs(v) / top
        x = mid if v >= 0 else mid - w
        color = "#d8743b" if v > 0 else "#3ba86b"
        out.append(f'<text x="150" y="{y+19}" font-size="13" text-anchor="end" fill="#1c1d21">{html.escape(label)}</text>')
        if v:
            out.append(f'<rect x="{x:.1f}" y="{y+5}" width="{max(w, 2):.1f}" height="20" rx="3" fill="{color}"/>')
        tx = mid + w + 8 if v >= 0 else mid - w - 8
        out.append(f'<text x="{tx:.1f}" y="{y+19}" font-size="13" text-anchor="{"start" if v >= 0 else "end"}" fill="#1c1d21">{html.escape(sign(v, grams))}</text>')
    out.append("</svg>")
    return "\n".join(out)


def item_block(i, links, pics):
    L = links["items"].get(i["id"], {})
    q = i.get("qty") or 1
    label, url = buy_link(i, links)
    name = f"[{i['name']}]({url})" if url else i["name"]   # the name itself is the link: no extra "see more" line
    out = [f"### {name}" + (f" ×{q}" if q > 1 else ""), ""]
    if i["id"] in pics:
        src, credit = pics[i["id"]]
        out += [f'![{i["name"]}]({src}' + (f' "{credit}"' if credit else "") + ")", ""]
    rows = []
    if L.get("brand"):
        rows.append(f"- ブランド：{L['brand']}" + (f"（{L['model']}）" if L.get("model") else ""))
    if i.get("grams"):
        rows.append(f"- 重さ：約{grams(i['grams'])}" + ("（1個）" if q > 1 else "") + f"・{SRC.get(i.get('gsrc'), '目安')}")
    if i.get("price"):
        rows.append(f"- 値段：約{yen(i['price'])}" + ("（1個）" if q > 1 else ""))
    if L.get("bought"):
        rows.append(f"- 買った時期：{L['bought']}")
    why = L.get("why") or i.get("note")
    if why:
        rows.append(f"- 使う理由：{why}")
    return out + rows + [""]


def print_missing(keep, links, pics):
    bad = links.get("photo_bad", {})
    print("\n--- まだ足りないもの ---")
    for i in keep:
        L = links["items"].get(i["id"], {})
        need = []
        if i["id"] not in pics:
            need.append("写真" + (f"（{bad[i['id']]}）" if i["id"] in bad else ""))
        if not L.get("brand") and not L.get("nolink") and not L.get("generic"):
            need.append("ブランド")
        if not buy_link(i, links)[1] and not L.get("nolink") and not L.get("generic"):
            need.append("リンク")
        if L.get("missing"):
            need.append(L["missing"])
        if not L.get("bought"):
            need.append("買った時期")
        if not (L.get("why") or i.get("note")):
            need.append("使う理由")
        if not i.get("grams"):
            need.append("重さ")
        print(f"{i['id']} {i['name']}: " + "、".join(need))


def missing():
    items, links = live()
    keep = [i for i in items if not i.get("gone")]
    ok = set(links.get("photo_ok", []))
    pics = {i["id"]: 1 for i in keep if i["id"] in ok or links["items"].get(i["id"], {}).get("img")}
    print_missing(keep, links, pics)


if __name__ == "__main__":
    a = sys.argv[1:]
    opt = lambda k: a[a.index(k) + 1] if k in a else None
    if a[:1] == ["build"] and len(a) >= 4:
        build(a[1], a[2], a[3], since=opt("--since"), prev=opt("--prev"))
    elif a[:1] == ["snapshot"] and len(a) == 2:
        snapshot(a[1])
    elif a[:1] == ["translate"] and len(a) == 2:
        import blog_admin
        print(json.dumps(blog_admin.translate_post(a[1], force=True), ensure_ascii=False))
    elif a[:1] == ["missing"]:
        missing()
    else:
        print(__doc__)
