# 2026-11-30 Reader に Google ドライブから本を入れる

## ひとこと
- いま：Drive から本を選べる
- 次：本物の Drive で1冊入れる
- 待ち：Drive の接続が生きているか

## やったこと
- `desk/reader_drive.py`（新規）：Drive の一覧・検索・取り込み。Transcribe の `transcribe/docs.py` を importlib で読み込み、その `access_token` を使う（drive.readonly）。
- `server.py`：`GET /api/reader/drive`、`POST /api/reader/drive/import|connect`。
- `index.html`：`rdDrivePrompt`（Reader の上と Add a book の中の「From Google Drive」）。
- 偽の Drive `desk/tests/fake_drive.py` と試験 `desk/tests/test_reader_drive.py`（7本）。`desk-readerdrive-test`（4770・8788）。8793 は OmniVoice が使うので避けた。
- 試験サーバーで：フォルダ → PDF → Pages（Fit page）で開く、Google ドキュメント → Read、同じファイルは前の本を開く、未接続の表示、を確認。

## 次の一手
- 本物の Desk で「From Google Drive」を押す。接続が切れていれば Connect を1回。
