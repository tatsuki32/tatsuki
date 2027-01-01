"""The chat on the Mac: made-up records only, in a temporary folder."""
import base64
import json
import os
import tempfile
import unittest

TMP = tempfile.mkdtemp()
os.environ["LIFELOG_DATA"] = TMP
os.environ["SECRETARY_DIR"] = os.path.join(TMP, "secretary")

import sys  # noqa: E402
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import chat_kinds  # noqa: E402
import lifelog  # noqa: E402
import secretary_chat as sc  # noqa: E402


def rec(i, **kw):
    return {"id": f"ch-{i}", "kind": "temperature", "date": lifelog.today(), "values": {"temp_c": 37.5}, "items": [], "label": "", "at": 1, "up": 5, **kw}


class Chat(unittest.TestCase):
    def setUp(self):
        for p in (lifelog.bp("records.json"), lifelog.receipts_path(), sc.folder("sync.json"), sc.folder("sheet.json")):
            lifelog.write_json(p, {})
        sc._beat.update(ack={"recs": [], "msgs": []}, bankAt=9e18, bank=[])
        os.environ.pop("LIFEBOTS_KEY", None)

    def records(self):
        return lifelog.read_json(lifelog.bp("records.json"), {})

    def test_the_cloud_and_the_desk_check_by_the_same_table(self):
        with open(chat_kinds.PATH, encoding="utf-8") as f:
            self.assertEqual(f.read(), chat_kinds.text(), "run python3 desk/chat_kinds.py")

    def test_a_record_comes_down_once_and_does_not_go_up_again(self):
        sc.take({"chat": {"recs": [rec(1)]}}, None)
        r = self.records()["ch-1"]
        self.assertEqual((r["values"]["temp_c"], r["status"], r["source"]), (37.5, "confirmed", "secretary"))
        b, _ = sc.body(now=0)
        self.assertEqual(b["ack"]["recs"], [["ch-1", 5]])
        self.assertEqual(b["recs"], [])

    def test_a_day_ahead_of_the_desks_clock_is_not_a_doubt(self):
        from datetime import date, timedelta
        d = (date.fromisoformat(lifelog.today()) + timedelta(days=1)).isoformat()
        sc.take_recs([rec(1, date=d)])
        self.assertEqual(self.records()["ch-1"]["status"], "confirmed")

    def test_undo_takes_it_out(self):
        sc.take_recs([rec(1)])
        sc.take_recs([rec(1, deleted=True)])
        self.assertEqual(self.records()["ch-1"]["status"], "discarded")

    def test_money_goes_to_the_receipts_and_keeps_what_he_settled(self):
        m = rec(2, kind="receipt", label="Cafe", values={"amount": 600, "currency": "JPY", "category": "外食・カフェ", "usd": 4.0}, pay="cash")
        sc.take_recs([m])
        store = lifelog.read_json(lifelog.receipts_path(), {})
        self.assertEqual((store["ch-2"]["values"]["usd"], store["ch-2"]["pay"]), (4.0, "cash"))
        store["ch-2"]["wise"] = {"state": "matched"}
        lifelog.write_json(lifelog.receipts_path(), store)
        sc.take_recs([{**m, "pay": "card"}])
        after = lifelog.read_json(lifelog.receipts_path(), {})["ch-2"]
        self.assertEqual((after["wise"], after["pay"]), ({"state": "matched"}, "card"))

    def test_every_old_record_goes_up_in_parts_and_again_only_when_it_changes(self):
        lifelog.write_json(lifelog.bp("records.json"), {f"o{i}": {"id": f"o{i}", "kind": "steps", "date": "2026-08-09", "values": {"steps": i + 1}, "status": "confirmed", "source": "sheet", "at": 1} for i in range(70)})
        n = []
        for _ in range(3):
            b, keep = sc.body(now=0)
            n.append(len(b["recs"]))
            sc.sent(keep)
        self.assertEqual(n, [60, 10, 0])
        all_ = self.records()
        all_["o3"]["values"]["steps"] = 9
        lifelog.write_json(lifelog.bp("records.json"), all_)
        self.assertEqual([r["id"] for r in sc.body(now=0)[0]["recs"]], ["o3"])

    def test_messages_and_photos_are_kept(self):
        m = {"id": "abcdef12", "role": "me", "text": "", "photo": True, "at": 1767225600000, "up": 7}
        self.assertEqual(sc.take_msgs([m], lambda *a: None), [])  # no photo yet: asked again
        self.assertEqual(sc.take_msgs([m], lambda *a: {"data": base64.b64encode(b"jpeg").decode()}), [["abcdef12", 7]])
        with open(sc.folder("photos", "abcdef12.jpg"), "rb") as f:
            self.assertEqual(f.read(), b"jpeg")
        self.assertEqual(sc.take_msgs([{**m, "id": "../../x"}]), [])

    def test_a_job_is_handed_over_with_his_words(self):
        got = []
        sc.take({"chat": {"jobs": [{"id": "jabcdef12", "kind": "build", "title": "T", "plan": "P", "asked": "作って"}, {"id": "x;rm", "plan": ""}]}}, lambda j, t: got.append((j, t)))
        self.assertEqual(len(got), 1)
        self.assertIn("作って", got[0][1])

    def test_the_sheet_gets_changed_rows_once_and_waits_when_the_script_is_old(self):
        os.environ["LIFEBOTS_KEY"] = "k"
        lifelog.write_json(os.path.join(TMP, "lifebots", "config.json"), {"url": "https://script.google.com/x"})
        sc.take_recs([rec(1), rec(3, kind="steps", values={"steps": 8000}), rec(4, kind="meal_photo", label="Lunch: Soup", values={"energy_kcal": 300}), rec(5, kind="receipt", label="Shop", values={"amount": 5, "currency": "USD", "category": "買い物", "usd": 5})])
        calls = []

        def old(url, p):
            return json.loads("<html>")
        self.assertIsNone(sc.sheet_pass(post=old))
        self.assertIn("Secretary.js", sc.status()["sheetError"])

        def post(url, p):
            calls.append((p["tab"], p["rows"]))
            return {"ok": True}
        while sc.sheet_pass(post=post):
            pass
        tabs = {t: rows for t, rows in calls}
        self.assertEqual(sorted(tabs), sorted(["記録", "steps", "meal_daily", "outcome"]))
        self.assertEqual(len(tabs["記録"]), 4)
        self.assertEqual(tabs["steps"][0]["歩数"], 8000)
        self.assertEqual(tabs["meal_daily"][0]["食事内容メモ"], "Lunch: Soup")
        n = len(calls)
        sc.sheet_pass(post=post)
        self.assertEqual(len(calls), n)
        self.assertEqual(sc.status()["sheetWaiting"], 0)


if __name__ == "__main__":
    unittest.main()
