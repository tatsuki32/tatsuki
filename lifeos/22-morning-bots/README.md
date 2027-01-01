# 22 Morning Log Bots（朝の記録ボット2つ）

毎朝4時（いる場所の時計）に Telegram の2つのボットが聞く。答えは Google スプレッドシートに入り、Mac の Desk が1日1回取り込む。Mac が閉じていても記録できる。
要件定義：https://claude.ai/artifact/7M9jcYFCYoaw5Wro11ps4t

- **Sleep & Steps**：「7時間半 8200歩」かスクショを送ると、すぐ保存。返事に Undo。スクショに出ている睡眠の段階（深い・浅い・REM・覚醒）・夜と昼寝・目覚めた回数・スコア・深い睡眠の持続・呼吸の質・心拍・HRV・SpO2・呼吸数と、歩数の距離・活動カロリー・活動時間・階数も全部残す（Desk の `KINDS` と同じ項目）。
- **Meals**：写真か文を送ると、すぐ保存（2026-11-28 から。前は案 → Save）。Desk と同じ17の栄養素を全部推定し、返事にこの食事の各栄養素が1日の目標の何％か、その日の合計／目標・残り・超えた分を出す。6時間以内の直し（「ご飯は半分」）は前の食事を置き換え、Undo・Cancel で消す。
- 目標値：Mac の Desk が `body/targets.json`（17の栄養素・歩数・睡眠）を時間帯と一緒に送る（`op=tz` の `targets`、変わった日と毎日1回）。睡眠と歩数の返事にも目標の何％かが出る。
- 時間帯：Mac の Desk が毎日 Mac の時間帯を送る。Telegram で位置を送るか `/tz Asia/Tokyo` でも変わる（位置は保存しない）。
- **Money**（2026-11-29、`Money.js`。同じ Apps Script に2つ目のファイルとして入れる）：レシートの写真か「屋台 30k 現金」を送ると、Claude が日付・店名・合計・通貨・分類・カードか現金・品目を読み、写真を Google ドライブの `Receipts/<年-月>/<日付>_<店>_<金額><通貨>.jpg` に保存し、スプレッドシート「Tatsuki Life Dashboard」の `outcome` に1行足す（前の4列 日付・カテゴリ・店名・金額はそのまま。金額は USD、前の名前のない5列目は「画像」になりリンクが入る。右に 元の金額・通貨・払い方・用途・品目・写真・id・saved_at・imported_at・deleted）。カードか現金・カフェの用途・分からない店の分類はボタンで聞く（決めつけない）。Undo で行に deleted、写真はゴミ箱へ。USD は open.er-api.com の1日1回のレート（送るのは USD の表を頼むことだけ）。カード番号・名前・住所は読まない。4時の問いはしない。Desk は同じ `op=export|ack` で `receipts` を受け、`wise/receipts.json` に `mb-<id>`（source `money-bot`、`pay`・`use`・`drive`）で入れる。お金の画面の Cash（ATM で下ろした額 − 現金のレシート）に出る。要件定義：https://claude.ai/artifact/49jQbT766PZ1EWfQGDTGSf
- ボットの文はアメリカ英語。日本語で答えてよい。

- **Secretary のチャット（2027-01-01、`Secretary.js`）**：記録は Secretary の Chat に移した。このスクリプトは、チャットと Desk の記録をマスターシート「Tatsuki Life Dashboard」に書く受け口（`doPost`）も持つ。入れ方：同じ Apps Script に新しいファイル「Secretary」を作って `Secretary.js` を貼る → 保存 → デプロイ → デプロイを管理 → 鉛筆 → バージョン「新バージョン」→ デプロイ。URL と鍵はそのまま。「新しいデプロイ」にすると URL が変わるので使わない。

## 仕組み
- **Inbox（2026-11-30）**：写真や文は、まずシート `Inbox` に1行書いてから Claude に読ませる（同じ1分のうち）。Claude が混んでいる・エラーのときは「保存してある、送り直さなくていい」と1回だけ返し、1・2・5・10・15・30・30・60分…あとは1時間ごとに自動でやり直す（最大20回≒半日、そのあとは知らせる）。読むときは送った時刻で日付・食事を決める。同じボットの後の文（「ご飯は半分」）は前のが済むまで待つ。エラーの中身（HTTP 529、400 の残高不足など）は `last_error` 列に残る。
- `Code.js` は Google Apps Script（スプレッドシートに付ける）。1分ごとに Telegram を見に行き（getUpdates）、4:00〜12:00 にまだなら問いを1回送る。読むのは Claude Haiku 5.5（構造化出力）。
- シート：`Sleep & Steps`（id・date・kind sleep|steps・sleep_min・bedtime・wake_time・steps・text・saved_at・imported_at・deleted と、右に night_min〜breath_rate・distance_km〜floors）、`Meals`（id・date・meal・items・kcal と17の栄養素・text・…。列は見出しの名前で探すので、前のシートには右端に足される）、`Settings`（今の時間帯）。
- 答えるのは最初に `/start` した人だけ。ほかの人には何も返さない。
- Desk 側は `desk/lifebots.py`（4747 のサーバーが10分ごと。取り込みは Mac の時計で 5:00 を過ぎた最初の回と「Import now」）。Web アプリの `?op=export|ack|tz`、合言葉は Script Properties の `DESK_KEY` と Mac のキーチェーン `tatsuki-desk-lifebots`。記録は体の `records.json` に `mb-<行id>`（source `morning-bots`）。

## 入れ方（本人が1回、約10分）
1. https://sheets.new で空のスプレッドシートを作り、名前を「Life Log Bots」にする。
2. 拡張機能 → Apps Script。中身を全部消して `Code.js` を貼り、保存。
3. Telegram の @BotFather で `/newbot` を2回（例：Sleep & Steps 用と Meals 用）。それぞれのトークンを控える。
4. Apps Script の歯車（プロジェクトの設定）→ スクリプト プロパティに3つ足す：`SLEEP_TOKEN`、`MEALS_TOKEN`、`ANTHROPIC_KEY`（Anthropic の API キー）。
5. 上の関数の選択で `setup` を選んで実行 → 許可（「確認されていないアプリ」は「詳細」→「移動」）。実行ログに Desk key が出る。
6. デプロイ → 新しいデプロイ → 種類「ウェブアプリ」、実行ユーザー「自分」、アクセス「全員」→ URL を控える（合言葉がないと何も返さない）。
7. Telegram で両方のボットに `/start`。
8. Mac で `python3 desk/lifebots.py setup <6の URL>` → 5の Desk key を貼る（キーチェーンに入る）。

`Code.js` を直したら、Apps Script に貼り直して「デプロイを管理」で新しいバージョンにする。

### Money ボットを足す（本人の操作は2つ）
1. @BotFather で `/newbot`（名前の例：Tatsuki Money）→ トークンを Apps Script のスクリプト プロパティ `MONEY_TOKEN` に貼る。
2. Apps Script の `setup` を実行したときの Google ドライブとスプレッドシートの許可で Allow を押す。
`Money.js` を2つ目のファイルとして足す・`Code.js` の貼り替え・新しいバージョンのデプロイ・Telegram の `/start` は Claude が画面で進めてよい。

## 試験
`node --test lifeos/22-morning-bots/test/*.mjs`（偽の Telegram・Sheets・Drive・Claude。`money.test.mjs` は Money ボット）、`python3 -m unittest desk.tests.test_lifebots`。
