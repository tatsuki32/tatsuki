## ひとこと
- いま：名前で検索してブログが出るように直した
- 次：SNSのプロフィールにブログのリンク
- 待ち：Google が読み直すまで数週間

## やったこと
- Tany Blog の題が「Tany Blog」だけで、名前の検索と結びついていなかった。`desk/blog.py` に `NAME_FORMS`・`SITE_NAMES`・`HOME_TITLE`・`TITLE_TAIL` を足し、トップの題・記事の題の末尾・説明・og:site_name・WebSite と Person の JSON-LD（alternateName）・トップの名前の行に入れた。公開済み。
- Search Console の取り込みが 11/21 から 400。原因は refresh token の期限切れ（invalid_grant。アプリ公開前のテスト中の許可）。つなぎ直した。
- `site_sync.gsc_pull` が同じアカウントの別のサイト（rhizomebox.tany.im）を読んでいた。`sc-domain:tany.im` → `https://tany.im/` の完全一致だけにした。
- メルマガの目的・読み手・号の型の仮説は Mac の `desk/data/campus/plan.md`（個人データなのでリポジトリの外）。

## 分かったこと
- ブログは Google に載っている。表示は英語版の記事が多い。名前の検索での表示はまだ0。
- Search Console の「インデックス登録をリクエスト」は API にないので、本人が画面で押す。
