# 2026-12-26 通話の相手の声が録れない

## ひとこと
- いま：通話のタブを共有して相手の声を録れるようにした
- 次：本物のレッスンで1本録って確かめる
- 待ち：次のレッスンで録音して「共有」を押す

## やったこと
- Transcribe の「This Mac」（TatsukiAudioTap、ScreenCaptureKit）の録音を全部見た：相手側は 11/30 から通して無音。数秒だけ録れていた音は、Chrome の拡張 Site Timer の読み上げだけだった。ページの音（通話も普通の音も）は一度も録れていない。
- 試作 `desk/app/calltap.swift`（Core Audio のプロセスタップ、`bash desk/calltap-setup.sh`、`~/Applications/TatsukiCallTap.app`）と、テスト用ページ `desk/tests/calltap_page.html`（WebRTC の輪で音を鳴らし、届いている大きさを出す）、録り比べ `desk/tests/calltap_try.sh <秒>` を作った。
- 録り比べ：通話の音・普通の Web の音・Mac のスピーカーだけに出した音のどれも、試作と今のアプリの両方で 0。

## 決めたこと
- 今のアプリ（TatsukiAudioTap）は変えていない。試作は入れ替えに使えない。
- 次の候補は、Chrome の中からタブの音をもらう方法（getDisplayMedia か拡張の tabCapture）。

- 試作は、ほかのプログラムから起動されて好きな場所に録音できる弱点があったので、書く場所を `desk/data/calltap-test/` の中だけ・5分までに直し、Mac からは外した（`~/Applications` にはもうない）。今の TatsukiAudioTap には同じ弱点が残る（TatsukiMeetWatch は書く場所を制限済み）。直すと作り直しで画面収録の許可が外れるので、相手の声の直しと一緒にやる。

## 分かっていないこと
- なぜ Chrome の音声プロセス（audio.mojom.AudioService）の音が macOS の2つの録り方で無音になるのか。Bluetooth のせいではない（Mac のスピーカーでも同じ）。
- 試作の録音の許可が最後まで通っていたかは、記録の「窓に答えた」までで、許可を選んだことは未確認。
- Zoom のアプリ、Safari の通話では試していない。

## 学び
- アプリを作り直すと録音の許可が外れ、エラーなしで 0 だけが届く。`tccutil reset AudioCapture com.tatsuki.desk.calltap` で窓をもう一度出せる。
- テスト用の WebRTC は、互いの通り道（ICE）が集まってからつなぐ。最初のページはつながっておらず、音が鳴っていなかった。録る側を疑う前に、鳴っていることを数字で確かめる。

## 組み込み（同じ日）
- テスト用ページで、本人が Chrome のタブの音を録れたと確認。
- Transcribe の Meeting と Language lesson に「Chrome tab」（既定）を足した。偽のマイクとタブで、共有切れ・押し直し・The room への切り替え・停止を通し、2人の声のずれは 0.01 秒以内。

## 次の一手
- 本物のレッスンで先生の声が文字になるか見る。
- 自動録音（Chrome の会議）は今も相手の声が入らない。拡張の tabCapture で録れるか調べる。
- TatsukiAudioTap を作り直すときに、書く場所の制限も入れる。
