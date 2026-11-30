import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["MUSIC_DIR"] = tempfile.mkdtemp()
import music  # noqa: E402


def page(title, dur=200, lic="CC0", artist="Someone", mime="application/ogg", ders=("mp3",)):
    return {"title": title, "videoinfo": [{
        "duration": dur, "mime": mime, "url": "https://upload.wikimedia.org/x/" + title,
        "descriptionurl": "https://commons.wikimedia.org/wiki/" + title,
        "extmetadata": {"Artist": {"value": "<a href='x'>%s</a>" % artist}, "LicenseShortName": {"value": lic}},
        "derivatives": [{"transcodekey": k, "src": "https://upload.wikimedia.org/t/%s.%s" % (title, k)} for k in ders]}]}


class Pick(unittest.TestCase):
    def test_keeps_free_credited_songs_with_mp3(self):
        got = music.pick([page("File:Song_one.ogg")])
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["title"], "Song one")
        self.assertEqual(got[0]["author"], "Someone")
        self.assertTrue(got[0]["src"].endswith(".mp3"))

    def test_drops_what_is_not_usable(self):
        bad = [page("File:Short.ogg", dur=20), page("File:Long.ogg", dur=4000), page("File:Nc.ogg", lic="CC BY-NC 4.0"),
               page("File:Nobody.ogg", artist=""), page("File:NoMp3.ogg", ders=()), page("File:LL-Q1 (eng)-x-jazz.wav"),
               page("File:Tune.mid"), page("File:Pronunciation of jazz.ogg")]
        self.assertEqual(music.pick(bad), [])

    def test_mp3_original_is_used_directly(self):
        got = music.pick([page("File:Direct.mp3", mime="audio/mpeg", ders=())])
        self.assertEqual(got[0]["src"], "https://upload.wikimedia.org/x/File:Direct.mp3")


class Daily(unittest.TestCase):
    def test_three_songs_a_day_two_countries_one_past(self):
        calls = []
        countries, past = music.places()
        self.assertGreaterEqual(len(countries), 199)
        self.assertGreaterEqual(len(past), 30)

        def fake_take(d, genre, queries, n, log, extra=None, words=None):
            calls.append((genre, extra["country"]))
            if extra["country"] == countries[0][0]:
                return 0  # nothing usable: passed over
            d["tracks"].append({"id": "c:" + extra["country"], "genre": genre, **extra})
            music.save(d)
            return 1
        old = music._take
        music._take = fake_take
        try:
            d = music.daily(log=lambda *a: None)
            self.assertEqual(calls, [("folk", countries[0][0]), ("folk", countries[1][0]), ("folk", countries[2][0]),
                                     ("past", past[0][0])])
            self.assertEqual(d["daily"]["got"], 3)
            self.assertEqual((d["daily"]["nextC"], d["daily"]["nextP"]), (3, 1))
            self.assertTrue(all(t.get("past") for t in d["tracks"] if t["genre"] == "past"))
            music.daily(log=lambda *a: None)  # same day: nothing more
            self.assertEqual(len(calls), 4)
        finally:
            music._take = old


if __name__ == "__main__":
    unittest.main()
