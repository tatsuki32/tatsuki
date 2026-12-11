"""Transcribe: the Blog mode — photos in the notes (notes.py) and the post a recording becomes (blogpost.py).
Run: python3 -m unittest desk.tests.test_transcribe_blog

Claude is not asked (TRANSCRIBE_BLOG_FAKE=1), the blog's folders are a temporary copy (DESK_BLOG_DIR) and
nothing is sent to tany.im: blog_admin.draft and blog_admin.api are replaced.
"""
import os
import shutil
import struct
import sys
import tempfile
import unittest
import zlib
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
BLOG_DIR = tempfile.mkdtemp(prefix='desk-blog-test-')
os.environ['DESK_BLOG_DIR'] = BLOG_DIR
os.environ['TRANSCRIBE_BLOG_FAKE'] = '1'
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'transcribe'))
sys.path.insert(0, os.path.dirname(HERE))

import notes  # noqa: E402
import blogpost  # noqa: E402


def png(w=40, h=30):
    raw = b''.join(b'\x00' + bytes([200, 80, 40]) * w for _ in range(h))
    chunk = lambda k, d: struct.pack('>I', len(d)) + k + d + struct.pack('>I', zlib.crc32(k + d) & 0xffffffff)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b'')


POST = """---
title: 見本の記事
slug: sample-post
date: 2026-11-01
lead: 見本。
---
今日は、俺がバザールで値切った話をする。マジで普通に高かったから、めちゃくちゃ粘った。
""" + 'バザールの話。' * 200


class BlogRecording(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix='desk-blogrec-')
        os.makedirs(os.path.join(BLOG_DIR, 'posts'), exist_ok=True)
        with open(os.path.join(BLOG_DIR, 'posts', 'sample-post.md'), 'w', encoding='utf-8') as f:
            f.write(POST)

    def tearDown(self):
        shutil.rmtree(self.folder, ignore_errors=True)

    def test_photo_note_is_a_clean_jpeg_with_caption(self):
        n = notes.add_photo(self.folder, png(), 'IMG_1.png', 12.3, 'バザール')
        self.assertEqual(n['kind'], 'photo')
        self.assertEqual(n['t'], 12.3)
        data = open(os.path.join(self.folder, 'photos', n['file']), 'rb').read()
        self.assertEqual(data[:2], b'\xff\xd8')
        self.assertNotIn(b'Exif', data[:4096])
        self.assertEqual(notes.set_text(self.folder, n['id'], '値切った所')['text'], '値切った所')
        self.assertIn('(photo 1) 値切った所', notes.notes_text(self.folder))
        self.assertIsNone(notes.set_text(self.folder, 999, 'x'))
        with self.assertRaises(ValueError):
            notes.add_photo(self.folder, b'not a photo', 'x.jpg', None)

    def test_samples_take_the_owners_posts(self):
        got = blogpost.samples('バザールで値切った')
        self.assertEqual(got[0][0], 'sample-post')

    def test_write_edit_versions_preview(self):
        notes.add_photo(self.folder, png(), 'a.png', 5, 'バザール')
        post = blogpost.write(self.folder, 'Blog test', '[00:00:01] バザールで値切った', '')
        self.assertIn('![バザール](img/p1.jpg)', post['body'])
        self.assertEqual(post['fields']['image'], 'img/p1.jpg')
        self.assertTrue(os.path.exists(os.path.join(self.folder, 'blog', 'img', 'p1.jpg')))
        self.assertEqual(blogpost.summary(self.folder), 'draft')
        saved = blogpost.save(self.folder, {'title': '直した題', 'slug': 'Bazaar Haggling!'}, post['body'] + '\n追記')
        self.assertEqual(saved['fields']['title'], '直した題')
        self.assertEqual(saved['fields']['slug'], 'bazaar-haggling')
        vs = blogpost.versions(self.folder)
        self.assertTrue(vs and vs[0]['why'] == 'edit')
        back = blogpost.restore(self.folder, vs[0]['id'])
        self.assertNotEqual(back['fields']['title'], '直した題')
        html = blogpost.preview(self.folder, 'abc')
        self.assertIn('/api/sessions/abc/blog/img/p1.jpg', html)
        again = blogpost.write(self.folder, 'Blog test', '[00:00:01] バザール', 'もっと毒を')
        self.assertIn('依頼：もっと毒を', again['body'])
        self.assertLessEqual(len(blogpost.versions(self.folder)), blogpost.KEEP_VERSIONS)

    def test_made_up_photos_are_dropped(self):
        fields, body = blogpost._from_answer({'body': '![x](photo:9)\n\n本文', 'cover': 9, 'slug': ''}, {1})
        self.assertNotIn('photo:9', body)
        self.assertEqual(fields['image'], 'img/p1.jpg')
        self.assertTrue(fields['slug'].startswith('blog-'))

    def test_send_then_queue_only_when_pressed(self):
        blogpost.write(self.folder, 'Blog test', '[00:00:01] 話', '')
        with self.assertRaises(blogpost.docs.DocError):
            blogpost.queue(self.folder)
        with mock.patch.object(blogpost.blog_admin, 'draft', return_value={'id': 'd1', 'url': 'u', 'photos': 0}) as d, \
                mock.patch.object(blogpost.blog_admin, 'api', return_value={'ok': True, 'slot': 1797000000000}) as a:
            st = blogpost.send(self.folder)
            self.assertEqual(st['draftId'], 'd1')
            self.assertEqual(d.call_args[0][2], '')
            self.assertEqual(blogpost.summary(self.folder), 'sent')
            blogpost.send(self.folder)
            self.assertEqual(d.call_args[0][2], 'd1')  # the same draft is rewritten
            st = blogpost.queue(self.folder)
            a.assert_called_with('POST', 'drafts/d1/queue', {})
            self.assertEqual(st['slot'], 1797000000000)
            self.assertEqual(blogpost.summary(self.folder), 'queued')


if __name__ == '__main__':
    unittest.main()
