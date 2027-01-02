# Secretary のカレンダーを正本にする（2027-01-02）

本人の希望：「スマホだけで直すが終わるように」「Mac 通さなくていい」「予約ページはセキュリタリーの予定を見るだけ」「通話は俺のビデオ通話アプリ」。要件定義（承認済み）：https://claude.ai/artifact/KtksdPrP31daFfzDQ9qozV

## 作ったもの
- クラウドの保管場所：`secretary/src/cal.js`（Durable Object `Cal`、D1 `cal_rows`・`cal_over`）、`calrule.js`（くり返し）、`calkind.js`（種類とアイコン。Python 版と同じかをテストが比べる）、`main.js`（入口と、予約ページ用の戸口 `Booking`）。
- Google（本人・大学）は15分ごとに読むだけ。Secretary で直した・消した予定は上に重ねて持ち、取り込みで戻らない。Google へは書かない。
- 通話の部屋に待合室（`room.js`・`call.html`）。取り消すと部屋も閉じる。
- Mac：`desk/calhome.py`。クラウドの予定を今までと同じ2つのファイルに書くので、議事録・録音・通知はそのまま。毎日の控えは `desk/data/calendar-backup/`。
- 予約ページ（`desk/data/tany/site`）の直しは、非公開のデータ用リポジトリのブランチ `calendar-home` に `site.patch` として置いた。main に混ぜると Mac の控えの送信が止まるため。
- 公開の段取り：`desk/calendar_move.py`。`STAGE` が空の間は何も動かない。`beside`（横で貯めて比べる）→ `live`（切り替え）。段ごとに本人の許可が要る。

## 確かめたこと
- 手元の Cloudflare の実行環境で2つの Worker をつなぎ、取り込み → 切り替え → 予約 → 待合室 → 取り消しまで通した（Google とメールは偽物）。
- スマホの大きさの画面で、追加がすぐ出て1件だけ、別の端末にも出る。

## まだ
- 本人が2段階とも許可した（2027-01-02）。Mac が起きたら自動で進む。切り替えの前に、古い予定が新しい方にあるかを自動で比べる。
- 公開できたかの確認。本物の Google の読み取り。別の回線・iPhone での通話。
- `worker.test.mjs` の通知のテスト3つは、時間帯によって落ちる（この変更の前から）。

## 学び
- 2つの Worker が互いを指すので、公開は 予約ページ（片方だけ）→ Secretary → 予約ページ の順。
- 終日の予定は、本人の Google で「予定あり」のものだけが予約を閉じる（今までと同じ）。
