"""People (desk/people.py) with fictional data only. python3 -m unittest desk.tests.test_people"""
import importlib
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)


class PeopleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["PEOPLE_DIR"] = os.path.join(self.tmp.name, "people")
        os.environ.pop("PEOPLE_FAKE_KEY", None)
        import people_fixture
        import people
        importlib.reload(people)
        src, ig = people_fixture.make(self.tmp.name)
        os.environ["PEOPLE_SOURCE"], os.environ["PEOPLE_IG_DIR"] = src, ig
        self.people = importlib.reload(people)
        self.db = self.people.sync(True)
        self.P = self.db["people"]

    def tearDown(self):
        for k in ("PEOPLE_DIR", "PEOPLE_SOURCE", "PEOPLE_IG_DIR"):
            os.environ.pop(k, None)
        self.tmp.cleanup()

    def find(self, name):
        return [p for p in self.P.values() if p["name"] == name]

    def test_same_mail_is_one_person_and_ocr_is_fixed(self):
        hanako = self.find("山田 花子")
        self.assertEqual(len(hanako), 1)
        h = hanako[0]
        self.assertEqual(h["company"], "株式会社サンプル放送")
        self.assertIn("card", h["relations"])
        self.assertIn("facebook", h["relations"])
        self.assertIn("instagram", h["relations"])  # mutual, matched by the handle in sns data
        self.assertEqual(h["titleSure"], "card")

    def test_same_name_other_company_waits_for_a_decision(self):
        self.assertEqual(len(self.find("佐藤 一郎")), 2)
        self.assertEqual(len(self.db["duplicates"]), 1)
        a, b = self.db["duplicates"][0]["a"], self.db["duplicates"][0]["b"]
        self.people.merge(a, b, "merge")
        db = self.people.read("people.json", {})
        sato = [p for p in db["people"].values() if p["name"] == "佐藤 一郎"]
        self.assertEqual(len(sato), 1)
        self.assertEqual(sato[0]["company"], "空想エアライン")  # the newest card
        self.assertEqual(len(sato[0]["roles"]), 2)
        self.assertEqual(db["duplicates"], [])

    def test_rows_without_a_name_go_to_check_and_examples_are_skipped(self):
        self.assertTrue(any(c["raw"] == "NO NAME" for c in self.db["check"]))
        self.assertFalse(any("記入例" in p["name"] for p in self.P.values()))

    def test_instagram_lists(self):
        by_ig = {p.get("ig"): p for p in self.P.values() if p.get("ig")}
        self.assertIn("mutual @test_account", by_ig["only_ig_person"]["igTie"])
        self.assertEqual(by_ig["only_ig_person"]["name"], "Only Person")  # the full name from the exporter CSV
        self.assertIn("follows you", by_ig["fan"]["igTie"])
        self.assertEqual(by_ig["lin.chen.ig"]["name"], "Lin Chen")  # joined to the Friends DB row by the full name
        self.assertIn("friend", by_ig["lin.chen.ig"]["relations"])

    def test_linkedin_facebook_and_eight(self):
        mai = self.find("Mai Nguyen")
        self.assertEqual(len(mai), 1)
        self.assertEqual(mai[0]["company"], "Saigon Example Co")
        self.assertEqual(mai[0]["titleSure"], "linkedin")
        self.assertEqual(mai[0]["fbSince"], "2017-07-14")
        self.assertIn("linkedin", mai[0]["relations"])
        ken = self.find("Ken Example")
        self.assertEqual(len(ken), 1)
        self.assertIn("messenger", ken[0]["relations"])  # a Facebook friend he messaged
        phone = self.find("Phone Only Person")[0]
        self.assertIn("phonebook", phone["relations"])
        self.assertTrue(phone["phones"])
        jiro = self.find("鈴木 次郎")[0]
        self.assertEqual(jiro["title"], "パートナー")  # the newer card (Eight, 2026)

    def test_catalog_has_no_names_or_contacts(self):
        text = "\n".join(self.people.catalog(self.db))
        for secret in ("山田", "佐藤", "hanako" + "@", "080-1111", "Kind and tidy", "Lin Chen"):
            self.assertNotIn(secret, text)
        self.assertIn("税理士", text)

    def test_ask_without_claude_matches_words(self):
        code, out = self.people.ask("税理士法人 創業支援", "help")
        self.assertEqual(code, 200)
        self.assertEqual(out["picks"][0]["person"]["name"], "鈴木 次郎")

    def test_xlsx_round_trip_and_sheet_edits_win(self):
        wb = self.people.workbook(self.db)
        book = self.people.xlsx_read(self.people.xlsx_write(wb))
        self.assertEqual([n for n, _ in wb], list(book))
        rows = book["People"]
        head = rows[0]
        jiro = next(r for r in rows if "鈴木 次郎" in r)
        jiro[head.index("Can help with")] = "Company set-up in Vietnam"
        jiro += [""] * (len(head) - len(jiro))
        dups = book["Duplicates"]
        dups[1] += [""] * (8 - len(dups[1]))
        dups[1][7] = "Not same"
        n = self.people.take_sheet_edits(book)
        self.assertEqual(n, 2)
        db = self.people._rebuild_from()
        self.assertEqual(next(p for p in db["people"].values() if p["name"] == "鈴木 次郎")["expertise"], "Company set-up in Vietnam")
        self.assertEqual(db["duplicates"], [])

    def test_edit_on_the_desk(self):
        pid = self.find("鈴木 次郎")[0]["id"]
        code, out = self.people.edit(pid, {"title": "Partner", "bogus": "x"})
        self.assertEqual(code, 200)
        self.assertEqual(out["person"]["title"], "Partner")
        self.assertEqual(out["person"]["titleSure"], "you")
        self.assertNotIn("bogus", self.people.read("edits.json", {})[pid])
        code, out = self.people.edit(pid, {"title": "Partner", "expertise": "Taxes"})  # the form sends every field
        self.assertEqual(list(self.people.read("edits.json", {})[pid]), ["title", "expertise"])
        other = self.find("山田 花子")[0]["id"]
        self.people.edit(other, {"title": "上級マネージャー", "expertise": "TV sales"})
        self.assertEqual(self.people.read("people.json", {})["people"][other]["titleSure"], "card")

    def test_forget_stays_forgotten(self):
        pid = self.find("鈴木 次郎")[0]["id"]
        self.people.forget(pid)
        db = self.people.sync(True)
        self.assertFalse(any(p["name"] == "鈴木 次郎" for p in db["people"].values()))

    def test_say_hi_once_a_week_and_not_now(self):
        h = self.people.home()["hi"]
        self.assertTrue(h)
        self.assertEqual(self.people.home()["hi"]["id"], h["id"])
        self.people.hi_action("notnow")
        self.assertIsNone(self.people.home()["hi"])
        self.assertIn(h["id"], self.people.read("settings.json", {})["notNow"])

    def test_names(self):
        p = self.people
        self.assertEqual(p.clean_name("5木村 佳生"), "木村 佳生")
        self.assertEqual(p.clean_name("宇賀神 勇太太"), "宇賀神 勇太")
        self.assertFalse(p.is_name("NO NAME"))
        self.assertFalse(p.is_name("#/"))
        self.assertTrue(p.is_name("Mai Nguyen"))
        self.assertEqual(p.split_mails("a" + "@x.co.jp / bad" + "@mynavijp")[1], ["bad" + "@mynavijp"])


    def test_reach(self):
        r = self.people.reach_info({"name": "Test Person", "ig": "test.person", "igTie": "mutual @me", "relations": ["instagram", "facebook"]},
                              {"test.person": "123"})
        self.assertEqual(r["reach"], "Instagram DM (mutual)")
        self.assertEqual(r["igUrl"], "https://www.instagram.com/test.person/")
        self.assertEqual(r["igId"], "123")
        self.assertIn("facebook.com/search/people/?q=Test%20Person", r["fbFind"])
        self.assertEqual(self.people.reach_info({"name": "A", "phones": ["携帯: 000"], "relations": ["card"]})["reach"], "Phone (mobile)")
        self.assertEqual(self.people.reach_info({"name": "A", "emails": ["x"], "relations": ["card"]})["reach"], "Email")
        self.assertEqual(self.people.reach_info({"name": "A", "relations": ["card"]})["reach"], "No way yet")


if __name__ == "__main__":
    unittest.main()
