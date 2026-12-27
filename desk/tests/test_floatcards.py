"""python3 -m unittest desk.tests.test_floatcards  (from the repository root)"""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import floatcards as fc  # noqa: E402

MIN = 60000
NOW = int(datetime(2026, 12, 24, 10, 0).timestamp() * 1000)  # 10:00 on this Mac's clock, not night
QUIET = lambda now: ""


def card(cid, term, lang="ru", ja="意味", **kw):
    return {"id": cid, "term": term, "lang": lang, "meaning": {"ja": ja, "en": ""}, "status": "active", "ipa": "", **kw}


CARDS = [card("a", "дом"), card("b", "kato", "eo"), card("c", "Haus", "de"), card("d", "книга"),
         card("e", "nomeaning", ja=""), card("f", "gone", deleted=True), card("g", "house", "en"),
         card("h", "дом")]  # same word as "a": only one of them


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        fc.DIR = self.dir

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class Pick(Base):
    def test_needs_meaning_skips_deleted_and_duplicates(self):
        ids = {c["id"] for c in fc.candidates(CARDS)}
        self.assertEqual(ids, {"a", "b", "c", "d", "g"})

    def test_one_language_each_first(self):
        got = fc.pick(CARDS, {}, 3, now=NOW)
        self.assertEqual(len({c["lang"] for c in got}), 3)

    def test_language_filter(self):
        got = fc.pick(CARDS, {}, 3, langs=["ru"], now=NOW)
        self.assertEqual({c["id"] for c in got}, {"a", "d"})

    def test_ok_words_come_first_when_due_and_wait_otherwise(self):
        words = {"d": {"state": "learning", "step": 0, "due": NOW - 1}, "c": {"state": "learning", "step": 1, "due": NOW + MIN}}
        got = fc.pick(CARDS, words, 3, now=NOW)
        self.assertEqual(got[0]["id"], "d")
        self.assertNotIn("c", [x["id"] for x in got])

    def test_known_and_recently_shown_stay_out(self):
        words = {"a": {"state": "known"}, "b": {"lastShown": NOW - 10 * MIN}}
        ids = [x["id"] for x in fc.pick(CARDS, words, 5, now=NOW)]
        self.assertNotIn("a", ids)
        self.assertNotIn("b", ids)

    def test_fsrs_due_before_the_rest(self):
        cs = [card("x", "one", "en"), card("y", "two", "en", fsrs={"state": "review", "due": NOW - MIN, "reps": 3})]
        self.assertEqual(fc.pick(cs, {}, 1, now=NOW)[0]["id"], "y")


class Round(Base):
    def test_one_clock_for_every_surface(self):
        fc.put_settings({"count": 3, "groups": 1})
        first = fc.next_round(CARDS, "desk", now=NOW, quiet=QUIET)
        self.assertEqual(len(first["cards"]), 3)
        other = fc.next_round(CARDS, "chrome", now=NOW + 30000, quiet=QUIET)
        self.assertEqual(other["cards"], [])
        self.assertEqual(other["why"], "wait")
        later = fc.next_round(CARDS, "chrome", now=NOW + 2 * MIN, quiet=QUIET)
        self.assertTrue(later["cards"])
        self.assertTrue(set(x["id"] for x in later["cards"]).isdisjoint(x["id"] for x in first["cards"]))

    def test_quiet_and_off(self):
        self.assertEqual(fc.next_round(CARDS, now=NOW, quiet=lambda n: "night")["why"], "night")
        fc.put_settings({"on": False})
        self.assertEqual(fc.next_round(CARDS, now=NOW, quiet=QUIET)["why"], "off")
        self.assertTrue(fc.next_round(CARDS, now=NOW, quiet=QUIET, force=True)["cards"])

    def test_settings_are_cleaned(self):
        s = fc.put_settings({"every": 7, "seconds": 15, "count": 9, "langs": ["ru", 3, "eo"]})
        self.assertEqual((s["every"], s["seconds"], s["count"], s["langs"]), (2, 15, 3, ["eo", "ru"]))

    def test_today_counts(self):
        fc.put_settings({"count": 3, "groups": 1})
        fc.next_round(CARDS, now=NOW, quiet=QUIET)
        fc.act("a", "ok", "desk", now=NOW)
        fc.act("b", "known", "desk", now=NOW)
        t = fc.today(NOW)
        self.assertEqual((t["show"], t["ok"], t["known"]), (3, 1, 1))


class Turns(Base):
    def test_languages_take_turns(self):
        big = [card("e%d" % i, "vorto%d" % i, "eo") for i in range(50)] + [card(l + str(i), l + "word" + str(i), l)
                                                                   for l in ("ru", "sr", "de", "en") for i in range(2)]
        fc.put_settings({"count": 3, "groups": 1})
        seen = []
        for i in range(2):
            r = fc.next_round(big, "desk", now=NOW + i * 2 * MIN, quiet=QUIET)
            self.assertEqual(len({c["lang"] for c in r["cards"]}), len(r["cards"]))
            seen.append({c["lang"] for c in r["cards"]})
        self.assertEqual(seen[0] | seen[1], {"eo", "ru", "sr", "de", "en"})  # all five within two rounds

    def test_every_third_round_cheers(self):
        fc.put_settings({"count": 3, "groups": 1})
        many = [card("m%d" % i, "w%d" % i, ("eo", "ru", "en")[i % 3]) for i in range(30)]
        rs = [fc.next_round(many, "desk", now=NOW + i * 2 * MIN, quiet=QUIET) for i in range(3)]
        self.assertNotIn("cheer", rs[0])
        self.assertNotIn("cheer", rs[1])
        self.assertIn("cheer", rs[2])
        self.assertEqual(rs[2]["cheer"]["today"], rs[2]["cheer"]["month"])
        self.assertEqual(rs[2]["cheer"]["today"], 9)


class Groups(Base):
    def test_eighteen_words_three_languages_per_popup(self):
        big = [card("%s%d" % (l, i), "%sw%d" % (l, i), l) for l in ("eo", "ru", "en", "tok", "de", "sr")
               for i in range(40 if l == "eo" else 6)]
        fc.put_settings({"groups": 6})
        r = fc.next_round(big, "mac", now=NOW, quiet=QUIET)
        self.assertEqual((len(r["cards"]), r["per"]), (18, 3))
        for g in range(6):
            chunk = r["cards"][g * 3:g * 3 + 3]
            self.assertEqual(len({c["lang"] for c in chunk}), 3)
        langs = [c["lang"] for c in r["cards"]]
        self.assertEqual({l: langs.count(l) for l in set(langs)}, {l: 3 for l in ("eo", "ru", "en", "tok", "de", "sr")})


class Fill(Base):
    def test_ipa_from_spelling(self):
        self.assertEqual(fc.ipa_for("ĉevalo", "eo"), "tʃeˈvalo")
        self.assertEqual(fc.ipa_for("Ĝis revido", "eo"), "dʒis reˈvido")
        self.assertEqual(fc.ipa_for("kompreni", "eo"), "komˈpreni")
        self.assertEqual(fc.ipa_for("parolas", "eo"), "paˈrolas")
        self.assertEqual(fc.ipa_for("toki pona", "tok"), "ˈtoki ˈpona")
        self.assertEqual(fc.ipa_for("house", "en"), "")

    def test_fill_pass_only_asks_for_what_is_missing(self):
        cs = [card("p", "kato", "eo", ja="猫"), card("q", "house", "en", ja="", meaning_en=""),
              {**card("r", "Saluton", "eo", ja=""), "meaning": {"ja": "", "en": "Hello"}}]
        asked = []

        def ask(items):
            asked.extend(x["id"] for x in items)
            return {x["id"]: {"ipa": "ˈhaʊs", "ja": "こんにちは", "def": "a word you say when you meet someone", "pos": "interjection"}
                    for x in items}
        cs[1]["meaning"] = {"ja": "", "en": "house"}
        self.assertEqual(fc.fill_pass(cs, ask=ask), 3)
        self.assertEqual(sorted(asked), ["p", "q", "r"])  # every word needs a definition
        self.assertEqual(fc.fill_pass(cs, ask=ask), 0)  # never asked twice
        pub = fc.public(cs[2], None, fc._fill())
        self.assertEqual((pub["meaning"], pub["meaningEn"], pub["ipa"]), ("こんにちは", "Hello", "saˈluton"))
        self.assertEqual((pub["def"], pub["pos"]), ("a word you say when you meet someone", "interjection"))
        self.assertEqual(pub["other"], {})

    def test_other_meaning_is_kept_and_old_entries_are_asked_again(self):
        cs = [card("co", "company", "en", ja="会社")]
        with open(os.path.join(self.dir, "fill.json"), "w") as f:  # filled before `other` existed
            f.write('{"co": {"ipa": "ˈkʌmpəni", "ja": "会社", "def": "a business", "pos": "noun"}}')

        def ask(items):
            return {"co": {"ipa": "ˈkʌmpəni", "ja": "会社", "def": "a business", "pos": "noun",
                           "other": fc._other({"pos": "noun", "def": "being with other people", "ja": "仲間、一緒にいること"})}}
        self.assertEqual(fc.fill_pass(cs, ask=ask), 1)
        pub = fc.public(cs[0], None, fc._fill())
        self.assertEqual(pub["other"]["ja"], "仲間、一緒にいること")
        self.assertTrue(pub["voice"])
        self.assertEqual(fc._other({"pos": "", "def": "", "ja": ""}), {})


class Tip(Base):
    def test_lesson_tip_is_not_the_meaning(self):
        c = {**card("t", "mouth", "en"), "meaning": {"ja": "発音：舌を前歯で挟んで", "en": ""}}
        pub = fc.public(c, None, {"t": {"ja": "口", "def": "the opening in your face", "ipa": "maʊθ", "pos": "noun"}})
        self.assertEqual((pub["meaning"], pub["tip"]), ("口", "発音：舌を前歯で挟んで"))


class Act(Base):
    def test_ok_steps_then_done(self):
        code, w = fc.act("a", "ok", now=NOW)
        self.assertEqual((code, w["state"], w["step"], w["due"]), (200, "learning", 0, NOW + 10 * MIN))
        for _ in range(len(fc.STEPS) - 1):
            _, w = fc.act("a", "ok", now=NOW)
        self.assertEqual(w["step"], len(fc.STEPS) - 1)
        _, w = fc.act("a", "ok", now=NOW)
        self.assertEqual(w["state"], "done")

    def test_known_and_bad(self):
        self.assertEqual(fc.act("a", "known", now=NOW)[1]["state"], "known")
        self.assertEqual(fc.act("a", "delete", now=NOW)[0], 400)


class Grades(Base):
    def test_where_each_answer_starts(self):
        for g, step in (("new", 0), ("seen", 2), ("mostly", 4)):
            _, w = fc.act(g, g, now=NOW)
            self.assertEqual((w["state"], w["step"], w["due"]), ("learning", step, NOW + fc.STEPS[step] * 1000))
        self.assertEqual(fc.act("k", "know", now=NOW)[1]["state"], "known")

    def test_answers_on_a_word_that_comes_back(self):
        fc.act("x", "mostly", now=NOW)                        # step 4
        self.assertEqual(fc.act("x", "mostly", now=NOW)[1]["step"], 5)  # better: one step up
        self.assertEqual(fc.act("x", "seen", now=NOW)[1]["step"], 2)    # forgot again: back to 4 hours
        self.assertEqual(fc.act("x", "seen", now=NOW)[1]["step"], 2)
        self.assertEqual(fc.act("x", "new", now=NOW)[1]["step"], 0)     # lost it: start over
        self.assertEqual(fc.act("x", "seen", now=NOW)[1]["step"], 1)

    def test_mostly_climbs_out(self):
        for _ in range(len(fc.STEPS) - 4):
            fc.act("y", "mostly", now=NOW)
        self.assertEqual(fc.act("y", "mostly", now=NOW)[1]["state"], "done")
        cs = [card("y", "дом"), card("z", "kato", "eo")]
        self.assertEqual([c["id"] for c in fc.pick(cs, fc._read("words.json", {}), 3, now=NOW + 365 * 86400000)], ["z"])
        self.assertEqual(fc.learned_count(), 1)

    def test_answers_count_today(self):
        fc.act("a", "seen", now=NOW)
        fc.act("b", "know", now=NOW)
        self.assertEqual(fc.today(NOW)["ok"], 1)
        self.assertEqual(fc.today(NOW)["known"], 1)

    def test_voice_for_the_languages_it_can_speak(self):
        self.assertEqual(fc.speak("toki", "tok")[0], 400)  # Toki Pona: no voice anywhere
        self.assertEqual(fc.speak_card(CARDS, "nope")[0], 404)
        self.assertFalse(fc.public(card("t", "toki", "tok"))["voice"])
        for lang in ("eo", "sr", "sw", "ky", "tg", "de", "es", "fr", "pt", "id", "vi", "zh", "hi", "ar"):
            self.assertTrue(fc.public(card("x", "w", lang))["voice"], lang)


class Phone(Base):
    def test_pool_is_the_desks_order_and_marks_nothing(self):
        fc.act("d", "ok", now=NOW - 11 * MIN)        # an OK word whose time has come goes first
        fc.act("g", "known", now=NOW)                # never again
        p = fc.phone_pool(CARDS, now=NOW)
        ids = [c["id"] for c in p["cards"]]
        self.assertEqual((p["on"], p["every"], ids[0]), (True, 2, "d"))
        self.assertEqual(sorted(ids), ["a", "b", "c", "d"])
        self.assertTrue({"term", "lang", "ipa", "meaning", "def", "pos"} <= set(p["cards"][0]))
        self.assertNotIn("lastShown", fc._read("words.json", {}).get("a", {}))

    def test_pool_is_empty_when_the_feature_is_off(self):
        fc.put_settings({"on": False})
        self.assertEqual(fc.phone_pool(CARDS, now=NOW), {"on": False, "every": 2, "cards": []})

    def test_what_the_phone_did_comes_back(self):
        n = fc.phone_acts([{"c": "a", "a": "show", "at": NOW - 5 * MIN}, {"c": "a", "a": "ok", "at": NOW - 4 * MIN},
                           {"c": "b", "a": "show", "at": NOW - 5 * MIN}, {"c": "b", "a": "known", "at": NOW - 4 * MIN},
                           {"c": "c", "a": "show"}, {"c": "bad id!", "a": "ok"}, {"c": "c", "a": "delete"}, "junk"], now=NOW)
        w = fc._read("words.json", {})
        self.assertEqual(n, 5)
        self.assertEqual((w["a"]["state"], w["a"]["due"], w["a"]["lastShown"]), ("learning", NOW - 4 * MIN + 10 * MIN, NOW - 5 * MIN))
        self.assertEqual((w["b"]["state"], w["c"]["lastShown"], w["c"]["shows"]), ("known", NOW, 1))
        ids = [c["id"] for c in fc.phone_pool(CARDS, now=NOW)["cards"]]
        self.assertEqual(sorted(ids), ["d", "g"])  # a waits for its step, b is known, c was just shown

    def test_the_phone_sends_the_four_answers(self):
        fc.phone_acts([{"c": "a", "a": "seen", "at": NOW}, {"c": "b", "a": "mostly", "at": NOW},
                       {"c": "d", "a": "know", "at": NOW}], now=NOW)
        w = fc._read("words.json", {})
        self.assertEqual((w["a"]["step"], w["b"]["step"], w["d"]["state"]), (2, 4, "known"))


class Calls(unittest.TestCase):
    CHROME = ["com.google.Chrome.helper"]

    def test_meet_and_zoom_keep_the_words_away(self):
        self.assertTrue(fc.call_now(False, ["meet.google.com"], [], False))
        self.assertTrue(fc.call_now(False, ["app.zoom.us"], [], False))
        self.assertTrue(fc.call_now(False, [], ["us.zoom.xos"], False))
        self.assertTrue(fc.call_now(False, [], [], True))

    def test_another_tab_during_the_call(self):
        self.assertTrue(fc.call_now(True, ["docs.google.com"], self.CHROME, False))
        self.assertFalse(fc.call_now(True, ["docs.google.com"], [], False))

    def test_everything_else_shows(self):
        self.assertFalse(fc.call_now(False, ["meetup.com"], self.CHROME, False))
        self.assertFalse(fc.call_now(False, [], ["com.apple.FaceTime"], False))
        self.assertFalse(fc.call_now(True, ["nativecamp.net", "meet.google.com"], self.CHROME, False))


class Night(unittest.TestCase):
    def test_bedtime_to_half_past_four(self):
        at = 21 * 60 + 30
        self.assertTrue(fc.is_night(datetime(2026, 12, 24, 22, 0), at))
        self.assertTrue(fc.is_night(datetime(2026, 12, 24, 4, 29), at))
        self.assertFalse(fc.is_night(datetime(2026, 12, 24, 4, 30), at))
        self.assertFalse(fc.is_night(datetime(2026, 12, 24, 21, 29), at))


if __name__ == "__main__":
    unittest.main()
