# 2026-12-08 iPhone の Safari を記事だけにする

## ひとこと
- いま：夜の Wikipedia だけは動いた
- 次：朝に Google の消し方を見る
- 待ち：GitHub への push

## やったこと
- `iphone-safari/tatsuki-focus.user.js`（Userscripts 用、1.3.0）と `iphone-safari/README.md`（スクリーンタイムの手順）を作った。
- 配り方：Mac の iCloud Drive の `Userscripts/` に上書き → iPhone の Userscripts アプリがそのフォルダを読む。直したら上書きするだけ。
- 夜 20:00 の Wikipedia への切り替えは本物の iPhone で動いた。

## ハマりどころ
- AirDrop と上書きがぶつかると iCloud が `tatsuki-focus.user 2.js` のような別名を残し、古い版も一緒に動く。フォルダに1つだけにする。
- iCloud のファイルが iPhone に落ちていないと「No matched userscripts」。ファイル アプリで一度開く。
- Userscripts はページを開いた瞬間に効く。↻ のあとはページを読み直す。
- このリポジトリの `package.json` が ESM なので、試験は `vm.runInNewContext` で読む。

## 残り
- Google の動画・ショッピング・おすすめを消す部分と、検索の帯・早見表は、朝 5 時以降に本物で確かめる。
