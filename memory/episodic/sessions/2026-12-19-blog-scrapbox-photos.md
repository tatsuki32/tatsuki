# 2026-12-19 ブログ：Scrapbox から記事、写真ギャラリーとフォトブック

## ひとこと
- いま：下書き44本と写真の画面ができた
- 次：本人が読んで、予約する
- 待ち：本人の確認

## やったこと
- desk/blog.py に /blog/photos/（記事の写真を自動で集める。縦長のスクショ・他人の写真・photos-hide.json の分は外す）と /blog/albums/（data/blog/albums/<id>/ の写真と album.json でフォトブック）を足した。`python3 desk/blog.py album <id> [フォルダ] [題]`。
- 写真は sips で 1600px と 640px の JPEG にし、strip_meta で位置情報を消す（<id>/.web/ に覚える）。
- Scrapbox（Cosense）から記事の下書き44本（draft: yes）。表紙は Wikimedia Commons の自由なライセンスの写真と image_credit。

## ハマりどころ
- sips はサンドボックスの中ではシステムの一時フォルダに書けず失敗する。組み立ては外で動かす。
- `open(p,'wb').write(f(open(p,'rb').read()))` は先に書き込みで開くので中身が消える。読んでから書く。
- Python 3.9 では f-string の式の中にバックスラッシュを書けない。

## 予約（同じ日の夜）
- 下書き44本を管理画面の予約に入れた（2027-01-01〜06-01、火・金 19:00）。7言語の訳は枠の2時間前に Mac が作る。元のファイルは `desk/data/blog/queued-src/` に移した（posts/ に同じ slug があると公開の準備が止まるため）。
- `blog_admin.py draft` の写真は `<md の横>/img` を見るので、posts/<slug>/img を2つ目の引数で渡す。予約したあとは写真を足せない（Desk の鍵で直せるのは draft の状態だけ）。
- Worker は自分の meta しか持たないので、表紙のクレジットは下書きの memo の `image_credit:` 行で運び、`_front` が書き戻す（表紙があるときだけ）。
- まだ公開されていない記事への /blog/<slug>/ のリンクは、公開されるまで文字だけにする（`blog.LIVE`）。
