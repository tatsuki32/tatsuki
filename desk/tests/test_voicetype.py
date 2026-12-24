"""Voice Type (desk/app/voicetype.swift): the app's own pure checks, and the setup script's safety rules.

The Swift checks run only where swiftc is installed (the Mac). Keys, the microphone and typing need a person.
"""
import os
import shutil
import subprocess
import tempfile
import unittest

DESK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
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

    @unittest.skipUnless(shutil.which("swiftc"), "swiftc is only on the Mac")
    def test_selftest(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = os.path.join(tmp, "vt")
            subprocess.run(["swiftc", "-framework", "Cocoa", "-framework", "Carbon", "-framework", "AVFoundation",
                            SRC, "-o", exe], check=True, capture_output=True, timeout=600)
            r = subprocess.run([exe, "--selftest"], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("selftest ok", r.stdout)


if __name__ == "__main__":
    unittest.main()
