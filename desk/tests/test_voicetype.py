"""Voice Type (desk/app/voicetype.swift): the app's own pure checks, and the setup script's safety rules.

The Swift checks run only where swiftc is installed (the Mac). Keys, the microphone and typing need a person.
"""
import os
import shutil
import subprocess
import tempfile
import sys
import unittest
from unittest import mock

DESK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, DESK)
import voicetype_tidy  # noqa: E402
SRC = os.path.join(DESK, "app", "voicetype.swift")
SETUP = os.path.join(DESK, "voicetype-setup.sh")


class VoiceTypeSetup(unittest.TestCase):
    def setUp(self):
        self.sh = open(SETUP, encoding="utf-8").read()

    def test_builds_only_when_missing(self):
        # rebuilding drops macOS's Microphone and Accessibility permissions
        self.assertIn('[ "${1:-}" = "--rebuild" ] || [ ! -x "$APP/Contents/MacOS/TatsukiVoiceType" ]', self.sh)

    def test_uninstall_and_login(self):
        self.assertIn("--uninstall", self.sh)
        self.assertIn("<key>RunAtLoad</key><true/>", self.sh)

    def test_called_from_setup_mac(self):
        s = open(os.path.join(DESK, "setup-mac.sh"), encoding="utf-8").read()
        self.assertIn('bash "$DESK/voicetype-setup.sh" ||', s)
        self.assertIn('bash "$DESK/voicetype-setup.sh" --uninstall', s)


class VoiceTypeSource(unittest.TestCase):
    def setUp(self):
        self.src = open(SRC, encoding="utf-8").read()

    def test_server_stays_on_this_mac(self):
        self.assertIn('"--host", "127.0.0.1"', self.src)
        self.assertNotIn("0.0.0.0", self.src)

    def test_no_audio_file_is_written(self):
        # the recording lives in memory only; the only file the app writes is its log
        self.assertNotIn("audio.pcm", self.src)
        self.assertEqual(self.src.count(".write(to:"), 1)

    def test_password_fields_are_skipped(self):
        self.assertIn("IsSecureEventInputEnabled()", self.src)

    def test_only_the_words_go_to_the_desk(self):
        self.assertIn('withJSONObject: ["text": text, "lang": lang]', self.src)
        self.assertIn("http://127.0.0.1:4747/api/voicetype/tidy", self.src)

    @unittest.skipUnless(shutil.which("swiftc"), "swiftc is only on the Mac")
    def test_selftest(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = os.path.join(tmp, "vt")
            subprocess.run(["swiftc", "-framework", "Cocoa", "-framework", "Carbon", "-framework", "AVFoundation",
                            SRC, "-o", exe], check=True, capture_output=True, timeout=600)
            r = subprocess.run([exe, "--selftest"], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("selftest ok", r.stdout)


class Tidy(unittest.TestCase):
    def ask(self, answer, text="えーと、金曜にずらしたいんだよね"):
        with mock.patch.object(voicetype_tidy, "ask", return_value=answer):
            return voicetype_tidy.handle("tidy", {"text": text, "lang": "ja"})

    def test_keeps_lines_and_drops_marks(self):
        self.assertEqual(self.ask("**金曜**にします。\r\n\n\n\n1. 理由\x1b"), (200, {"text": "金曜にします。\n\n1. 理由"}))

    def test_an_answer_instead_of_a_rewrite_is_refused(self):
        self.assertEqual(self.ask("あ" * 500)[0], 503)
        self.assertEqual(self.ask("  ")[0], 503)

    def test_bad_input(self):
        self.assertEqual(self.ask("x", text=" ")[0], 503)
        self.assertEqual(self.ask("x", text="あ" * 20000)[0], 503)
        self.assertEqual(voicetype_tidy.handle("other", {})[0], 404)

    def test_claude_failing_is_an_error_not_a_crash(self):
        bad = subprocess.CompletedProcess([], 1, stdout="", stderr="")
        with mock.patch.object(voicetype_tidy.claude_max, "cli", return_value="claude"), \
                mock.patch.object(voicetype_tidy.claude_max, "environment", return_value={}), \
                mock.patch.object(voicetype_tidy.subprocess, "run", return_value=bad):
            self.assertEqual(voicetype_tidy.handle("tidy", {"text": "テスト"})[0], 503)
        with mock.patch.object(voicetype_tidy.claude_max, "cli", return_value=None):
            self.assertEqual(voicetype_tidy.handle("tidy", {"text": "テスト"})[0], 503)


if __name__ == "__main__":
    unittest.main()
