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
            got = sorted(s[0] for s in aitatsuki._sources())
        finally:
            aitatsuki.SESSIONS = old
        self.assertEqual(got, ["a" * 32, "c" * 32])


class Say(unittest.TestCase):
    def test_needs_a_picked_voice(self):
        old = aitatsuki.VOICE_DIR
        aitatsuki.VOICE_DIR = tempfile.mkdtemp()
        try:
            self.assertEqual(aitatsuki.say("Hello", "en")[0], 409)
            self.assertEqual(aitatsuki.say("", "en")[0], 400)
        finally:
            aitatsuki.VOICE_DIR = old


if __name__ == "__main__":
    unittest.main()
