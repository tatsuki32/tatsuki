"""AI Tatsuki voice training: which speaker in a room recording is him. No voice engine.

  python3 -m unittest desk.tests.test_aitatsuki_train
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import aitatsuki_train as at  # noqa: E402


class Who(unittest.TestCase):
    def test_one_speaker_must_hold_most_of_the_piece(self):
        diar = [[0, 5, "A"], [5, 10, "B"]]
        self.assertEqual(at._who(diar, 0.5, 4.5), "A")
        self.assertIsNone(at._who(diar, 3, 8))
        self.assertIsNone(at._who([], 0, 3))


class RoomPicks(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.old = (at.TRAIN, at.SESSIONS)
        at.TRAIN = os.path.join(self.d, "train")
        at.SESSIONS = os.path.join(self.d, "sessions")
        os.makedirs(at.TRAIN)

    def tearDown(self):
        at.TRAIN, at.SESSIONS = self.old

    def rec(self, sid, segs, diar):
        s = os.path.join(at.SESSIONS, sid)
        os.makedirs(os.path.join(s, "chunks"))
        with open(os.path.join(s, "chunks", "0.json"), "w") as f:
            json.dump(segs, f)
        with open(os.path.join(s, "diar.json"), "w") as f:
            json.dump(diar, f)

    def test_the_closer_speaker_is_him_only_when_clearly_closer(self):
        segs = [{"start": i * 10, "end": i * 10 + 4, "text": "話した言葉です"} for i in range(40)]
        diar = [[i * 10, i * 10 + 5, "A" if i % 2 else "B"] for i in range(40)]
        self.rec("aaaaaaaa11", segs, diar)
        self.rec("bbbbbbbb22", segs, diar)
        scores = {}
        for i in range(40):
            scores[f"rec-aaaaaaaa-{i:04d}.wav"] = 0.7 if i % 2 else 0.4   # A is him
            scores[f"rec-bbbbbbbb-{i:04d}.wav"] = 0.6 if i % 2 else 0.57  # too close to tell
        with open(os.path.join(at.TRAIN, "cand-scores.json"), "w") as f:
            json.dump({"scores": scores, "reference": [0.9]}, f)
        picks = at.room_picks()
        self.assertTrue(picks)
        self.assertTrue(all(p.startswith("rec-aaaaaaaa-") and int(p[-8:-4]) % 2 for p in picks))
        self.assertEqual(len(picks), 15)  # 20 of A, the lower quarter left out


if __name__ == "__main__":
    unittest.main()
