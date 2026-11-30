"""AI Tatsuki step 1: finding clips of Tatsuki's own voice. Synthetic audio only.

  python3 -m unittest desk.tests.test_aitatsuki
"""
import json
import math
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import aitatsuki  # noqa: E402

RATE = aitatsuki.RATE


def pcm(parts):
    """parts: [(seconds, amplitude)] -> 16 kHz 16-bit mono bytes of a 200 Hz tone (0 = silence)."""
    out = bytearray()
    for sec, amp in parts:
        for i in range(int(sec * RATE)):
            out += struct.pack("<h", int(amp * math.sin(2 * math.pi * 200 * i / RATE)))
    return bytes(out)


class Windows(unittest.TestCase):
    def levels(self, raw):
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(raw)
        try:
            return aitatsuki._levels(f.name)
        finally:
            os.unlink(f.name)

    def test_finds_the_spoken_stretch(self):
        rms, peak = self.levels(pcm([(10, 30), (10, 8000), (10, 30)]))
        got = aitatsuki.windows(rms, peak, clip=8)
        self.assertTrue(got)
        start = got[0][1] // 10
        self.assertGreaterEqual(start, 9)
        self.assertLessEqual(start + 8, 21)

    def test_skips_clipping_and_silence(self):
        rms, peak = self.levels(pcm([(10, 30), (10, 32767), (10, 30)]))
        self.assertEqual(aitatsuki.windows(rms, peak, clip=8), [])

    def test_skips_when_the_other_side_talks(self):
        rms, peak = self.levels(pcm([(5, 30), (12, 8000), (5, 30)]))
        other, _ = self.levels(pcm([(5, 30), (12, 8000), (5, 30)]))
        self.assertEqual(aitatsuki.windows(rms, peak, other, clip=8), [])


class Sources(unittest.TestCase):
    def test_only_mic_and_meeting_recordings(self):
        d = tempfile.mkdtemp()
        rows = {"a" * 32: {"mode": "meeting"}, "b" * 32: {"mode": "inperson"}, "c" * 32: {}, "d" * 32: {"mode": "mic", "status": "recording"}}
        for sid, meta in rows.items():
            os.makedirs(os.path.join(d, sid))
            json.dump({"source": "recording", "status": "done", **meta}, open(os.path.join(d, sid, "meta.json"), "w"))
            open(os.path.join(d, sid, "audio.pcm"), "wb").write(b"\0\0")
        old = aitatsuki.SESSIONS
        aitatsuki.SESSIONS = d
        try:
            got = sorted(s[1] for s in aitatsuki._sources() if s[0] == "rec")
        finally:
            aitatsuki.SESSIONS = old
        self.assertEqual(got, ["a" * 32, "c" * 32])


class Files(unittest.TestCase):
    def setUp(self):
        self.old = (aitatsuki.DATA, aitatsuki.SRC_DIR, aitatsuki.SESSIONS, aitatsuki.start_scan)
        aitatsuki.DATA = tempfile.mkdtemp()
        aitatsuki.SRC_DIR = os.path.join(aitatsuki.DATA, "sources")
        aitatsuki.SESSIONS = os.path.join(aitatsuki.DATA, "none")
        aitatsuki.start_scan = lambda: None

    def tearDown(self):
        aitatsuki.DATA, aitatsuki.SRC_DIR, aitatsuki.SESSIONS, aitatsuki.start_scan = self.old

    def test_a_file_becomes_a_source_once(self):
        import io
        raw = aitatsuki._wav(pcm([(8, 30), (22, 8000), (8, 30)]))
        code, out = aitatsuki.add_file(io.BytesIO(raw), len(raw), "my video.wav")
        self.assertEqual(code, 200)
        self.assertTrue(out["added"])
        self.assertEqual([f["name"] for f in out["files"]], ["my video.wav"])
        self.assertFalse(aitatsuki.add_file(io.BytesIO(raw), len(raw), "again.wav")[1]["added"])
        found = aitatsuki.scan(transcribe=False)
        self.assertTrue(found and found[0]["kind"] == "file")
        self.assertEqual(aitatsuki.remove_file(out["files"][0]["id"])[1]["files"], [])

    def test_not_sound(self):
        import io
        self.assertEqual(aitatsuki.add_file(io.BytesIO(b"hello"), 5, "a.txt")[0], 415)

    def test_length(self):
        self.assertEqual(aitatsuki.set_length(30)[0], 400)
        self.assertEqual(aitatsuki.set_length(12)[1]["settings"]["length"], 12)


class Settings(unittest.TestCase):
    def test_keys_are_kept_and_steps_checked(self):
        old = aitatsuki.DATA
        aitatsuki.DATA = tempfile.mkdtemp()
        try:
            aitatsuki._write_json(os.path.join(aitatsuki.DATA, "settings.json"), {"model": "deep", "cap": 3})
            aitatsuki.set_length(12)
            self.assertEqual(aitatsuki.set_steps(5)[0], 400)
            aitatsuki._warm["at"] = 1e12  # no warming in a test
            self.assertEqual(aitatsuki.set_steps(6)[1]["settings"], {"length": 12, "steps": 6, "engine": "omni"})
            saved = aitatsuki._read_json(os.path.join(aitatsuki.DATA, "settings.json"), {})
            self.assertEqual((saved["model"], saved["cap"]), ("deep", 3))
        finally:
            aitatsuki.DATA = old


class Say(unittest.TestCase):
    def test_needs_a_picked_voice(self):
        old = aitatsuki.VOICE_DIR
        aitatsuki.VOICE_DIR = tempfile.mkdtemp()
        try:
            self.assertEqual(aitatsuki.say("Hello", "en")[0], 409)
            self.assertEqual(aitatsuki.say("", "en")[0], 400)
            self.assertEqual(aitatsuki.filler("ja")[0], 404)
        finally:
            aitatsuki.VOICE_DIR = old


class RecordMine(unittest.TestCase):
    def test_unknown_recording(self):
        self.assertEqual(aitatsuki.use_recording("nope")[0], 404)
        self.assertEqual(aitatsuki.use_recording("0" * 32)[0], 404)


if __name__ == "__main__":
    unittest.main()
