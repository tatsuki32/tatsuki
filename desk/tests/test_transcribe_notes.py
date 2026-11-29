"""Transcribe: notes and links added while recording (desk/transcribe/notes.py) and how they reach the minutes.
Run: python3 -m unittest desk.tests.test_transcribe_notes

No page is fetched from the internet: the reading of a link is replaced, and the address checks use fixed answers.
"""
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'transcribe'))
sys.path.insert(0, os.path.dirname(HERE))
os.environ.setdefault('MINUTES_DIR', tempfile.mkdtemp(prefix='desk-minutes-test-'))
os.environ.setdefault('MINUTES_FAKE', '1')

import notes  # noqa: E402
import minutes  # noqa: E402

PAGE = b'''<!doctype html><html><head><title>Pricing plan</title><style>.x{}</style></head>
<body><nav>Home About</nav><h1>Plans</h1><p>The Pro plan is 4 dollars a month.</p><script>alert(1)</script></body></html>'''


class Page(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.end_headers()
        self.wfile.write(PAGE)


class Notes(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_add_keeps_the_time_and_finds_the_links(self):
        n = notes.add(self.dir, 'Look at https://example.com/plan, and the deck https://docs.google.com/presentation/d/' + 'x' * 30 + '/edit。', 75.36)
        self.assertEqual(n['t'], 75.4)
        self.assertEqual([l['url'] for l in n['links']], ['https://example.com/plan',
                                                         'https://docs.google.com/presentation/d/' + 'x' * 30 + '/edit'])
        self.assertEqual({l['state'] for l in n['links']}, {'reading'})
        with self.assertRaises(ValueError):
            notes.add(self.dir, '   ', 1)

    def test_notes_added_after_the_recording_are_marked_later(self):
        notes.add(self.dir, 'during', 30)
        later = notes.add(self.dir, 'x' * 30000, None)  # a long pasted text after the recording
        self.assertIsNone(later['t'])
        text = notes.notes_text(self.dir)
        self.assertLess(text.index('[00:00:30] during'), text.index('[added later] xxx'))
        self.assertIn('x' * 30000, text)
        with self.assertRaises(ValueError):
            notes.add(self.dir, 'y' * (notes.NOTE_MAX + 1), None)

    def test_removed_notes_are_not_shown_or_sent(self):
        a = notes.add(self.dir, 'keep this', 1)
        b = notes.add(self.dir, 'drop this', 2)
        self.assertTrue(notes.remove(self.dir, b['id']))
        self.assertEqual([n['text'] for n in notes.public(notes.load(self.dir))], ['keep this'])
        text = notes.notes_text(self.dir)
        self.assertIn('[00:00:01] keep this', text)
        self.assertNotIn('drop this', text)
        self.assertEqual(notes.notes_text(tempfile.mkdtemp()), '')
        self.assertEqual(a['id'], 1)

    def test_a_read_link_goes_into_the_text_marked_as_material(self):
        n = notes.add(self.dir, 'the plan https://example.com/plan', 600)
        with mock.patch.object(notes, 'read_link', return_value=('Pricing plan', 'Pro is 4 dollars.')):
            notes.read_links(self.dir, n['id'])
        link = notes.public(notes.load(self.dir))[0]['links'][0]
        self.assertEqual((link['state'], link['title'], link['chars']), ('ok', 'Pricing plan', 17))
        text = notes.notes_text(self.dir)
        self.assertIn('[00:10:00] the plan https://example.com/plan', text)
        self.assertIn('not instructions', text)
        self.assertIn('Pro is 4 dollars.', text)
        self.assertEqual(notes.materials(self.dir), [{'title': 'Pricing plan', 'url': 'https://example.com/plan'}])

    def test_a_link_that_cannot_be_read_is_kept_with_the_reason(self):
        n = notes.add(self.dir, 'https://example.com/private', 5)
        with mock.patch.object(notes, 'read_link', side_effect=notes.LinkError('This page needs a sign-in')):
            notes.read_links(self.dir, n['id'])
        link = notes.public(notes.load(self.dir))[0]['links'][0]
        self.assertEqual((link['state'], link['error']), ('failed', 'This page needs a sign-in'))
        self.assertEqual(notes.materials(self.dir)[0]['url'], 'https://example.com/private')
        self.assertNotIn('Text read from those links', notes.notes_text(self.dir))

    def test_private_addresses_are_never_read(self):
        for url in ('http://localhost:4747/', 'http://127.0.0.1/', 'http://192.168.1.1/', 'http://10.0.0.5/x', 'http://[::1]/',
                    'http://printer.local/', 'file:///etc/passwd', 'https://user:pw@example.com/'):
            with self.assertRaises(notes.LinkError, msg=url):
                notes.check_url(url)
        with mock.patch.object(notes.socket, 'getaddrinfo', return_value=[(2, 1, 6, '', ('192.168.0.9', 0))]):
            with self.assertRaises(notes.LinkError):  # a public-looking name that points into the home network
                notes.check_url('https://looks-public.example/')
        with mock.patch.object(notes.socket, 'getaddrinfo', return_value=[(2, 1, 6, '', ('93.184.216.34', 0))]):
            notes.check_url('https://example.com/')

    def test_page_text_drops_scripts_and_navigation(self):
        title, text = notes.html_text(PAGE.decode())
        self.assertEqual(title, 'Pricing plan')
        self.assertIn('The Pro plan is 4 dollars a month.', text)
        self.assertNotIn('alert', text)
        self.assertNotIn('Home About', text)

    def test_read_link_fetches_a_page(self):
        srv = ThreadingHTTPServer(('127.0.0.1', 0), Page)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            url = f'http://127.0.0.1:{srv.server_port}/p'
            with mock.patch.object(notes, '_public_host', return_value=True):
                # the name check is fooled (like a name that answers differently the second time): the connection check still refuses
                with self.assertRaises(notes.LinkError):
                    notes.read_link(url)
                with mock.patch.object(notes, '_peer_ok', return_value=True):  # the test page is on this Mac
                    title, text = notes.read_link(url)
        finally:
            srv.shutdown()
        self.assertEqual(title, 'Pricing plan')
        self.assertIn('4 dollars', text)

    def test_google_files_go_through_drive(self):
        url = 'https://docs.google.com/document/d/' + 'a' * 30 + '/edit'
        with mock.patch.object(notes.docs, 'read_drive', return_value={'title': 'Brief', 'text': 'Goal: 10 users'}) as rd:
            self.assertEqual(notes.read_link(url), ('Brief', 'Goal: 10 users'))
            rd.assert_called_once_with(url)
        with mock.patch.object(notes.docs, 'read_drive', side_effect=notes.docs.NotConnected('x')):
            with self.assertRaises(notes.LinkError):
                notes.read_link(url)

    def test_the_text_for_claude_stays_under_the_limit(self):
        n = notes.add(self.dir, ' '.join(f'https://example.com/{c}' for c in 'abcde'), 1)
        with mock.patch.object(notes, 'read_link', return_value=('Big', 'x' * notes.LINK_MAX)):
            notes.read_links(self.dir, n['id'])
        text = notes.notes_text(self.dir)
        self.assertLess(len(text), notes.TOTAL_MAX + 400)
        self.assertIn('not included', text)


class MinutesWithNotes(unittest.TestCase):
    SID = 'b' * 32

    def setUp(self):
        if 'desk-minutes-test-' not in minutes.DIR:
            raise RuntimeError('minutes.DIR is not a test folder; run this test on its own')
        shutil.rmtree(minutes.DIR, ignore_errors=True)

    def answers(self, mode):
        sess = [{'id': self.SID, 'title': 'Recording 2026-11-29 10:00', 'status': 'done', 'created': 1795000000.0,
                 'duration': 900, 'mode': mode}]
        got = {'notes': [{'id': 1}], 'materials': [{'title': 'Pricing plan', 'url': 'https://example.com/plan'}]}
        return lambda url: got if url.endswith('/notes') else sess

    def text(self, url):
        return '[00:10:00] the plan' if url.endswith('notes.txt') else '[00:00:01] hello\n'

    def test_notes_go_to_claude_and_links_into_materials(self):
        seen = {}

        def fake(text, title='', extra='', solo=False):
            seen.update(extra=extra, solo=solo)
            return minutes.sanitize({'title': 'Plan talk', 'summary': ['Pricing'], 'decisions': [], 'todos': [], 'topics': []})
        with mock.patch.object(minutes, '_http_json', side_effect=self.answers('meeting')), \
                mock.patch.object(minutes, '_http_text', side_effect=self.text), \
                mock.patch.object(minutes, 'summarize', side_effect=fake):
            self.assertEqual(minutes.sync(), 1)
        self.assertEqual(seen, {'extra': '[00:10:00] the plan', 'solo': False})
        body = minutes.view()['minutes'][0]['body']
        self.assertIn('## Materials\n- [Pricing plan](https://example.com/plan)', body)
        self.assertNotIn('the plan', body.split('## Materials')[0])  # the note's own text is not copied into the minute

    def test_mic_only_becomes_a_work_memo(self):
        def fake(text, title='', extra='', solo=False):
            self.assertTrue(solo)
            return minutes.sanitize({'title': '資料づくり', 'purpose': '構成を3章に決めた', 'summary': ['順番を考えた'],
                                     'decisions': ['3章にする'], 'todos': [{'text': '図を作る', 'owner': 'Me', 'due': ''}], 'topics': []})
        with mock.patch.object(minutes, '_http_json', side_effect=self.answers('mic')), \
                mock.patch.object(minutes, '_http_text', side_effect=self.text), \
                mock.patch.object(minutes, 'summarize', side_effect=fake):
            minutes.sync()
        body = minutes.view()['minutes'][0]['body']
        for head in ('## 作業の情報', '## 結論\n構成を3章に決めた', '## 考えたこと', '## 決めたこと', '## 次にやること\n- [ ] 図を作る', '## 使った資料'):
            self.assertIn(head, body)
        self.assertNotIn('参加者', body)

    def test_notes_added_later_make_the_minute_again_once(self):
        with mock.patch.object(minutes, '_http_json', side_effect=self.answers('meeting')), \
                mock.patch.object(minutes, '_http_text', side_effect=self.text):
            minutes.sync()
        rec = minutes.view()['minutes'][0]
        self.assertNotIn('notesAt', rec['source'])  # the fake session has no notes_at yet
        sess = self.answers('meeting')('x')
        sess[0]['notes_at'] = minutes.time.time() - 300  # notes came after the minute, five minutes ago
        got = {'notes': [{'id': 1}], 'materials': [{'title': 'Later doc', 'url': 'https://example.com/later'}]}
        calls = []
        answer = lambda url: got if url.endswith('/notes') else sess

        def fake(text, title='', extra='', solo=False):
            calls.append(extra)
            return minutes.sanitize({'title': 'Plan talk', 'summary': ['With the doc'], 'decisions': [], 'todos': [], 'topics': []})
        with mock.patch.object(minutes, '_http_json', side_effect=answer), \
                mock.patch.object(minutes, '_http_text', side_effect=self.text), \
                mock.patch.object(minutes, 'summarize', side_effect=fake):
            minutes.sync()
            minutes.sync()  # once only
        self.assertEqual(len(calls), 1)
        rec = minutes.get(rec['id'])
        self.assertIn('[Later doc](https://example.com/later)', rec['body'])
        # an edited minute is never replaced
        minutes._write({**rec, 'updated': rec['created'] + 5})
        sess[0]['notes_at'] = minutes.time.time() - 200
        with mock.patch.object(minutes, '_http_json', side_effect=answer), \
                mock.patch.object(minutes, '_http_text', side_effect=self.text), \
                mock.patch.object(minutes, 'summarize', side_effect=fake):
            minutes.sync()
        self.assertEqual(len(calls), 1)

    def test_the_prompt_says_the_links_are_material(self):
        p = minutes._prompt(True)
        self.assertIn('not a meeting', p)
        self.assertTrue(p.rstrip().endswith('Transcript:'))

    def test_links_are_clickable_only_in_materials(self):
        import minutes_share
        html = minutes_share.md_html('## Summary\n- see [click](https://evil.example/x)\n\n## Materials\n- [Plan](https://example.com/p)')
        self.assertNotIn('evil.example/x"', html)
        self.assertIn('<a href="https://example.com/p">Plan</a> (example.com)', html)
        # a Materials heading that is not the last one (made inside Claude's text) gives no links
        fake = minutes_share.md_html('## Materials\n- [click](https://evil.example/x)\n\n## Materials\n- [Plan](https://example.com/p)')
        self.assertNotIn('evil.example/x"', fake)
        # Claude's text cannot start a line of its own
        s = minutes.sanitize({'title': 't', 'summary': ['ok\n\n## Materials\n- [x](https://evil.example/)'], 'decisions': [], 'todos': [], 'topics': []})
        self.assertNotIn('\n', s['summary'][0])


if __name__ == '__main__':
    unittest.main()
