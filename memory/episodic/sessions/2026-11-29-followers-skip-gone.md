# 2026-11-29 Followers：解除できない人を自動で外す

## ひとこと
- いま：消えた人は自動で一覧から外れる
- 次：パネルで Update を押して試す
- 待ち：本人が本物で確かめる

## やったこと
- `press.js`：ページがない（「Sorry, this page isn't available」）を `missing` で見分ける。
- `panel.js`：`missing`・`no-button`・`no-menu` は止まらずに `skip` を保存して次へ。上に1行。Back で戻せる（`gone` から外す）。
- `igfans.py`：op `skip`（解除の数・今日・この1時間には数えない）。`skipped` の数。`__deleted__` で始まる ID は一覧に出さない。
- Desk の Followers 画面に Skipped の数。拡張は 1.2.0。テストを1本足した。

## 決めたこと
- 解除できない人は本人に聞かずに外す（本人の希望）。外すのは一覧からだけで、Instagram には何もしない。

## 中断した場所・次の一手
- main に push、サーバー再起動済み。Chrome のパネルで Update → 本物で1人試す。
