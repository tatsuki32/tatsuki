# FocusBlock に止められたとき（毎回守る）

Tatsuki の決定（2026-12-26）：Claude が頼まれた作業で必要なときは、パスワードなしで一時的に開けてよい。終わったら閉じる。毎回本人に解除を頼まない。

```
python3 focusblock/focusctl.py claude-open whatsapp 5 "返信を1通送る"
python3 focusblock/focusctl.py claude-close
```

- 開けられるのは whatsapp・telegram・slack・discord・zalo・gmail・linkedin だけ。1回10分まで、1日の合計60分まで。時間が来たら自分で閉じる。
- 使うのは、本人が頼んだ作業にそのサービスが要るときだけ。要るものだけを、要る分数だけ開ける。
- 作業が終わったら、時間を待たずに `claude-close` で閉じる。失敗して終わるときも閉じる。
- 本人が見るため・暇つぶしのためには開けない。
- 開けたら、何を何分開けたかを返事に1行書く。理由は FocusBlock のログに残る（個人の名前や本文は書かない）。
- YouTube・漫画・大人のサイトはこの方法では開かない。固定のスケジュール（`rules.json`）を勝手に変えない。
- 送信の決まりは今までどおり（本人が頼んだ相手と内容だけ）。
