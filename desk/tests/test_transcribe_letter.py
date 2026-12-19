"""Transcribe: the Newsletter mode — this week's material and the issue a recording becomes (newsletter.py).
Run: python3 -m unittest desk.tests.test_transcribe_letter

Claude is not asked (TRANSCRIBE_LETTER_FAKE=1). Recordings, the Desk's data, Campus Letter and the blog are temporary
folders: nothing real is read or written, nothing is sent.
"""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix='desk-letter-test-')
os.environ['TRANSCRIBE_DIR'] = os.path.join(TMP, 'transcribe')
os.environ['DESK_DATA_DIR'] = os.path.join(TMP, 'data')
os.environ['DESK_CAMPUS_DIR'] = os.path.join(TMP, 'campus')
os.environ['DESK_BLOG_DIR'] = os.path.join(TMP, 'blog')
os.environ['TRANSCRIBE_LETTER_FAKE'] = '1'
os.environ['TRANSCRIBE_BLOG_FAKE'] = '1'
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'transcribe'))
sys.path.insert(0, os.path.dirname(HERE))

import campus  # noqa: E402
import newsletter  # noqa: E402


def write(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))


class Material(unittest.TestCase):
    def test_lessons_of_the_week_only(self):
        sessions = os.path.join(os.environ['TRANSCRIBE_DIR'], 'sessions')
        now = time.time()
        for sid, created, purpose in (('a' * 32, now, 'lesson'), ('b' * 32, now - 30 * 86400, 'lesson'), ('c' * 32, now, 'blog')):
            write(os.path.join(sessions, sid, 'meta.json'), {'id': sid, 'created': created, 'purpose': purpose})
            write(os.path.join(sessions, sid, 'lesson', 'report.json'), {
                'headline': f'h-{sid[0]}', 'level': {'cefr': 'B1'},
                'new_words': [{'term': 'figure out', 'ja': '分かる'}],
                'fixes': [{'said': 'I very like it', 'better': 'I really like it', 'why': 'very は動詞に付かない'}]})
        got = newsletter._lessons(newsletter._week())
        self.assertEqual([x['headline'] for x in got], ['h-a'])
        self.assertIn('figure out（分かる）', got[0]['words'])
        self.assertIn('I very like it → I really like it', got[0]['fixes'][0])

    def test_questions_only_those_allowed_in_print(self):
        forms = os.path.join(os.environ['DESK_DATA_DIR'], 'forms')
        write(os.path.join(forms, 'forms', 'f1.json'), {'id': 'f1', 'slug': 'otayori', 'questions': [
            {'id': 'q1', 'type': 'long'}, {'id': 'q2', 'type': 'short'}, {'id': 'q3', 'type': 'choice'}, {'id': 'q4', 'type': 'email'}]})
        at = time.time() * 1000
        rows = [{'at': at, 'answers': {'q1': 'トビタテの面接って何聞かれる？', 'q2': 'もも', 'q3': '載せていい', 'q4': 'x@example.com'}},
                {'at': at, 'answers': {'q1': '内緒の相談', 'q2': '', 'q3': '載せないで'}}]
        write(os.path.join(forms, 'responses', 'f1.jsonl'), '\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) + '\n')
        got = newsletter._questions(newsletter._week())
        self.assertEqual(got, [{'from': 'もも', 'question': 'トビタテの面接って何聞かれる？'}])
        self.assertNotIn('example.com', json.dumps(got))

    def test_brief_is_kept(self):
        b = newsletter.brief()
        self.assertEqual(b['ideas']['topics'][0]['topic'], 'テストの本題')
        self.assertEqual(newsletter.last_brief()['to'], b['to'])


class Issue(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(dir=TMP)

    def test_write_adds_the_fixed_tail_and_keeps_versions(self):
        issue = newsletter.write(self.folder, 'Letter', '[00:00:01] 今週マジでしんどかった。')
        self.assertIn('今週マジでしんどかった', issue['body'])
        for part in ('お便り募集', 'tany.im/f/otayori', 'トビタテ', 'ZEN大学', 'PR・お仕事', 'Tany LLC'):
            self.assertIn(part, issue['body'])
        newsletter.write(self.folder, 'Letter', '[00:00:01] 今週マジでしんどかった。', ask='短く')
        self.assertEqual(len(newsletter.versions(self.folder)), 1)
        self.assertEqual(newsletter.summary(self.folder), 'draft')

    def test_photos_claude_made_up_are_dropped(self):
        out = newsletter._from_answer({'title': 't', 'body': 'a\n\n![x](photo:1)\n\n![y](photo:9)'}, {1}, {})
        self.assertIn('img/p1.jpg', out['body'])
        self.assertNotIn('photo:9', out['body'])
        self.assertNotIn('p9', out['body'])

    def test_send_makes_one_campus_draft_and_rewrites_it(self):
        newsletter.write(self.folder, 'Letter', '[00:00:01] 本題の話。')
        newsletter.save(self.folder, '体の記録ゼロ', None)
        with mock.patch.object(campus, 'UPLOADS', os.path.join(TMP, 'uploads')):
            st = newsletter.send(self.folder, 'f' * 32)
            first = campus.get(st['letterId'])
            self.assertEqual(first['title'], '体の記録ゼロ')
            self.assertEqual(first['status'], 'draft')
            newsletter.save(self.folder, '体の記録ゼロ（直した）', None)
            st2 = newsletter.send(self.folder, 'f' * 32)
        self.assertEqual(st2['letterId'], st['letterId'])
        self.assertEqual(campus.get(st['letterId'])['title'], '体の記録ゼロ（直した）')
        self.assertEqual(newsletter.summary(self.folder), 'sent')

    def test_preview_is_the_readers_paper(self):
        newsletter.write(self.folder, 'Letter', '[00:00:01] 本題の話。')
        page = newsletter.preview(self.folder, 'f' * 32)
        self.assertIn('三橋龍起のSNSでは言えないこと', page)
        self.assertIn('下書き', page)


if __name__ == '__main__':
    unittest.main()
