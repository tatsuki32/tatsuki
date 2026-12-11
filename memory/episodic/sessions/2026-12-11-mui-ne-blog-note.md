# ムイネの記事とブログ → note（2026-12-11）

## ひとこと
- いま：ブログ予約済み、note は下書き
- 次：19時に note の投稿を押す
- 待ち：本人の「投稿する」

## やったこと
- 音声メモと写真からムイネの記事を書き、tany.im/blog/admin で 12/11 19:00 JST に予約。
- `desk/blog_note.py`：予約記事を用意するとき note の下書きも作り、公開時に Mac 通知と Telegram で note の編集リンクを出す。
- note の予約投稿はプレミアムだけ。公開の API は公になく、画面のコードを読む調べは止めた。

## ハマりどころ
- `blog_admin.py draft` は写真のフォルダを `<md のフォルダ>/img` と見る。`posts/<slug>.md` の写真は `posts/<slug>/img` なので2つ目の引数で渡す。
- 手で書いた `posts/<slug>.md` が先にあると、公開係が「同じ URL がある」で断る。前置きに `admin: <下書き id>` を書くと通る。
- 管理画面の下書きには keywords が入らない（`_front` が書かない）。
- `test_blog_note` を `test_blog_admin` より先に読み込むと、blog の置き場が本物になって試験の記事が本物に入った。両方の試験を一時フォルダだけにした。
