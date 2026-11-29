import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import mail_replied  # noqa: E402


class ThreadOf(unittest.TestCase):
    def test_web_link_decimal_becomes_api_hex(self):
        self.assertEqual(mail_replied.thread_of({"gmail_url": "https://mail.google.com/mail/?authuser=x#all/thread-f:1883003298765293694"}),
                         format(1883003298765293694, "x"))

    def test_thread_field_wins(self):
        self.assertEqual(mail_replied.thread_of({"thread": "abc/1a2b3c4d5e6f7a8b", "gmail_url": "#all/thread-f:1"}), "1a2b3c4d5e6f7a8b")

    def test_no_link(self):
        self.assertEqual(mail_replied.thread_of({"gmail_url": ""}), "")


if __name__ == "__main__":
    unittest.main()
