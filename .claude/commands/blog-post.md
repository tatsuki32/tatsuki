---
description: Tany Blog の記事を書く。「/blog-post 題」で記事のファイルを作って開き、書き終えたら組み立てて手元で見せる（公開はしない）
---

Tany Blog（tany.im/blog）の記事を書く手伝い。引数：$ARGUMENTS（題。なければ聞く）

1. 題から英小文字とハイフンの slug を決め、`python3 desk/blog.py new <slug> <題>` で `desk/data/blog/posts/<slug>.md` を作る。
2. そのファイルを本人のエディタで開く（`open -t <ファイル>`。サンドボックスで開けなければ、パスを伝える）。中の見本が書き方の全部。
3. 本人が「書けた」と言ったら、前置き（place・when・cost・days・lead）が空なら一言ずつ聞いて埋める。本文は本人の言葉のまま直さない（誤字だけ聞いてから）。
4. 数字・制度・歴史には出典 `[^n]` を付ける決まり（`memory/semantic/patterns/blog-sources.md`）。出典のない数字があれば指摘する。
5. `draft: yes` を消してよいか聞き、`python3 desk/blog.py build` で組み立て、http://localhost:4765/blog/<slug>/ を見せる（`.claude/launch.json` の `tany-site-static`）。
6. 公開（`python3 desk/blog.py deploy`）は本人がはっきり頼んだときだけ。
