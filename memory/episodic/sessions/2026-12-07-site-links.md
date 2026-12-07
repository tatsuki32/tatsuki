# 2026-12-07 サイトのつながり

## ひとこと
- いま：4つのサイトを相互リンクして公開
- 次：名前検索の順位を2〜4週で見る
- 待ち：なし

## やったこと
- tany.im のメニューとトップ・代表ページのメルマガ欄をブログに。`blog.py build` が `<!-- blog:list -->` を埋める。
- ブログのメニュー・フッター・著者欄・プロフィールに仕事用とカジュアルのプロフィール。`person_ld` の sameAs。
- tatsuki.tany.im と tatsuki-about.tany.im にブログと会社のリンク、各サイトに Person の JSON-LD。

## 分かったこと
- サンドボックスの中では /Applications と .claude/launch.json に書けず、git push はキーチェーンの認証が読めない。
