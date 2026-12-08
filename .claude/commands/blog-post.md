---
description: Tany Blog の記事を書く。「/blog-post 題」で記事のファイルを作って開き、書き終えたら組み立てて手元で見せる（公開はしない）
---

Tany Blog（tany.im/blog）の記事を書く手伝い。引数：$ARGUMENTS（題。なければ聞く）

1. 題から英小文字とハイフンの slug を決め、`python3 desk/blog.py new <slug> <題>` で `desk/data/blog/posts/<slug>.md` を作る。
2. そのファイルを本人のエディタで開く（`open -t <ファイル>`。サンドボックスで開けなければ、パスを伝える）。中の見本が書き方の全部。
3. 本人が「書けた」と言ったら、前置き（place・when・cost・days・lead）が空なら一言ずつ聞いて埋める。本文は本人の言葉のまま直さない（誤字だけ聞いてから）。
4. 数字・制度・歴史には出典 `[^n]` を付ける決まり（`memory/semantic/patterns/blog-sources.md`）。出典のない数字があれば指摘する。
5. `draft: yes` を消してよいか聞き、`python3 desk/blog.py build` で組み立て、http://localhost:4765/blog/<slug>/ を見せる（`.claude/launch.json` の `tany-site-static`）。
6. 多言語版を作る（2026-12-06 の本人の指示：記事は毎回すべての言語に）。`desk/blog.py` の `LANG_NAMES` の日本語以外の各言語について、`desk/data/blog/i18n/<言語>/<slug>.md` を作る。サブエージェントを言語ごとに並べてよい。決まり：前置きは title・place・when・cost・days・lead だけ訳し、slug・date・updated・image・note はそのまま、tags は空。本文は省かず全部訳す。Markdown・画像のパス・URL・`[^n]` はそのまま、出典の行は題と「〜に確認」だけ訳す。ハッシュタグだけの行は消す。お金は米ドルで書く（2026-12-08 の本人の指示：円は分かりにくい）：円の額は `blog_admin.usd_jpy()` のレート（既定 1ドル＝150円、`site.json` の `usd_jpy` で変える）でドルにし、「about $35 (¥5,000)」のように円を括弧で残す。ほかの通貨はそのまま。訳したら `[^` と `![` の数が原文と同じか確かめる。原文を直したときは各言語の訳も直す。
7. 公開（`python3 desk/blog.py deploy`）は本人がはっきり頼んだときだけ。
