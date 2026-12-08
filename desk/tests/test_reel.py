"""Reel Kit の計算の部分（動画は作らない）。架空の値だけ。"""
import os
import tempfile
import unittest

from desk import reel


def plan(**kw):
    p = {'id': 'reel99', 'captions': [], 'big': [], 'hook': None, 'stamp': None,
         'conclusion': None, 'save': None, 'low': None, 'scenes': [], 'settings': {}}
    p.update(kw)
    p['_s'] = dict(reel.DEFAULTS)
    return p


class Gaps(unittest.TestCase):
    def test_finds_long_quiet_only(self):
        loud, quiet = 60.0, 10.0
        # 声0.5秒・間0.3秒・声0.5秒・間0.1秒・声0.5秒
        db = [loud] * 25 + [quiet] * 15 + [loud] * 25 + [quiet] * 5 + [loud] * 25
        g = reel.find_gaps(db)
        self.assertEqual(g, [(0.5, 0.8)])

    def test_keep_pads_and_merges(self):
        keep = reel.keep_from_gaps(3.0, [(0.0, 0.4), (1.0, 1.5), (2.0, 2.1)], pad=0.07)
        self.assertEqual(keep[0], [0.33, 1.07])
        self.assertEqual(keep[-1][1], 3.0)
        self.assertEqual(len(keep), 2)  # 2.0–2.1 の短い間は前の区間とまとまる

    def test_levels(self):
        import array
        a = array.array('h', [0] * 320 + [10000, -10000] * 160)
        db = reel.levels(a, 16000)
        self.assertEqual(len(db), 2)
        self.assertLess(db[0], db[1])


class Telop(unittest.TestCase):
    def test_emphasis_only_once_per_screen(self):
        p = plan(captions=[[3.0, 5.0, 'SIM *月1500円*'], [6.0, 7.0, 'ネットは*現地SIM*']],
                 big=[[3.0, 5.5, 'SIM *月1,500円*']])
        text = reel.ass(p)
        cap1 = [l for l in text.splitlines() if l.startswith('Dialogue: 0,0:00:03.00')][0]
        self.assertNotIn('00E5FF', cap1)                  # 大きな文字が出ている間、字幕は黄色にしない
        cap2 = [l for l in text.splitlines() if l.startswith('Dialogue: 0,0:00:06.00')][0]
        self.assertIn('00E5FF', cap2)

    def test_low_captions_move_to_chest(self):
        p = plan(captions=[[1.0, 2.0, 'a'], [30.0, 31.0, 'b']], low=29.0)
        t = reel.ass(p)
        self.assertIn('\\pos(500,1250)', t)
        self.assertIn('\\pos(500,1500)', t)

    def test_wrap(self):
        self.assertEqual(reel.wrap('短い'), '短い')
        w = reel.wrap('日本だとアップルケア入れてても、二三万円する')
        self.assertIn('\\N', w)
        self.assertTrue(all(len(x) <= 15 for x in w.split('\\N')))

    def test_srt(self):
        s = reel.srt(plan(captions=[[1.5, 2.25, '一行目\\N*二行目*']]))
        self.assertIn('00:00:01,500 --> 00:00:02,250', s)
        self.assertIn('一行目\n二行目', s)


class Sounds(unittest.TestCase):
    def test_about_every_two_seconds_and_no_crowding(self):
        caps = [[t, t + 1.8, 'x'] for t in (1.7, 3.0, 4.9, 7.3, 8.5, 11.1)]
        p = plan(captions=caps, big=[[3.0, 5.0, 'n']], hook={'to': 1.6, 'text': 'h'},
                 scenes=[11.12], conclusion=13.0, stamp={'at': 14.0, 'to': 16.0, 'text': 's'})
        ev = reel.se_events(p)
        names = [n for _, n, _ in ev]
        self.assertEqual(names[0], 'text-impact1')
        self.assertIn('amount-display1', names)
        self.assertIn('doon1', names)
        self.assertIn('drum-japanese1', names)
        times = [a for a, _, _ in ev]
        self.assertTrue(all(b - a >= 0.45 for a, b in zip(times, times[1:])))
        ticks = [n for n in names if n.startswith('decision')]
        self.assertEqual(ticks[:2], ['decision1', 'decision22'])  # 2種を交互に

    def test_scenes_default_to_clip_starts(self):
        p = plan(scenes=None, starts={'a': 0.0, 'b': 4.2, 'c': 9.0})
        self.assertEqual(reel.scene_times(p), [4.2, 9.0])


class Files(unittest.TestCase):
    def test_init_and_versions(self):
        with tempfile.TemporaryDirectory() as t:
            d = os.path.join(t, 'reel07')
            p = reel.init(d, 'test')
            self.assertEqual(p['id'], 'reel07')
            for f in reel.FOLDERS:
                self.assertTrue(os.path.isdir(os.path.join(d, f)))
            out = os.path.join(d, '05_書き出し')
            self.assertEqual(reel.next_version(out, 'reel07'), 1)
            open(os.path.join(out, 'reel07_v3.mp4'), 'w').close()
            open(os.path.join(out, 'reel07_v12_bgm.mp4'), 'w').close()
            self.assertEqual(reel.next_version(out, 'reel07'), 13)
            reel.mark(d, p, 'cut', seconds=40)
            self.assertIn('cut', reel.load(d)['steps'])

    def test_mix_filter_stops_bgm_before_conclusion(self):
        p = plan(bgm={'file': 'x.mp3'}, conclusion=33.78, save=37.68)
        p['_se'] = [(0.03, 'a.wav', -3)]
        f = reel.mix_filter(p, 40.0, 2)
        self.assertIn("between(t,33.18,37.68)", f)
        self.assertIn('sidechaincompress', f)
        self.assertIn('[2:a]adelay=30|30,volume=-3dB', f)
        self.assertIn('amix=inputs=3', f)


if __name__ == '__main__':
    unittest.main()


class DeskSide(unittest.TestCase):
    """tafer の Edit 画面の受け口（desk/reel_desk.py）。動画は作らない。"""

    def setUp(self):
        import io
        import sys
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
        import reel_desk
        self.t = tempfile.TemporaryDirectory()
        reel_desk.ROOT = self.t.name
        self.rd, self.io = reel_desk, io

    def tearDown(self):
        self.t.cleanup()

    def test_create_and_list(self):
        self.assertEqual(self.rd.create({'name': 'reel02', 'title': 'x'})[0], 200)
        self.assertEqual(self.rd.create({'name': 'reel02'})[0], 409)
        self.assertEqual(self.rd.create({'name': '../up'})[0], 400)
        self.assertEqual(self.rd.create({'name': '_quick'})[0], 400)
        v = self.rd.view()
        self.assertEqual([r['id'] for r in v['reels']], ['reel02'])
        self.assertEqual(v['quick']['id'], '_quick')

    def test_files_stay_inside_the_reel(self):
        self.rd.create({'name': 'r1'})
        d = os.path.join(self.t.name, 'r1')
        open(os.path.join(d, '05_書き出し', 'r1_v1.mp4'), 'wb').close()
        open(os.path.join(self.t.name, 'secret.mp4'), 'wb').close()
        self.assertIsNotNone(self.rd.file_info('r1', '05_書き出し/r1_v1.mp4'))
        self.assertIsNone(self.rd.file_info('r1', '../secret.mp4'))
        self.assertIsNone(self.rd.file_info('r1', '/etc/hosts'))
        self.assertIsNone(self.rd.file_info('r1', '06_資料/reel.json'))  # not a media file
        os.symlink(os.path.join(self.t.name, 'secret.mp4'), os.path.join(d, '01_素材', 'link.mp4'))
        self.assertIsNone(self.rd.file_info('r1', '01_素材/link.mp4'))

    def test_put_cleans_rows(self):
        self.rd.create({'name': 'r1'})
        code, out = self.rd.put('r1', {'captions': [[2, 3, '二'], [0, 1, '一\n行'], [5, 4, 'bad'], ['x', 1, 'y'], [1, 2, '']],
                                       'hook': {'text': 'レンタル', 'big': '180円', 'to': 2.9}, 'stamp': {'at': 1}})
        self.assertEqual(code, 200)
        self.assertEqual(out['captions'], [[0.0, 1.0, '一\\N行'], [2.0, 3.0, '二']])
        self.assertEqual(out['hook']['big'], '180円')
        self.assertIsNone(out['stamp'])

    def test_run_rejects_unknown(self):
        self.rd.create({'name': 'r1'})
        self.assertEqual(self.rd.run('r1', {'step': 'rm'})[0], 400)
        self.assertEqual(self.rd.run('r1', {'step': 'tool:audio', 'file': '../x.mp4'})[0], 400)
        self.assertEqual(self.rd.run('nope', {'step': 'cut'})[0], 404)

    def test_upload(self):
        self.rd.create({'name': 'r1'})
        data = b'0123456789'
        code, out = self.rd.upload('r1', self.io.BytesIO(data), len(data), 'clip 1.MP4')
        self.assertEqual((code, out['path']), (200, '01_素材/clip 1.MP4'))
        code, out = self.rd.upload('r1', self.io.BytesIO(data), len(data), 'clip 1.MP4')
        self.assertEqual(out['path'], '01_素材/clip 1_2.MP4')
        self.assertEqual(self.rd.upload('r1', self.io.BytesIO(data), len(data), 'x.exe')[0], 400)
        self.assertEqual(self.rd.upload('r1', self.io.BytesIO(data[:4]), len(data), 'short.mp4')[0], 500)
