# 2026-12-18 Desk の Claude を Max へ・データを全部保管へ

## ひとこと
- いま：AI を Max 経由にし、保管を全部にした
- 次：本人が Max の鍵を1回入れる
- 待ち：claude_max_setup.sh の実行

## やったこと
- `desk/claude_max.py`：urllib の opener に handler を入れ、`api.anthropic.com/v1/messages` への要求を `claude -p` に置き換える。18ファイルの先頭で `install()`。
  - proxy があると `req.host` が proxy になるので、判定は `req.full_url` で。
  - `claude -p` の主な旗：`--safe-mode --no-session-persistence --system-prompt-file --tools "" --permission-prompts none --json-schema --effort`。stream は `--output-format stream-json --include-partial-messages --verbose`。
  - 環境から ANTHROPIC_API_KEY を外す（Claude Code が有料の鍵を使わないように）。
  - Claude Code の普段のログインは期限切れで更新できなかった。無人の実行は `claude setup-token` の鍵を CLAUDE_CODE_OAUTH_TOKEN で渡す形にした。
- `desk/backup_data.py`：除外を最小に。`*.pcm` は ffmpeg で `.backup.m4a`（32kbps）にして送る。95MB 超とキーらしいファイルは `.git/info/exclude` に入れて残りは送る。5MB 超の変わり続けるファイルは1日1回。700MB ずつ push。ロック。
- bank / accounts の自前の `.gitignore`（`*`）を作らず、あれば消すようにした。
- 試験：`desk.tests.test_claude_max`（偽の claude）、`lifeos.tests.test_desk_local`・`test_desk_wise`・`test_desk_webhistory`、`desk.tests.test_glance` を新しい決まりに直した。

## 残り
- 本人が `bash desk/claude_max_setup.sh` を1回（それまで AI の機能は 401 で「あとで」になる）。
- 95MB 超の6ファイル（動画4・ポッドキャスト2）は GitHub に入らない。Time Machine で守る。
- 保管のリポジトリは約4GB になる見込み。録音が増えると伸びる。
