"""The move from Scrapbox: links, and nothing with a place in it goes out. Made-up bytes only."""
import os
import struct
import tempfile
import unittest
import zlib
from unittest import mock

from desk import scrapbox_import as s

TIFF_GPS = b"MM\0*\0\0\0\x08\0\x02" + b"\x01\x12\0\x03\0\0\0\x01\0\x06\0\0" + b"\x88\x25\0\x04\0\0\0\x01\0\0\0\x26" + b"\0\0\0\0"


def jpeg(extra=b""):
    seg = b"Exif\0\0" + TIFF_GPS
    return b"\xff\xd8\xff\xe1" + struct.pack(">H", len(seg) + 2) + seg + b"\xff\xda\0\x04ab" + b"picture\xff\0data\xff\xd9" + extra


def png():
    def chunk(k, d):
        return struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", b"x" * 13) + chunk(b"eXIf", TIFF_GPS) + chunk(b"iTXt", b"XML exif:GPSAltitude") + chunk(b"IDAT", b"pix\xa9xyz") + chunk(b"IEND", b"")


class Place(unittest.TestCase):
    def test_jpeg_and_png_lose_the_place_and_keep_the_picture(self):
        for b, keep in ((jpeg(jpeg()), b"picture\xff\0data"), (png(), b"pix\xa9xyz")):
            self.assertTrue(s.has_place(b))
            c = s.prepare(b)
            self.assertFalse(s.has_place(c))
            self.assertIn(keep, c)
        self.assertIn(b"\x01\x12\0\x03\0\0\0\x01\0\x06", s.prepare(jpeg()), "the way up is kept")

    def test_others_with_a_place_are_held(self):
        self.assertIsNone(s.prepare(b"RIFF....WEBPVP8XEXIF\0\0\0\x20" + TIFF_GPS))
        self.assertIsNone(s.prepare(b"\0\0\0\x18ftypmp42 \xa9xyz(place)"))
        self.assertIsNone(s.prepare(b"\xff\xd8broken"))
        self.assertEqual(s.prepare(b"# notes"), b"# notes")


class Hold(unittest.TestCase):
    def test_a_held_file_is_never_sent_again_or_linked(self):
        u = "https://scrapbox.io/files/" + "a" * 24 + ".png"
        with tempfile.TemporaryDirectory() as d, mock.patch.object(s, "DIR", d), mock.patch.object(s, "FLOG", os.path.join(d, "f.jsonl")):
            s.flog({"url": u, "status": "hold"})
            s.flog({"url": u.replace("a", "b"), "status": "ok", "to": "/files/x"})  # never checked
            with mock.patch.object(s, "file_urls", return_value={u: ("a" * 24, "png")}), mock.patch.object(s, "_get") as get, mock.patch.object(s, "api") as api:
                s.files("p")
                s.relink()
            get.assert_not_called()
            api.assert_not_called()


class Links(unittest.TestCase):
    def test_links(self):
        names = {"a": {"x": "x（a）"}, "b": {"y": "y"}}
        self.assertEqual(s.convert(["[x] #x [/b/y] `[x]` [* x]"], "a", names), ["[x（a）] #x（a） [y] `[x]` [* x]"])


if __name__ == "__main__":
    unittest.main()
