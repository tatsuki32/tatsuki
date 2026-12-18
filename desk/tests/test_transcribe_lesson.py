"""Transcribe: the English lesson mode — the report a lesson becomes (lesson.py).
Run: python3 -m unittest desk.tests.test_transcribe_lesson

Claude, Gemini, Google and the Desk are not asked (LESSON_FAKE=1). One test checks the Gemini calls with a stand-in
for urllib, so the upload, the question, the retry on a busy model and the delete of the uploaded audio are covered.
"""
import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
import urllib.error
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ['LESSON_FAKE'] = '1'
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'transcribe'))
sys.path.insert(0, os.path.dirname(HERE))

import lesson  # noqa: E402

TRANSCRIPT = '[00:00:01] Teacher: Tell me about your habits.\n[00:00:02] Me: He go to work.\n[00:00:05] Teacher: Habit stacking is new.'


class LessonReport(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix='desk-lesson-')
        self.data = tempfile.mkdtemp(prefix='desk-lesson-data-')
        self.pcm = os.path.join(self.folder, 'audio.pcm')
        with open(self.pcm, 'wb') as f:
            f.write(b'\x00\x00' * 16000 * 3)

    def tearDown(self):
        shutil.rmtree(self.folder, ignore_errors=True)
        shutil.rmtree(self.data, ignore_errors=True)

    def run_once(self, transcript=TRANSCRIPT):
        return lesson.run(self.folder, 'a' * 32, 'Lesson test', '2026-12-18', transcript, '[00:00:02] He go to work.',
                          self.pcm, '/nonexistent/ffmpeg', self.data)

    def test_full_run_makes_report_voice_doc_and_words(self):
        self.assertEqual(lesson.summary(self.folder), 'none')
        self.assertTrue(lesson.needs_work(self.folder))
        v = self.run_once()
        self.assertEqual(v['report']['fixes'][0]['better'], 'He goes to work.')
        self.assertEqual(v['voice']['issues'][0]['us_ipa'], 'θɪŋk')
        self.assertEqual(v['state']['gdoc']['url'], 'https://docs.google.com/document/d/FAKEDOC/edit')
        self.assertIn('habit stacking', v['state']['anki']['terms'])
        self.assertIn('think', v['state']['anki']['terms'])
        self.assertEqual(lesson.summary(self.folder), 'ready')
        self.assertFalse(lesson.needs_work(self.folder))
        self.assertIsNone(lesson.state(self.folder)['running'])

    def test_words_go_to_anki_once(self):
        self.run_once()
        self.assertEqual(lesson.to_anki(self.folder, 'a' * 32, '2026-12-18'), [])

    def test_no_speech_is_an_error_not_a_retry(self):
        v = self.run_once(transcript='  ')
        self.assertEqual(v['state']['claude']['state'], 'error')
        self.assertEqual(lesson.summary(self.folder), 'error')
        self.assertIsNone(v['report'])

    def test_gemini_busy_waits_and_the_words_part_shows_first(self):
        with mock.patch.object(lesson, '_ask_gemini', side_effect=lesson.Busy('Gemini is busy (503)')):
            v = self.run_once()
        self.assertIsNotNone(v['report'])
        self.assertIsNone(v['voice'])
        self.assertEqual(v['state']['voice']['state'], 'waiting')
        self.assertEqual(lesson.summary(self.folder), 'waiting')
        self.assertFalse(lesson.needs_work(self.folder))  # not before nextAt
        self.assertTrue(lesson.needs_work(self.folder, now=time.time() + lesson.RETRY_SEC + 1))
        v = self.run_once()  # Gemini answers on the next pass
        self.assertIsNotNone(v['voice'])
        self.assertEqual(lesson.summary(self.folder), 'ready')

    def test_gives_up_after_twelve_tries(self):
        lesson._set(self.folder, voice={'tries': lesson.RETRY_MAX - 1})
        with mock.patch.object(lesson, '_ask_gemini', side_effect=lesson.Busy('busy')):
            v = self.run_once()
        self.assertEqual(v['state']['voice']['state'], 'error')
        self.assertEqual(lesson.summary(self.folder), 'ready')  # the words part is there; pronunciation said why it is missing

    def test_all_room_never_sends_audio_but_keeps_the_teacher(self):
        with mock.patch.object(lesson, '_ask_gemini', side_effect=AssertionError('audio must not go out')):
            v = lesson.run(self.folder, 'a' * 32, 'Lesson test', '2026-12-18', TRANSCRIPT, [], self.pcm, '/x', self.data, mine=[])
        self.assertEqual(v['state']['voice']['state'], 'off')
        self.assertIsNotNone(v['report'])  # Claude still read the whole talk, the teacher's lines too
        self.assertEqual(lesson.summary(self.folder), 'ready')
        self.assertFalse(lesson.needs_work(self.folder))

    def test_only_this_mac_parts_go_to_gemini(self):
        # 3 s of mic: 0-1 s "This Mac" (bytes 1), 1-2 s "The room" (bytes 2), 2-3 s "This Mac" (bytes 3)
        with open(self.pcm, 'wb') as f:
            f.write(b'\x01' * 32000 + b'\x02' * 32000 + b'\x03' * 32000)
        sent = {}

        def ask(mp3, lines, code="en"):
            sent['lines'] = lines
            return ({'overall': 'x', 'focus': [], 'issues': [{'t': 1.5, 'word': 'think', 'kind': 'sound', 'you_ipa': 'a', 'us_ipa': 'b',
                                                           'you_kana': 'c', 'us_kana': 'd', 'tip': 'e'}], 'flow': [], 'good': []}, 'm')

        def mp3(src, ffmpeg, out):
            with open(src, 'rb') as f:
                sent['audio'] = f.read()
            return out
        with mock.patch.object(lesson, '_ask_gemini', ask), mock.patch.object(lesson, 'make_mp3', mp3), \
                mock.patch.object(lesson, 'fake', return_value=False), mock.patch.object(lesson, '_claude', return_value=({}, {'usd': 0})), \
                mock.patch.object(lesson, 'put_doc'), mock.patch.object(lesson, 'to_anki'):
            v = lesson.run(self.folder, 'a' * 32, 'Lesson test', '2026-12-18', TRANSCRIPT,
                           [(0.2, 'mine at the start'), (1.5, 'said in the room'), (2.4, 'mine at the end')],
                           self.pcm, '/x', self.data, mine=[(0, 1), (2, 1e12)])
        self.assertEqual(sent['audio'], b'\x01' * 32000 + b'\x03' * 32000)  # the room part never left
        self.assertIn('[00:00:00] mine at the start', sent['lines'])
        self.assertIn('[00:00:01] mine at the end', sent['lines'])  # 2.4 s on the mic is 1.4 s in the cut audio
        self.assertNotIn('room', sent['lines'])
        self.assertEqual(v['voice']['issues'][0]['t'], 2.5)  # back to mic time
        self.assertTrue(v['voice']['partial'])

    def test_time_mapping(self):
        kept = [(0, 10), (20, 30)]
        self.assertEqual(lesson.to_cut(25, kept), 15)
        self.assertIsNone(lesson.to_cut(15, kept))
        self.assertEqual(lesson.from_cut(15, kept), 25)
        self.assertEqual(lesson.from_cut(5, kept), 5)

    def test_again_forgets_both_parts(self):
        self.run_once()
        lesson.again(self.folder)
        self.assertIsNone(lesson.report(self.folder))
        self.assertIsNone(lesson.voice(self.folder))
        self.assertTrue(lesson.needs_work(self.folder))

    def test_doc_is_rewritten_only_when_the_report_changes(self):
        self.run_once()
        at = lesson.state(self.folder)['gdoc']['at']
        lesson.put_doc(self.folder, 'Lesson test', '2026-12-18')
        self.assertEqual(lesson.state(self.folder)['gdoc']['at'], at)

    def test_doc_html_escapes_and_has_sections(self):
        rep = lesson.clean_report({'headline': ['<b>x</b>'], 'fixes': [{'said': 'a<', 'better': 'b', 'why': 'c', 'kind': 'grammar', 'at': ''}],
                                   'practice': [{'kind': 'fill', 'q': 'Q1', 'a': 'A1'}]})
        out = lesson.doc_html('T&T', '2026-12-18', rep, None)
        self.assertIn('&lt;b&gt;x&lt;/b&gt;', out)
        self.assertIn('直す所', out)
        self.assertIn('練習問題', out)
        self.assertNotIn('発音（Gemini）', out)

    def test_clean_report_keeps_the_shape(self):
        rep = lesson.clean_report({'headline': ['a', 'b', 'c', 'd'], 'new_words': [{'term': 'x'}] * 40, 'level': 'B1'})
        self.assertEqual(len(rep['headline']), 3)
        self.assertEqual(len(rep['new_words']), 25)
        self.assertEqual(rep['level'], {'cefr': '', 'why': ''})
        self.assertEqual(rep['new_words'][0]['ja'], '')

    def test_monthly_cap(self):
        lesson._add_spent(self.data, 2.5)
        self.assertAlmostEqual(lesson.spent(self.data), 2.5)
        with mock.patch.dict(os.environ, {'LESSON_FAKE': ''}), mock.patch.object(lesson, 'CAP_USD', 2.0):
            with self.assertRaises(lesson.LessonError):
                lesson._claude('t', 'x', self.data)


class OtherLanguages(unittest.TestCase):
    """Serbian, Russian, Vietnamese and Esperanto lessons (2026-12-18): the same report, judged in that language."""

    def test_unknown_language_is_english(self):
        self.assertEqual(lesson.target('xx')['code'], 'en')
        self.assertEqual(lesson.target(None)['code'], 'en')
        self.assertIs(lesson.report_system('en'), lesson.REPORT_SYSTEM)
        self.assertIs(lesson.voice_prompt('en'), lesson.VOICE_PROMPT)
        self.assertEqual(lesson.folder_name('en'), 'English lessons (Desk)')

    def test_each_language_has_its_own_prompts_and_folder(self):
        for code, name in (('sr', 'Serbian'), ('ru', 'Russian'), ('vi', 'Vietnamese'), ('eo', 'Esperanto')):
            rs, vp = lesson.report_system(code), lesson.voice_prompt(code)
            self.assertIn(f'learning {name}', rs)
            self.assertIn('do not correct them', rs)
            self.assertIn(f'judge\nonly what they say in {name}', vp)
            self.assertEqual(lesson.folder_name(code), f'{name} lessons (Desk)')
        self.assertIn('Cyrillic', lesson.report_system('sr'))
        self.assertIn('tone', lesson.report_system('vi'))
        self.assertIn('ĉ ĝ ĥ ĵ ŝ ŭ', lesson.report_system('eo'))

    def test_split_script_keeps_the_latin_word(self):
        self.assertEqual(lesson.split_script('hvala (хвала)'), ('hvala', 'хвала'))
        self.assertEqual(lesson.split_script('student / studentkinja (студент / студенткиња)'), ('student / studentkinja', 'студент / студенткиња'))
        self.assertEqual(lesson.split_script('habit stacking'), ('habit stacking', ''))
        self.assertEqual(lesson.split_script('take off (a plane)'), ('take off (a plane)', ''))

    def test_serbian_run_sends_serbian_words_and_labels(self):
        folder = tempfile.mkdtemp(prefix='desk-lesson-sr-')
        data = tempfile.mkdtemp(prefix='desk-lesson-data-')
        self.addCleanup(shutil.rmtree, folder, True)
        self.addCleanup(shutil.rmtree, data, True)
        pcm = os.path.join(folder, 'audio.pcm')
        with open(pcm, 'wb') as f:
            f.write(b'\x00\x00' * 16000 * 3)
        seen = {}
        real_claude, real_gemini = lesson._claude, lesson._ask_gemini

        def claude(title, transcript, d, code='en'):
            seen['claude'] = code
            return real_claude(title, transcript, d, code)

        def gemini(mp3, lines, code='en'):
            seen['gemini'] = code
            return real_gemini(mp3, lines, code)
        with mock.patch.object(lesson, '_claude', claude), mock.patch.object(lesson, '_ask_gemini', gemini):
            v = lesson.run(folder, 'b' * 32, 'Serbian lesson', '2026-12-18', TRANSCRIPT, '', pcm, '/x', data, code='sr')
        self.assertEqual(seen, {'claude': 'sr', 'gemini': 'sr'})
        self.assertEqual(v['report']['lang'], 'sr')
        self.assertEqual(v['state']['lang'], 'sr')
        out = lesson.doc_html('T', '2026-12-18', v['report'], v['voice'], 'sr')
        self.assertIn('Serbian vs Croatian / Bosnian', out)
        self.assertNotIn('アメリカ英語', out)


class FakeResp(io.BytesIO):
    def __init__(self, body=b'', headers=None):
        super().__init__(body)
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class GeminiCalls(unittest.TestCase):
    def test_upload_ask_retry_next_model_and_delete(self):
        calls = []
        answer = {'overall': 'ok', 'focus': [], 'issues': [], 'flow': [], 'good': []}

        def fake_g(method, url, key, body=None, headers=None, timeout=120):
            calls.append((method, url))
            if url.endswith('/upload/v1beta/files'):
                return FakeResp(headers={'x-goog-upload-url': 'https://up.example/1'})
            if url == 'https://up.example/1':
                return FakeResp(json.dumps({'file': {'name': 'files/abc', 'uri': 'https://g/files/abc', 'state': 'ACTIVE'}}).encode())
            if ':generateContent' in url and 'gemini-flash-latest' in url:
                raise urllib.error.HTTPError(url, 503, 'busy', {}, io.BytesIO(b'{}'))
            if ':generateContent' in url:
                return FakeResp(json.dumps({'candidates': [{'content': {'parts': [{'text': json.dumps(answer)}]}}]}).encode())
            if method == 'DELETE':
                return FakeResp()
            raise AssertionError(url)

        mp3 = tempfile.NamedTemporaryFile(suffix='.mp3', delete=False)
        mp3.write(b'ID3fake')
        mp3.close()
        try:
            with mock.patch.dict(os.environ, {'LESSON_FAKE': ''}), mock.patch.object(lesson, '_g', fake_g), \
                    mock.patch.object(lesson, 'gemini_key', return_value='k'):
                got, model = lesson._ask_gemini(mp3.name, '[00:00:02] hi')
        finally:
            os.remove(mp3.name)
        self.assertEqual(got, answer)
        self.assertEqual(model, lesson.GEMINI_MODELS[1])
        self.assertEqual(calls[-1], ('DELETE', f'{lesson.GEMINI}/v1beta/files/abc'))

    def test_all_models_busy_is_busy_and_still_deletes(self):
        deleted = []

        def fake_g(method, url, key, body=None, headers=None, timeout=120):
            if url.endswith('/upload/v1beta/files'):
                return FakeResp(headers={'x-goog-upload-url': 'https://up.example/1'})
            if url == 'https://up.example/1':
                return FakeResp(json.dumps({'file': {'name': 'files/abc', 'uri': 'u', 'state': 'ACTIVE'}}).encode())
            if method == 'DELETE':
                deleted.append(url)
                return FakeResp()
            raise urllib.error.HTTPError(url, 429, 'limit', {}, io.BytesIO(b'{}'))

        mp3 = tempfile.NamedTemporaryFile(suffix='.mp3', delete=False)
        mp3.close()
        try:
            with mock.patch.dict(os.environ, {'LESSON_FAKE': ''}), mock.patch.object(lesson, '_g', fake_g), \
                    mock.patch.object(lesson, 'gemini_key', return_value='k'):
                with self.assertRaises(lesson.Busy):
                    lesson._ask_gemini(mp3.name, '')
        finally:
            os.remove(mp3.name)
        self.assertEqual(len(deleted), 1)


if __name__ == '__main__':
    unittest.main()
