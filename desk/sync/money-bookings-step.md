# desk-money-upcoming の手順6（2026-11-29）

定期タスク desk-money-upcoming の手順6の写し（本人の承認のあとに入れた）。報告は手順7。

6. 済んだものも含めて、航空券と宿の予約を残します（2026-11-29 から。お金の画面の「Lodging」と明細の区間に出ます）。手順3と同じ検索で、直近120日の航空券（予約サイトのフライト、各航空会社の itinerary。添付の PDF も読む）と宿（Booking.com、Agoda、Airbnb の予約確認）を選び、次の形の JSON を $TMPDIR に書きます。キャンセルされた予約は "canceled": true にします。
   {"items":[{"id":"flight-<会社>-<出発空港>-<到着空港>-<日付> か stay-<宿の短い名前>-<チェックイン日>（確認番号は使わない。同じ予約は毎回同じ id）","kind":"flight|stay","title":"短い名前（宿は宿名、航空券は『Lisbon to Oslo』の形）","place":"都市","date":"出発日かチェックイン日 YYYY-MM-DD","end":"宿はチェックアウト日、航空券は null","route":["LIS","OSL"],"flights":["XQ820"],"price":{"value":数字,"currency":"3文字"},"booked":"予約した日（メールの日付） YYYY-MM-DD","pay":"card（予約時にカードで払った）|property（宿で払う）|unknown","via":"Booking.com などの予約サイト名","canceled":false}]}
   - route は空港の3文字コード、乗り継ぎも順に。flights は便名。宿は route と flights を空にします。
   - 金額はメールにある合計をそのまま写します。分からなければ price は null。名前、確認番号、PIN、住所、電話、メール本文は入れません。
   `python3 desk/wise_bookings.py put <ファイル>` で保存し、ファイルを消します。前に保存した予約は消えません（同じ id は上書き）。
7. 件数だけを2行で報告します。金額や行き先は報告に書きません。
