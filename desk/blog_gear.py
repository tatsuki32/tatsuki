#!/usr/bin/env python3
"""Tatsuki's Desk — the belongings list (gear) as a Tany Blog post, one volume per month.

Reads the Desk's belongings (desk/data/gear.json) and desk/data/blog/gear/links.json (brand, model, where to buy,
when bought, why, which photos may go on the web), and writes one draft post:
  desk/data/blog/posts/<slug>.md          the article (draft: yes until the person removes it)
  desk/data/blog/posts/<slug>/img/*        the photos (metadata stripped) and the charts (SVG)
It prints what is still missing (photo, brand, link, purchase date, reason) so the person can fill it in.

  python3 desk/blog_gear.py build <vol> <slug> <YYYY-MM> [--prev <slug>]
  python3 desk/blog_gear.py missing

Rakuten links use the person's affiliate id (links.json "hgc"): hb.afl.rakuten.co.jp/hgc/<id>/?pc=<url>.
Nothing is sent anywhere; publishing stays with `python3 desk/blog.py deploy`, run only when asked.
"""
import html
import json
import os
import shutil
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
GEAR = os.path.join(DATA, "gear.json")
LINKS = os.path.join(DATA, "blog", "gear", "links.json")
POSTS = os.path.join(DATA, "blog", "posts")
UPLOADS = os.path.join(DATA, "uploads")

CATS = [("bag", "かばん"), ("tech", "電子機器"), ("wear", "服・靴"), ("wash", "洗面・身だしなみ"),
        ("doc", "書類・財布"), ("med", "薬"), ("other", "その他")]
CAT_NAME = dict(CATS)
# one color per genre, the same in every chart and every volume
CAT_COLOR = {"bag": "#3b7dd8", "tech": "#d8743b", "wear": "#3ba86b", "wash": "#9a5bd0",
             "doc": "#c9a227", "med": "#d04f6a", "other": "#6b7480"}
SRC = {"spec": "公式の値", "measured": "実測（他人）", "est": "目安"}


def load():
    d = json.load(open(GEAR, encoding="utf-8"))
    items = list(d.values()) if isinstance(d, dict) else d
    items = [i for i in items if isinstance(i, dict) and not i.get("deleted")]
    links = json.load(open(LINKS, encoding="utf-8"))
    return sorted(items, key=lambda i: (i.get("cat", ""), i.get("order", 0), i["id"])), links


def rakuten(links, url):
    q = urllib.parse.quote(url, safe="")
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


# ---------- the post ----------

def build(vol, slug, month, prev=None):
    items, links = load()
    keep = [i for i in items if not i.get("gone")]
    gone = [i for i in items if i.get("gone")]
    out_dir = os.path.join(POSTS, slug, "img")
    os.makedirs(out_dir, exist_ok=True)
    sys.path.insert(0, ROOT)
    import blog  # strip_meta: photos go out without location or camera data

    ok = set(links.get("photo_ok", []))
    pics = {}
    for i in keep:
        im = i.get("img") or ""
        src = os.path.join(UPLOADS, im + ".jpg")
        if i["id"] in ok and len(im) == 32 and os.path.exists(src):
            dst = os.path.join(out_dir, i["id"] + ".jpg")
            open(dst, "wb").write(blog.strip_meta(open(src, "rb").read()))
            pics[i["id"]] = f"img/{i['id']}.jpg"

    # numbers by genre
    w_by, p_by, n_by, unknown_w = {}, {}, {}, []
    for i in keep:
        c, q = i.get("cat", "other"), i.get("qty") or 1
        n_by[c] = n_by.get(c, 0) + q
        p_by[c] = p_by.get(c, 0) + (i.get("price") or 0) * q
        if i.get("grams"):
            w_by[c] = w_by.get(c, 0) + i["grams"] * q
        else:
            unknown_w.append(i)
    W, P, N = sum(w_by.values()), sum(p_by.values()), sum(n_by.values())
    order = sorted(CAT_NAME, key=lambda c: -w_by.get(c, 0))
    open(os.path.join(out_dir, "weight.svg"), "w").write(bar_svg(
        [(CAT_NAME[c], w_by.get(c, 0), CAT_COLOR[c]) for c in order], "ジャンルごとの重さ", grams, f"合計 約{grams(W)}"))
    order_p = sorted(CAT_NAME, key=lambda c: -p_by.get(c, 0))
    open(os.path.join(out_dir, "price.svg"), "w").write(bar_svg(
        [(CAT_NAME[c], p_by.get(c, 0), CAT_COLOR[c]) for c in order_p], "ジャンルごとの金額", yen, f"合計 約{yen(P)}"))
    heavy = sorted([i for i in keep if i.get("grams")], key=lambda i: -(i["grams"] * (i.get("qty") or 1)))[:10]
    open(os.path.join(out_dir, "heavy.svg"), "w").write(bar_svg(
        [(short(i["name"], 15), i["grams"] * (i.get("qty") or 1), CAT_COLOR[i["cat"]]) for i in heavy], "重いもの トップ10", grams, "数量込み", left=230))
    # value for the weight: yen per gram by genre
    rows = [(CAT_NAME[c], p_by.get(c, 0) / w_by[c], CAT_COLOR[c]) for c in CAT_NAME if w_by.get(c)]
    open(os.path.join(out_dir, "yen-per-gram.svg"), "w").write(bar_svg(
        sorted(rows, key=lambda r: -r[1]), "1gあたりの金額", lambda v: f"{v:.0f}円/g", "高いほど小さくて高価", share=False))

    y, m = month.split("-")
    L = []
    L.append("---")
    L.append(f"title: 持ち物リスト Vol.{vol}（{int(y)}年{int(m)}月）｜全{len(keep)}品・約{W/1000:.1f}kg・約{P/10000:.0f}万円")
    L.append(f"slug: {slug}")
    L.append(f"date: {y}-{m}-30" if m == "11" else f"date: {y}-{m}-28")
    L.append("updated: ")
    L.append("place: 世界各地")
    L.append(f"when: {int(y)}年{int(m)}月")
    L.append("cost: ")
    L.append("days: ")
    L.append("tags: 持ち物, ノマド")
    L.append("genre: 旅・国, お金・暮らし費")
    L.append(f"lead: 今持っている物を全部、写真・重さ・値段つきで並べました。毎月この形で更新して、何が増えて何が減ったかを残していきます。")
    first = next(iter(pics.values()), "")
    L.append(f"image: {first}")
    L.append("note: ")
    L.append("draft: yes")
    L.append("---")
    L.append(f"{int(y)}年{int(m)}月の時点で持っている物を、全部並べました。")
    L.append("毎月1本、Vol.1、Vol.2、Vol.3 と同じ形で更新します。何を足して、何を手放したかが、あとから追えるようにするためです。")
    if prev:
        L.append(f"前の号は[こちら](/blog/{prev}/)。")
    else:
        L.append("8月に書いた[世界一周持ち物編](/blog/world-trip-packing-list/)が、この連載の前の版です。")
    L.append("")
    L.append("## 数字で見る")
    L.append("")
    L.append(f"- 品数：{len(keep)}品（数量込みで{N}個）")
    L.append(f"- 重さ：約{grams(W)}（重さの分からない{len(unknown_w)}品を除く）")
    L.append(f"- 金額：約{yen(P)}（定価か、同じ型の今の相場。目安です）")
    L.append(f"- この月に手放した物：{len(gone)}品")
    L.append("")
    L.append("重さは量った値ではありません。公式の値があるものはそれを、ないものは同じ型の目安を使っています。")
    L.append("")
    L.append("![ジャンルごとの重さ](img/weight.svg)")
    L.append("")
    L.append("![ジャンルごとの金額](img/price.svg)")
    L.append("")
    L.append("![重いもの トップ10](img/heavy.svg)")
    L.append("")
    L.append("![1gあたりの金額](img/yen-per-gram.svg)")
    L.append("")
    for c, cname in CATS:
        group = [i for i in keep if i.get("cat") == c]
        if not group:
            continue
        L.append(f"## {cname}（{len(group)}品・約{grams(w_by.get(c, 0))}・約{yen(p_by.get(c, 0))}）")
        L.append("")
        for i in group:
            L += item_block(i, links, pics)
    if gone:
        L.append(f"## {int(m)}月に手放した物（{len(gone)}品）")
        L.append("")
        L.append("いったん外した物です。Desk の持ち物から「もう持っていない」にしたものを並べています。")
        L.append("")
        for i in gone:
            note = f"：{i['note']}" if i.get("note") else ""
            L.append(f"- {i['name']}{note}")
        L.append("")
    L.append("## 次の号")
    L.append("")
    L.append("来月は、この表から増えた物・減った物・替えた物を先に書きます。")
    L.append("")
    path = os.path.join(POSTS, slug + ".md")
    open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("wrote", path)
    print_missing(keep, links, pics)


def short(name, n=16):
    return name if len(name) <= n else name[:n - 1] + "…"


def item_block(i, links, pics):
    L = links["items"].get(i["id"], {})
    q = i.get("qty") or 1
    out = [f"### {i['name']}" + (f" ×{q}" if q > 1 else ""), ""]
    if i["id"] in pics:
        out += [f"![{i['name']}]({pics[i['id']]})", ""]
    rows = []
    if L.get("brand"):
        rows.append(f"- ブランド：{L['brand']}" + (f"（{L['model']}）" if L.get("model") else ""))
    if i.get("grams"):
        rows.append(f"- 重さ：約{grams(i['grams'])}" + (f"（1個）" if q > 1 else "") + f"・{SRC.get(i.get('gsrc'), '目安')}")
    if i.get("price"):
        rows.append(f"- 値段：約{yen(i['price'])}" + ("（1個）" if q > 1 else ""))
    if L.get("bought"):
        rows.append(f"- 買った時期：{L['bought']}")
    why = L.get("why") or i.get("note")
    if why:
        rows.append(f"- 使う理由：{why}")
    label, url = buy_link(i, links)
    if url:
        rows.append(f"- [{label}]({url})")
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
    items, links = load()
    keep = [i for i in items if not i.get("gone")]
    pics = {i["id"]: 1 for i in keep if i["id"] in set(links.get("photo_ok", []))}
    print_missing(keep, links, pics)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["build"] and len(a) >= 4:
        prev = a[a.index("--prev") + 1] if "--prev" in a else None
        build(a[1], a[2], a[3], prev)
    elif a[:1] == ["missing"]:
        missing()
    else:
        print(__doc__)
