# 2026-11-29 Transcribe の録音中メモとリンク

## ひとこと
- いま：録音中にメモとリンクを足せる
- 次：本物の録音で試す
- 待ち：本人が1回使ってみる

## やったこと
- 要件定義：https://claude.ai/artifact/JXEhbbFbgwVAJDvvyFWxrJ （質問4つ：リンクは中身も読む／録音中だけ／一人の録音は作業メモ／まとめは今と同じ自動）。
- `desk/transcribe/notes.py`：保存（notes.json、録音の秒）・リンクを読む（Drive・公開ページ・PDF。私的なアドレスはリダイレクト先も断る）・Claude に渡す文（notes.txt、60,000字まで）。
- `server.py` に API、`docs.read_drive` をスライドとシートに広げた、Make minutes にメモと作業メモの形。
- Desk の `minutes.py`：自動の議事録にメモを渡し、最後に Materials のリンク。Mic only は `work_body`。
- 議事録の本文のリンクを Desk（`mnMd`）と Google ドキュメント（`md_html`）でリンクにした。

## 気づいたこと
- 自動操作で Enter が2回届き、同じメモが2件入った。欄を送る前に空にして直した（入力も止めない）。
- 8791 と 4747 は `desk/transcribe/`・`minutes.py` の変更で自動では再起動しない。録音していないときに立ち上げ直す。

## 残り
- 本物の会議・一人作業の録音で、議事録にメモが効いているかを見る。

## 追加（同じ日）
- 本人の声：録音後にも長い文を貼りたい、Google Docs のリンクを入れたら消えた。
- 原因：開いたままの録音画面が古い版で、メモの欄がなく、「Google Docs link」ボタンが別の記録を作っていた。
- 直し：録音後も足せる（Later）、1件 50,000 字、録音中は別の記録を作るボタンを隠す、古い画面に Reload の帯、メモが後から増えたら Minutes を作り直す。
