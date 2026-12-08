"""tafer の「Edit」画面のための、Reel Kit（desk/reel.py）の受け口（2026-12-08）。

リールは `~/Reels/<名前>/`（6フォルダ＋06_資料/reel.json）。デスクトップは自動で起動したサーバーから読めないので使わない。
`~/Reels/_quick/` は計画なしで動画1本に道具を掛けるための置き場。
重い処理（whisper・ffmpeg）は1つずつ、裏で動かす。外へは何も送らない。投稿・予約はしない。
"""
import json
import os
import re
import subprocess
import sys
import threading
import time

import reel

ROOT = os.environ.get('REELS_DIR') or os.path.expanduser('~/Reels')
QUICK = '_quick'
ID = re.compile(r'^[A-Za-z0-9_-]{1,40}$')
STEPS = ('transcribe', 'cut', 'captions', 'render', 'thumb', 'check')
MEDIA = ('.mp4', '.mov', '.m4v', '.m4a', '.mp3', '.wav', '.jpg', '.jpeg', '.png', '.srt', '.md', '.txt')
TYPES = {'.mp4': 'video/mp4', '.mov': 'video/quicktime', '.m4v': 'video/mp4', '.m4a': 'audio/mp4', '.mp3': 'audio/mpeg',
         '.wav': 'audio/wav', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png',
         '.srt': 'text/plain; charset=utf-8', '.md': 'text/plain; charset=utf-8', '.txt': 'text/plain; charset=utf-8'}

LOCK = threading.Lock()
JOB = {}          # 今の（最後の）仕事：reel, step, file, state running|done|error, msg, out, at, notes
CHECKS = {}       # reel id → 最後の check の結果


def folder(rid):
    if not isinstance(rid, str) or not ID.match(rid):
        return None
    d = os.path.join(ROOT, rid)
    return d if os.path.isdir(d) else None


def _files(d, sub, exts=MEDIA):
    base = os.path.join(d, sub)
    out = []
    for root, dirs, files in os.walk(base):
        dirs[:] = [x for x in dirs if not x.startswith('.') and x != 'parts']
        for f in sorted(files):
            if f.lower().endswith(exts) and not f.startswith('.'):
                p = os.path.join(root, f)
                out.append({'path': os.path.relpath(p, d), 'name': f, 'size': os.path.getsize(p),
                            'at': int(os.path.getmtime(p))})
    return out


def _summary(rid, d):
    try:
        p = reel.load(d)
    except (OSError, ValueError):
        p = {'steps': {}, 'title': ''}
    ex = [f for f in _files(d, '05_書き出し', ('.mp4',))]
    ex.sort(key=lambda f: f['at'], reverse=True)
    thumbs = [f for f in _files(d, '05_書き出し', ('.jpg', '.png'))]
    return {'id': rid, 'title': p.get('title') or '', 'steps': sorted((p.get('steps') or {}).keys()),
            'clips': len(_files(d, '01_素材', reel.VIDEO_EXT)), 'latest': ex[0]['path'] if ex else '',
            'thumb': thumbs[0]['path'] if thumbs else '', 'at': max([f['at'] for f in ex] + [int(os.path.getmtime(d))])}


def view():
    os.makedirs(ROOT, exist_ok=True)
    quick = os.path.join(ROOT, QUICK)
    if not os.path.isdir(quick):
        reel.init(quick, 'Quick edits')
    reels = []
    for name in sorted(os.listdir(ROOT)):
        d = os.path.join(ROOT, name)
        if name == QUICK or not ID.match(name) or not os.path.isfile(reel.plan_path(d)):
            continue
        reels.append(_summary(name, d))
    reels.sort(key=lambda r: r['at'], reverse=True)
    return {'root': ROOT, 'reels': reels, 'quick': _summary(QUICK, quick), 'job': dict(JOB), 'tools': reel.TOOLS}


def detail(rid):
    d = folder(rid)
    if not d:
        return 404, {'error': 'No such reel'}
    p = reel.load(d)
    keep = ('id', 'title', 'steps', 'captions', 'big', 'hook', 'stamp', 'conclusion', 'save', 'low', 'bgm', 'thumb',
            'starts', 'scenes')
    out = {k: p.get(k) for k in keep}
    out['clips'] = [{'name': c.get('name'), 'src': c.get('src'), 'used': c.get('used') or c.get('segs')} for c in p.get('clips') or []]
    out['files'] = {
        'material': _files(d, '01_素材', reel.VIDEO_EXT),
        'exports': sorted(_files(d, '05_書き出し'), key=lambda f: f['at'], reverse=True),
        'sound': _files(d, '03_音'),
        'docs': _files(d, '06_資料', ('.srt', '.md', '.txt')),
        'base': os.path.isfile(os.path.join(d, '02_プロジェクト', 'base.mov')),
    }
    out['check'] = CHECKS.get(rid)
    out['job'] = dict(JOB)
    out['folder'] = d
    return 200, out


def create(rec):
    name = (rec.get('name') or '').strip()
    if not ID.match(name) or name == QUICK:
        return 400, {'error': 'Use letters, numbers, - or _ (like reel02)'}
    d = os.path.join(ROOT, name)
    if os.path.exists(d):
        return 409, {'error': 'That name is taken'}
    reel.init(d, str(rec.get('title') or '')[:120])
    return 200, {'id': name}


def _num(x, lo=0.0, hi=3600.0):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return round(v, 2) if lo <= v <= hi else None


def _rows(v):
    rows = []
    for r in v if isinstance(v, list) else []:
        if not isinstance(r, (list, tuple)) or len(r) != 3:
            continue
        a, b = _num(r[0]), _num(r[1])
        t = str(r[2] or '').replace('\n', '\\N')[:120]
        if a is None or b is None or b <= a or not t.strip():
            continue
        rows.append([a, b, t])
    rows.sort(key=lambda r: r[0])
    return rows[:400]


def put(rid, rec):
    """テロップと時刻だけを直す（clips と settings は /reel か reel.json で）。"""
    d = folder(rid)
    if not d:
        return 404, {'error': 'No such reel'}
    p = reel.load(d)
    if 'title' in rec:
        p['title'] = str(rec.get('title') or '')[:120]
    for k in ('captions', 'big'):
        if k in rec:
            p[k] = _rows(rec[k])
    for k in ('conclusion', 'save', 'low'):
        if k in rec:
            p[k] = _num(rec[k]) if rec[k] not in (None, '') else None
    if 'hook' in rec:
        h = rec['hook']
        p['hook'] = ({'to': _num(h.get('to')) or 2.0, 'text': str(h.get('text') or '')[:40], 'big': str(h.get('big') or '')[:20]}
                     if isinstance(h, dict) and (h.get('text') or h.get('big')) else None)
    if 'stamp' in rec:
        s = rec['stamp']
        ok = isinstance(s, dict) and s.get('text') and _num(s.get('at')) is not None and _num(s.get('to')) is not None
        p['stamp'] = ({'at': _num(s['at']), 'to': _num(s['to']), 'head': str(s.get('head') or '結論')[:10],
                       'text': str(s['text']).replace('\n', '\\N')[:60]} if ok else None)
    if 'thumb' in rec:
        t = rec['thumb']
        p['thumb'] = ({'at': _num(t.get('at')) or 0.5, 'text': str(t.get('text') or '')[:30],
                       'big': str(t.get('big') or '')[:12], 'sub': str(t.get('sub') or '')[:20]} if isinstance(t, dict) else None)
    reel.save(d, p)
    return detail(rid)


def _work(rid, d, step, src):
    try:
        if step == 'transcribe':
            out = f"{reel.transcribe(d)} clips"
        elif step == 'cut':
            out = reel.cut(d)
        elif step == 'captions':
            out = f"{len(reel.captions(d))} lines"
        elif step == 'render':
            out = reel.render(d)
        elif step == 'thumb':
            out = reel.thumb(d)
        elif step == 'check':
            CHECKS[rid] = reel.check(d)
            out = 'checked'
        else:
            tool = step.split(':', 1)[1]
            dest = {'srt': '06_資料', 'audio': '03_音', 'loud': '05_書き出し'}.get(tool, os.path.join('01_素材', '_edited'))
            out = reel.run_tool(tool, src, os.path.join(d, dest))
        JOB.update(state='done', msg='', out=os.path.relpath(out, d) if isinstance(out, str) and out.startswith(d) else str(out))
    except SystemExit as e:   # reel.py は分かりやすい一言を SystemExit で返す
        JOB.update(state='error', msg=str(e))
    except subprocess.CalledProcessError as e:
        tail = (e.stderr or b'').decode('utf-8', 'replace').strip()[-200:] if isinstance(e.stderr, bytes) else ''
        JOB.update(state='error', msg=('ffmpeg or whisper stopped. ' + tail).strip())
    except Exception as e:  # 1本の失敗でサーバーを止めない
        JOB.update(state='error', msg=str(e)[:300])
    finally:
        JOB['end'] = int(time.time())
        LOCK.release()


def run(rid, rec):
    d = folder(rid)
    if not d:
        return 404, {'error': 'No such reel'}
    step = rec.get('step') or ''
    src = None
    if step.startswith('tool:'):
        if step.split(':', 1)[1] not in reel.TOOLS:
            return 400, {'error': 'Unknown tool'}
        src = resolve(d, rec.get('file'))
        if not src or not src.lower().endswith(reel.VIDEO_EXT + ('.m4a', '.mp3', '.wav')):
            return 400, {'error': 'Choose a video in this reel'}
    elif step not in STEPS:
        return 400, {'error': 'Unknown step'}
    if not LOCK.acquire(blocking=False):
        return 409, {'error': f"Busy with {JOB.get('step')} — wait for it to finish"}
    JOB.clear()
    JOB.update(reel=rid, step=step, file=rec.get('file') or '', state='running', msg='', out='', at=int(time.time()))
    threading.Thread(target=_work, args=(rid, d, step, src), daemon=True).start()
    return 200, {'job': dict(JOB)}


def resolve(d, rel):
    """reel フォルダの中のファイルだけ（.. と別名で外へ出さない）。"""
    if not isinstance(rel, str) or not rel or rel.startswith('/') or '\x00' in rel:
        return None
    p = os.path.realpath(os.path.join(d, rel))
    root = os.path.realpath(d)
    if not p.startswith(root + os.sep) or not os.path.isfile(p) or not p.lower().endswith(MEDIA):
        return None
    return p


def file_info(rid, rel):
    d = folder(rid)
    p = resolve(d, rel) if d else None
    if not p:
        return None
    return p, TYPES[os.path.splitext(p)[1].lower()]


UPLOAD_MAX = 8 * 1024 ** 3


def upload(rid, stream, n, name):
    """ドラッグした動画・音を 01_素材 に写す（元は消さない）。同じ名前は番号を足す。"""
    d = folder(rid)
    if not d:
        return 404, {'error': 'No such reel'}
    base = os.path.basename(name or '').strip()
    stem, ext = os.path.splitext(base)
    if ext.lower() not in reel.VIDEO_EXT + ('.m4a', '.mp3', '.wav') or not stem:
        return 400, {'error': 'Videos (MP4, MOV) and sound (M4A, MP3, WAV) only'}
    stem = re.sub(r'[\x00-\x1f/\\:]', '_', stem)[:80]
    dest_dir = os.path.join(d, '01_素材')
    os.makedirs(dest_dir, exist_ok=True)
    out, k = os.path.join(dest_dir, stem + ext), 1
    while os.path.exists(out):
        k += 1
        out = os.path.join(dest_dir, f'{stem}_{k}{ext}')
    tmp = out + '.part'
    left = n
    try:
        with open(tmp, 'wb') as f:
            while left > 0:
                chunk = stream.read(min(1 << 20, left))
                if not chunk:
                    break
                f.write(chunk)
                left -= len(chunk)
        if left:
            raise OSError('stopped early')
        os.replace(tmp, out)
    except OSError:
        if os.path.exists(tmp):
            os.remove(tmp)
        return 500, {'error': 'The file did not arrive whole. Try again.'}
    return 200, {'path': os.path.relpath(out, d)}


def open_folder(rid):
    d = folder(rid)
    if not d:
        return 404, {'error': 'No such reel'}
    if sys.platform != 'darwin':
        return 501, {'error': 'mac only'}
    subprocess.Popen(['open', d])
    return 200, {'ok': True}
