"""5-minute summaries of a call: which blocks are due, and what goes to the room (fake cloud, fake whisper, fake Claude)."""
import base64
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import call_summary as cs  # noqa: E402

FF = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "omnivoice", "engine", "gsv", "bin", "ffmpeg")


class CallSummary(unittest.TestCase):
    def test_due_blocks(self):
        self.assertEqual(cs.due_blocks({"n": 9}, []), [])
        self.assertEqual(cs.due_blocks({"n": 25}, [0]), [1])

    def test_clean_lines(self):
        self.assertEqual(cs.clean_lines("Sure!\n- a\n- b\n- c\n- d"), "- a\n- b\n- c")

    @unittest.skipUnless(os.path.exists(FF), "no ffmpeg")
    def test_one_block_goes_to_the_room(self):
        tmp = tempfile.mkdtemp()
        try:
            wav = os.path.join(tmp, "t.webm")
            os.system(f'"{FF}" -loglevel error -f lavfi -i sine=d=310 -c:a libopus "{wav}"')
            data = open(wav, "rb").read()
            sent = []

            def relay(m, path, body=None):
                if m == "GET":
                    seq = int(path.rsplit("/", 1)[1])
                    return {"b64": base64.b64encode(data).decode()} if seq == 0 else {"b64": ""}
                sent.append((path, body))
                return {}
            rec = {"id": "rec12345", "n": 10, "mime": "audio/webm"}
            out = cs.summarize("r" + "c" * 16, rec, relay, FF, lambda p: "We agreed to ship the app on Friday and Ken checks the numbers.",
                               tmp, ask_fn=lambda t: "- Ship the app on Friday\n- Ken checks the numbers")
            self.assertEqual(len(out), 1)
            self.assertEqual(sent[0][1]["from"], 0)
            self.assertEqual(sent[0][1]["to"], 5)
            self.assertEqual(cs.summarize("r" + "c" * 16, rec, relay, FF, lambda p: "x" * 50, tmp, ask_fn=lambda t: "- y"), [])  # once only
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
