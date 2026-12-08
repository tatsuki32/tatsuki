"""Reel Kit：縦のショート動画を、工程ごとに Mac の中で作る（2026-12-08、段1）。

reel01 で手で回した手順（無音カット・1つおきの寄り・B ロール・テロップ・効果音・BGM・−14 LUFS・サムネ）を固めたもの。
1本のリールは「6つのフォルダ」と、その中の計画ファイル `06_資料/reel.json` だけで決まる。
工程は1つずつ動き、どの書き出しも `05_書き出し/<id>_vN.mp4` として残る（上書きしない、消さない）。
投稿・予約はしない（段3で Post Studio に下書きを渡すまで）。外へは何も送らない。

  python3 desk/reel.py init <フォルダ> [題]       6フォルダと reel.json の雛形
  python3 desk/reel.py transcribe <フォルダ>       01_素材 の全クリップを whisper で文字に（06_資料/文字起こし/）
  python3 desk/reel.py gaps <動画> [from] [to]      無音の間を出す（20ms ごと、床＋(山−床)×35%、0.2秒以上）
  python3 desk/reel.py cut <フォルダ>              clips と broll から 02_プロジェクト/base.mp4 を作る
  python3 desk/reel.py captions <フォルダ>          base.mp4 を文字にして captions の下書きを reel.json に入れる
  python3 desk/reel.py render <フォルダ>           テロップ・効果音・BGM・−14 LUFS で 05_書き出し/<id>_vN.mp4
  python3 desk/reel.py thumb <フォルダ>            05_書き出し/<id>_thumb.jpg（1080×1920、文字は真ん中の 3:4 の中）
  python3 desk/reel.py check <フォルダ> [動画]       音量・長さ・頭と最後の黒・字幕の長さ
  python3 desk/reel.py status <フォルダ>

試験は `python3 -m unittest desk.tests.test_reel`。
"""
import array
import glob
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
FF = os.environ.get('REEL_FFMPEG') or os.path.join(HERE, 'omnivoice', 'engine', 'gsv', 'bin', 'ffmpeg')
WHISPER = os.path.join(HERE, 'transcribe', 'engine', 'whisper-cli')
WMODEL = os.path.join(HERE, 'transcribe', 'engine', 'models', 'ggml-large-v3-turbo.bin')
WVAD = os.path.join(HERE, 'transcribe', 'engine', 'models', 'ggml-silero-v5.1.2.bin')
LIB = os.environ.get('REEL_LIB') or os.path.join(HERE, 'data', 'reel')
FOLDERS = ['01_素材', '02_プロジェクト', '03_音', '04_テロップ_画像', '05_書き出し', '06_資料']
W, H = 1080, 1920

# reel01 で本人が「これでいい」と言った値（2026-12-08）。reel.json の settings で1本ごとに変えられる。
DEFAULTS = {
    'zoom': 1.12,            # ジャンプカットは1つおきにこの倍率へ寄せる
    'fade': 0.012,           # つなぎ目の音のフェード（秒）
    'pad': 0.07,             # 無音を切るとき声の前後に残す秒
    'gap': 0.2,              # これより短い間は切らない
    'thresh': 0.35,          # 床＋(山−床)×これ
    'capY': 1250, 'capLowY': 1500, 'bigY': 400, 'hookY': 450, 'stampY': 1470, 'x': 500,
    'capSize': 72, 'bigSize': 128, 'hookSize': 140, 'hookBigSize': 270, 'stampSize': 104,
    'font': 'Hiragino Sans',
    'bgmDb': -22, 'bgmStopBefore': 0.6,
    'lufs': -14, 'peak': -1,
    'seNear': 0.45,          # 強い音の近くには字幕のカチを鳴らさない
}
# 効果音ラボのファイル名（商用無料・クレジット不要。https://soundeffect-lab.info/ ）と音量
SE = {
    'hook': ('text-impact1', -3), 'number': ('amount-display1', -3),
    'tick': [('decision1', -4), ('decision22', -4)],
    'scene': [('sceneswitch1', -4), ('sceneswitch2', -4)],
    'conclusion': ('doon1', -5), 'stamp': ('drum-japanese1', 0),
}
YELLOW, WHITE = '{\\c&H00E5FF&}', '{\\c&HFFFFFF&}'
POP = '{\\fad(60,0)\\t(0,120,\\fscx100\\fscy100)\\fscx118\\fscy118}'
VIDEO_EXT = ('.mp4', '.mov', '.m4v')


# ---------- 計画ファイル ----------

def plan_path(d):
    return os.path.join(d, '06_資料', 'reel.json')


def load(d):
    with open(plan_path(d), encoding='utf-8') as f:
        p = json.load(f)
    s = dict(DEFAULTS)
    s.update(p.get('settings') or {})
    p['_s'] = s
    return p


def save(d, p):
    q = {k: v for k, v in p.items() if not k.startswith('_')}
    tmp = plan_path(d) + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(q, f, ensure_ascii=False, indent=1)
    os.replace(tmp, plan_path(d))


def init(d, title=''):
    for f in FOLDERS:
        os.makedirs(os.path.join(d, f), exist_ok=True)
    if os.path.exists(plan_path(d)):
        return load(d)
    rid = re.sub(r'[^A-Za-z0-9_-]', '', os.path.basename(os.path.normpath(d))) or 'reel'
    p = {'id': rid, 'title': title, 'steps': {},
         'clips': [], 'broll': [], 'captions': [], 'big': [],
         'hook': None, 'stamp': None, 'conclusion': None, 'save': None, 'low': None,
         'scenes': None, 'bgm': None, 'thumb': None, 'settings': {}}
    save(d, p)
    return load(d)


def mark(d, p, step, **info):
    p.setdefault('steps', {})[step] = dict(info, at=_now())
    save(d, p)


def _now():
    import datetime
    return datetime.datetime.now().astimezone().isoformat(timespec='seconds')


# ---------- 無音 ----------

def levels(samples, rate, frame=0.02):
    n = max(1, int(rate * frame))
    out = []
    for i in range(0, len(samples) - n + 1, n):
        s = samples[i:i + n]
        out.append(20 * math.log10(max(1.0, math.sqrt(sum(x * x for x in s) / n))))
    return out


def find_gaps(db, frame=0.02, thresh=0.35, min_gap=0.2):
    """声のない間 [(始め, 終わり)] を返す。reel01 の gaps.py と同じ決め方。"""
    if not db:
        return []
    srt = sorted(db)
    floor, peak = srt[int(len(srt) * 0.15)], srt[min(len(srt) - 1, int(len(srt) * 0.95))]
    th = floor + (peak - floor) * thresh
    out, i = [], 0
    while i < len(db):
        if db[i] <= th:
            j = i
            while j < len(db) and db[j] <= th:
                j += 1
            if (j - i) * frame >= min_gap:
                out.append((round(i * frame, 2), round(j * frame, 2)))
            i = j
        else:
            i += 1
    return out


def keep_from_gaps(dur, gaps, pad=0.07, min_keep=0.2):
    """間を除いた、残す区間 [[a,b]]。声の前後に pad を残し、近い区間はまとめる。"""
    segs, cur = [], 0.0
    for a, b in gaps:
        if a <= 0.01:
            cur = b
            continue
        segs.append([max(0.0, cur - pad), min(dur, a + pad)])
        cur = b
    if cur < dur - 0.05:
        segs.append([max(0.0, cur - pad), dur])
    merged = []
    for s in segs:
        if merged and s[0] - merged[-1][1] < min_keep:
            merged[-1][1] = max(merged[-1][1], s[1])
        else:
            merged.append(s)
    return [[round(a, 3), round(b, 3)] for a, b in merged if b - a >= 0.1]


def pcm(path, start=None, end=None, rate=16000):
    args = [FF, '-v', 'error']
    if start is not None:
        args += ['-ss', str(start)]
    if end is not None:
        args += ['-to', str(end)]
    args += ['-i', path, '-ac', '1', '-ar', str(rate), '-f', 's16le', '-']
    raw = subprocess.run(args, check=True, capture_output=True).stdout
    return array.array('h', raw[:len(raw) // 2 * 2]), rate


def gaps_of(path, start=None, end=None, s=DEFAULTS):
    a, rate = pcm(path, start, end)
    db = levels(a, rate)
    return find_gaps(db, thresh=s['thresh'], min_gap=s['gap']), round(len(a) / rate, 2)


# ---------- 文字起こし ----------

def whisper(path, lang='ja'):
    with tempfile.TemporaryDirectory() as t:
        wav = os.path.join(t, 'a.wav')
        subprocess.run([FF, '-v', 'error', '-y', '-i', path, '-ac', '1', '-ar', '16000', wav], check=True)
        stem = os.path.join(t, 'a')
        cmd = [WHISPER, '-m', WMODEL, '-f', wav, '-l', lang, '-t', '4', '-mc', '0', '-oj', '-of', stem, '-np']
        if os.path.exists(WVAD):
            cmd += ['--vad', '--vad-model', WVAD]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with open(stem + '.json', encoding='utf-8', errors='replace') as f:
            items = json.load(f).get('transcription', [])
    return [{'start': round(i['offsets']['from'] / 1000, 2), 'end': round(i['offsets']['to'] / 1000, 2),
             'text': i.get('text', '').strip()} for i in items if i.get('text', '').strip()]


def clips_in(d):
    out = []
    for root, _, files in os.walk(os.path.join(d, '01_素材')):
        for f in sorted(files):
            if f.lower().endswith(VIDEO_EXT) and not f.startswith('.'):
                out.append(os.path.join(root, f))
    return sorted(out)


def transcribe(d, lang='ja'):
    p = load(d)
    od = os.path.join(d, '06_資料', '文字起こし')
    os.makedirs(od, exist_ok=True)
    n = 0
    for c in clips_in(d):
        stem = os.path.splitext(os.path.basename(c))[0]
        out = os.path.join(od, stem + '.json')
        if os.path.exists(out):
            continue
        segs = whisper(c, lang)
        with open(out, 'w', encoding='utf-8') as f:
            json.dump({'file': os.path.relpath(c, d), 'segments': segs}, f, ensure_ascii=False, indent=1)
        with open(os.path.join(od, stem + '.txt'), 'w', encoding='utf-8') as f:
            f.write('\n'.join(f"{s['start']:6.2f}–{s['end']:6.2f}  {s['text']}" for s in segs) + '\n')
        n += 1
        print('ok', stem, len(segs))
    mark(d, p, 'transcribe', clips=n)
    return n


# ---------- カット ----------

def _enc(fast=True):
    if fast and sys.platform == 'darwin':
        return ['-c:v', 'h264_videotoolbox', '-b:v', '30M', '-pix_fmt', 'yuv420p']
    return ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '16', '-pix_fmt', 'yuv420p']


def _run_enc(args, out):
    """VideoToolbox が使えないときは libx264 でやり直す。"""
    try:
        subprocess.run(args + _enc(True) + ['-c:a', 'pcm_s16le', '-ar', '48000', out],
                       check=True, capture_output=True)
    except subprocess.CalledProcessError:
        subprocess.run(args + _enc(False) + ['-c:a', 'pcm_s16le', '-ar', '48000', out], check=True)


def clip_segments(d, c, s):
    if c.get('segs'):
        return c['segs']
    a = c.get('from', 0.0)
    b = c.get('to')
    gaps, dur = gaps_of(os.path.join(d, c['src']), a, b, s)
    return [[round(x + a, 3), round(y + a, 3)] for x, y in keep_from_gaps(dur, gaps, s['pad'])]


def cut_filter(segs, zoom, fade, alt=True):
    fc, parts = [], ''
    fit = f'scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}'
    for i, (a, b) in enumerate(segs):
        z = alt and i % 2 == 1
        v = f'[0:v]trim={a}:{b},setpts=PTS-STARTPTS'
        if z:
            v += f',crop=iw/{zoom}:ih/{zoom}'
        fc.append(v + f',{fit},setsar=1,fps=30000/1001[v{i}]')
        d = b - a
        fc.append(f'[0:a]atrim={a}:{b},asetpts=PTS-STARTPTS,aresample=48000,'
                  f'afade=t=in:d={fade},afade=t=out:st={max(0, d - fade):.3f}:d={fade}[a{i}]')
        parts += f'[v{i}][a{i}]'
    fc.append(parts + f'concat=n={len(segs)}:v=1:a=1[v][a]')
    return ';'.join(fc)


def cut(d):
    p = load(d)
    s = p['_s']
    if not p.get('clips'):
        raise SystemExit('reel.json の clips が空です')
    work = os.path.join(d, '02_プロジェクト', 'parts')
    os.makedirs(work, exist_ok=True)
    fit = f'scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps=30000/1001'
    made, starts, t = [], {}, 0.0
    for c in p['clips']:
        segs = clip_segments(d, c, s)
        c['used'] = segs
        out = os.path.join(work, c['name'] + '.mov')
        args = [FF, '-v', 'error', '-y', '-i', os.path.join(d, c['src']),
                '-filter_complex', cut_filter(segs, s['zoom'], s['fade'], c.get('zoom', 'alt') == 'alt'),
                '-map', '[v]', '-map', '[a]']
        _run_enc(args, out)
        over = [b for b in p.get('broll') or [] if b.get('clip') == c['name']]
        if over:
            base, out2 = out, os.path.join(work, c['name'] + '_b.mov')
            args = [FF, '-v', 'error', '-y', '-i', base]
            fc, last = [], '[0:v]'
            for k, b in enumerate(over, 1):
                args += ['-i', os.path.join(d, b['src'])]
                a0, a1, bs = b['at'], b['to'], b.get('from', 0.0)
                fc.append(f'[{k}:v]trim={bs}:{bs + (a1 - a0)},setpts=PTS-STARTPTS+{a0}/TB,{fit}[b{k}]')
                fc.append(f"{last}[b{k}]overlay=enable='between(t,{a0},{a1 - 0.001})':eof_action=pass[o{k}]")
                last = f'[o{k}]'
            _run_enc(args + ['-filter_complex', ';'.join(fc), '-map', last, '-map', '0:a'], out2)
            out = out2
        dur = round(sum(b - a for a, b in segs), 3)
        starts[c['name']] = round(t, 3)
        t += dur
        made.append(out)
    lst = os.path.join(work, 'list.txt')
    with open(lst, 'w', encoding='utf-8') as f:
        f.write(''.join(f"file '{m}'\n" for m in made))
    base = os.path.join(d, '02_プロジェクト', 'base.mov')
    subprocess.run([FF, '-v', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', lst, '-c', 'copy', base], check=True)
    p['starts'] = starts
    mark(d, p, 'cut', seconds=round(t, 2))
    print('base', base, round(t, 2), 's')
    return base


def captions(d, lang='ja'):
    """base を文字にして captions の下書きにする（1行15字で折る）。本人か Claude が直す前提。"""
    p = load(d)
    base = os.path.join(d, '02_プロジェクト', 'base.mov')
    segs = whisper(base, lang)
    p['captions'] = [[s['start'], s['end'], wrap(s['text'])] for s in segs]
    mark(d, p, 'captions', lines=len(segs), draft=True)
    return p['captions']


def wrap(text, n=15):
    text = text.replace('\\N', '')
    if len(text) <= n:
        return text
    cut_at = None
    for i in range(min(len(text) - 1, n), max(0, len(text) - n) - 1, -1):
        if text[i - 1] in '、。，,！？!? ' or i <= len(text) - n:
            cut_at = i
            break
    cut_at = cut_at or n
    return text[:cut_at].rstrip() + '\\N' + text[cut_at:].lstrip()


# ---------- テロップ ----------

def _t(x):
    h, m, sec = int(x // 3600), int(x % 3600 // 60), x % 60
    return f'{h}:{m:02d}:{sec:05.2f}'


def emph(s):
    out, on = [], False
    for i, part in enumerate(s.split('*')):
        if i:
            out.append(WHITE if on else YELLOW)
            on = not on
        out.append(part)
    return ''.join(out)


def ass(p):
    s = p['_s']
    f = s['font']
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{f},{s['capSize']},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,5,1,5,60,140,0,1
Style: Big,{f},{s['bigSize']},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,7,2,5,60,140,0,1
Style: Hook,{f},{s['hookSize']},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,9,3,5,40,120,0,1
Style: Stamp,{f},{s['stampSize']},&H00FFFFFF,&H00FFFFFF,&H001C1CD8,&H00000000,1,0,0,0,100,100,0,-6,3,22,0,5,40,120,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    big = p.get('big') or []
    low = p.get('low')
    x = s['x']
    lines = []

    def big_on(a):
        return any(b0 <= a + 0.05 < b1 for b0, b1, _ in big)
    for a, b, txt in p.get('captions') or []:
        y = s['capLowY'] if low is not None and a >= low else s['capY']
        body = txt.replace('*', '') if big_on(a) else emph(txt)   # 強調は画面に1か所
        lines.append(f'Dialogue: 0,{_t(a)},{_t(b)},Cap,,0,0,0,,{{\\pos({x},{y})}}{POP}{body}')
    for a, b, txt in big:
        lines.append(f"Dialogue: 1,{_t(a)},{_t(b)},Big,,0,0,0,,{{\\pos({x},{s['bigY']})}}{POP}{emph(txt)}")
    hk = p.get('hook')
    if hk:
        extra = f"\\N{{\\fs{s['hookBigSize']}\\c&H00E5FF&}}{hk['big']}" if hk.get('big') else ''
        lines.append(f"Dialogue: 2,{_t(0)},{_t(hk['to'])},Hook,,0,0,0,,{{\\pos({x},{s['hookY']})}}{POP}{hk['text']}{extra}")
    st = p.get('stamp')
    if st:
        lines.append(f"Dialogue: 3,{_t(st['at'])},{_t(st['to'])},Stamp,,0,0,0,,{{\\pos({x},{s['stampY']})"
                     f"\\fscx170\\fscy170\\t(0,110,\\fscx100\\fscy100)}}{{\\fs64}}{st.get('head', '結論')}"
                     f"{{\\fs{s['stampSize']}}}\\N{st['text']}")
    return head + '\n'.join(lines) + '\n'


def srt(p):
    out = []
    for i, (a, b, txt) in enumerate(p.get('captions') or [], 1):
        def ts(x):
            return f'{int(x // 3600):02d}:{int(x % 3600 // 60):02d}:{int(x % 60):02d},{int(round(x % 1 * 1000)) % 1000:03d}'
        out.append(f"{i}\n{ts(a)} --> {ts(b)}\n{txt.replace('*', '').replace(chr(92) + 'N', chr(10))}\n")
    return '\n'.join(out)


# ---------- 効果音 ----------

def scene_times(p):
    if p.get('scenes') is not None:
        return p['scenes']
    st = sorted((p.get('starts') or {}).values())
    return [x for x in st if x > 0.5]


def se_events(p):
    """約2秒に1回。強い音（フック・数字・場面・結論・ハンコ）を先に置き、その近くには字幕のカチを鳴らさない。"""
    s = p['_s']
    strong = []
    if p.get('hook'):
        strong.append((0.03, *SE['hook']))
    for a, _, _ in p.get('big') or []:
        strong.append((round(a, 2), *SE['number']))
    for k, a in enumerate(scene_times(p)):
        strong.append((round(a - 0.04, 2), *SE['scene'][k % 2]))
    if p.get('conclusion') is not None:
        strong.append((round(p['conclusion'], 2), *SE['conclusion']))
    if p.get('stamp'):
        strong.append((round(p['stamp']['at'], 2), *SE['stamp']))
    ev = []
    for e in sorted(strong):
        if not any(abs(e[0] - x[0]) < s['seNear'] for x in ev):
            ev.append(e)
    k = 0
    for a, _, _ in p.get('captions') or []:
        a = round(a, 2)
        if any(abs(a - x[0]) < s['seNear'] for x in ev):
            continue
        ev.append((a, *SE['tick'][k % 2]))
        k += 1
    return sorted(ev)


def se_file(name):
    """頭の無音を削った wav を作って返す（覚えておく）。"""
    src = None
    for ext in ('.mp3', '.wav'):
        c = os.path.join(LIB, 'se', name + ext)
        if os.path.exists(c):
            src = c
            break
    if not src:
        raise SystemExit(f'効果音がありません：{name}（{os.path.join(LIB, "se")} に効果音ラボの {name}.mp3 を置く）')
    cache = os.path.join(LIB, 'se', 'cache')
    os.makedirs(cache, exist_ok=True)
    out = os.path.join(cache, name + '.wav')
    if not os.path.exists(out) or os.path.getmtime(out) < os.path.getmtime(src):
        subprocess.run([FF, '-v', 'error', '-y', '-i', src, '-af',
                        'silenceremove=start_periods=1:start_threshold=-50dB', '-ar', '48000', '-ac', '2', out], check=True)
    return out


# ---------- 書き出し ----------

def next_version(folder, rid):
    n = 0
    for f in glob.glob(os.path.join(folder, f'{glob.escape(rid)}_v*.mp4')):
        m = re.search(r'_v(\d+)', os.path.basename(f))
        if m:
            n = max(n, int(m.group(1)))
    return n + 1


def duration(path):
    r = subprocess.run([FF, '-hide_banner', '-i', path], capture_output=True, text=True)
    m = re.search(r'Duration: (\d+):(\d+):([\d.]+)', r.stderr)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0


def mix_filter(p, dur, n_se_start):
    s = p['_s']
    fc = ['[0:a]aresample=48000,aformat=channel_layouts=stereo,asplit=2[voice][vsc]']
    mixin = ['[voice]']
    bgm = p.get('bgm')
    if bgm:
        db = bgm.get('db', s['bgmDb'])
        gate = ''
        if p.get('conclusion') is not None:
            stop = max(0, p['conclusion'] - s['bgmStopBefore'])
            back = p.get('save') or dur
            gate = f",volume=enable='between(t,{stop:.2f},{back:.2f})':volume=0"
        fc.append(f'[1:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{dur:.2f},'
                  f'volume={db}dB{gate}[bg0]')
        fc.append('[bg0][vsc]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=350[bg]')
        mixin.append('[bg]')
    else:
        fc.append('[vsc]anullsink')
    for i, (a, _, db) in enumerate(p['_se']):
        k = n_se_start + i
        ms = int(a * 1000)
        fc.append(f'[{k}:a]adelay={ms}|{ms},volume={db}dB[s{i}]')
        mixin.append(f'[s{i}]')
    fc.append(''.join(mixin) + f'amix=inputs={len(mixin)}:normalize=0:duration=first[mix]')
    return ';'.join(fc)


def loud(path):
    r = subprocess.run([FF, '-hide_banner', '-nostats', '-i', path, '-af',
                        'loudnorm=I=-14:TP=-1:LRA=11:print_format=json', '-f', 'null', '-'],
                       capture_output=True, text=True)
    m = re.search(r'\{[^{}]*"input_i"[^{}]*\}', r.stderr)
    return json.loads(m.group(0)) if m else None


def render(d, out=None):
    p = load(d)
    s = p['_s']
    base = os.path.join(d, '02_プロジェクト', 'base.mov')
    if not os.path.exists(base):
        raise SystemExit('先に cut を')
    dur = duration(base)
    p['_se'] = [(a, se_file(n), db) for a, n, db in se_events(p)]
    tmp = tempfile.mkdtemp(prefix='reel-')
    try:
        assf = os.path.join(tmp, 'telop.ass')
        with open(assf, 'w', encoding='utf-8') as f:
            f.write(ass(p))
        with open(os.path.join(d, '06_資料', f"{p['id']}_字幕.srt"), 'w', encoding='utf-8') as f:
            f.write(srt(p))
        # 1) 音を混ぜる → 2) 2回で −14 LUFS に → 3) テロップを焼いて書き出す
        args = [FF, '-v', 'error', '-y', '-i', base]
        n = 1
        if p.get('bgm'):
            args += ['-stream_loop', '-1', '-i', os.path.join(d, p['bgm']['file'])]
            n = 2
        for _, f_, _ in p['_se']:
            args += ['-i', f_]
        mixw = os.path.join(tmp, 'mix.wav')
        subprocess.run(args + ['-filter_complex', mix_filter(p, dur, n), '-map', '[mix]', '-c:a', 'pcm_s24le', mixw], check=True)
        m = loud(mixw)
        ln = f"loudnorm=I={s['lufs']}:TP={s['peak']}:LRA=11"
        if m:
            ln += (f":measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}"
                   f":measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")
        folder = os.path.join(d, '05_書き出し')
        os.makedirs(folder, exist_ok=True)
        if not out:
            out = os.path.join(folder, f"{p['id']}_v{next_version(folder, p['id'])}.mp4")
        vf = f"scale={W}:{H},ass='{assf}'"
        subprocess.run([FF, '-v', 'error', '-y', '-i', base, '-i', mixw, '-map', '0:v', '-map', '1:a',
                        '-vf', vf, '-af', ln + f",alimiter=limit={10 ** ((s['peak'] - 0.5) / 20):.3f}:level=false,aresample=48000",
                        '-c:v', 'libx264', '-preset', 'medium', '-crf', '18', '-pix_fmt', 'yuv420p',
                        '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart', out], check=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    mark(d, p, 'render', file=os.path.relpath(out, d), se=len(p['_se']))
    print('out', out, f"SE {len(p['_se'])}")
    return out


def thumb(d, out=None):
    p = load(d)
    t = p.get('thumb') or {}
    base = os.path.join(d, '02_プロジェクト', 'base.mov')
    at = t.get('at', 0.5)
    s = p['_s']
    big = t.get('big') or (p.get('hook') or {}).get('big', '')
    text = t.get('text') or (p.get('hook') or {}).get('text', '')
    sub = t.get('sub', '')
    # 文字はグリッドで見える真ん中の 3:4（y=240〜1680）に入れる
    body = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: T,{s['font']},150,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,11,4,5,40,40,0,1
Style: R,{s['font']},96,&H00FFFFFF,&H00FFFFFF,&H001C1CD8,&H00000000,1,0,0,0,100,100,0,-4,3,18,0,5,40,40,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,0:00:05.00,T,,0,0,0,,{{\\pos(540,430)}}{{\\fs250\\c&H00E5FF&}}{big}{{\\fs140\\c&HFFFFFF&}}\\N{text}
"""
    if sub:
        body += f"Dialogue: 1,0:00:00.00,0:00:05.00,R,,0,0,0,,{{\\pos(540,1330)}}{sub}\n"
    out = out or os.path.join(d, '05_書き出し', f"{p['id']}_thumb.jpg")
    with tempfile.TemporaryDirectory() as tmp:
        af = os.path.join(tmp, 't.ass')
        with open(af, 'w', encoding='utf-8') as f:
            f.write(body)
        subprocess.run([FF, '-v', 'error', '-y', '-ss', str(at), '-i', base, '-frames:v', '1',
                        '-vf', f"scale={W}:{H},ass='{af}'", '-q:v', '2', out], check=True)
    mark(d, p, 'thumb', file=os.path.relpath(out, d))
    return out


def check(d, video=None):
    p = load(d)
    if not video:
        r = (p.get('steps') or {}).get('render') or {}
        video = os.path.join(d, r['file']) if r.get('file') else None
    notes = []
    if video and os.path.exists(video):
        m = loud(video)
        if m:
            notes.append(f"音量 {m['input_i']} LUFS（目標 {p['_s']['lufs']}）・ピーク {m['input_tp']} dBTP")
        dur = duration(video)
        notes.append(f'長さ {dur:.1f}秒')
        r = subprocess.run([FF, '-hide_banner', '-nostats', '-i', video, '-vf', 'blackdetect=d=0.05:pix_th=0.10',
                            '-an', '-f', 'null', '-'], capture_output=True, text=True)
        for a, b in re.findall(r'black_start:([\d.]+) black_end:([\d.]+)', r.stderr):
            if float(a) < 0.2 or float(b) > dur - 0.2:
                notes.append(f'頭か最後に黒いコマ {float(a):.2f}–{float(b):.2f}秒')
    for a, b, txt in p.get('captions') or []:
        for line in txt.replace('*', '').split('\\N'):
            if len(line) > 15:
                notes.append(f'字幕が15字超え {a:.2f}秒：{line}')
        if txt.count('\\N') > 1:
            notes.append(f'字幕が3行 {a:.2f}秒')
    notes.append('本人の目と耳で：スマホのスピーカーで1回・音なしで1回。直すのは1つ')
    return notes


# ---------- 1本ずつの道具（計画なしで、動画1本にすぐ掛ける） ----------
# どれも元のファイルは変えず、横に新しいファイルを作る。

TOOLS = {
    'srt': 'Transcribe to captions (SRT)',
    'audio': 'Take the sound out (M4A)',
    'clean': 'Reduce background noise',
    'silence': 'Cut the silences',
    'loud': 'Set loudness to -14 LUFS',
}


def tool_out(src, out_dir, suffix, ext):
    stem = os.path.splitext(os.path.basename(src))[0]
    n, out = 1, os.path.join(out_dir, f'{stem}_{suffix}{ext}')
    while os.path.exists(out):
        n += 1
        out = os.path.join(out_dir, f'{stem}_{suffix}{n}{ext}')
    return out


def srt_from_segments(segs):
    p = {'captions': [[s['start'], s['end'], wrap(s['text'])] for s in segs]}
    return srt(p)


def run_tool(tool, src, out_dir, lang='ja'):
    os.makedirs(out_dir, exist_ok=True)
    if tool == 'srt':
        out = tool_out(src, out_dir, 'captions', '.srt')
        with open(out, 'w', encoding='utf-8') as f:
            f.write(srt_from_segments(whisper(src, lang)))
    elif tool == 'audio':
        out = tool_out(src, out_dir, 'sound', '.m4a')
        subprocess.run([FF, '-v', 'error', '-y', '-i', src, '-vn', '-c:a', 'aac', '-b:a', '192k', out], check=True)
    elif tool == 'clean':
        # 声の帯だけを残し、ずっと鳴っている騒音を下げる（強すぎると水の中の声になるので弱め）
        out = tool_out(src, out_dir, 'clean', '.mp4')
        subprocess.run([FF, '-v', 'error', '-y', '-i', src, '-map', '0:v?', '-map', '0:a',
                        '-af', 'highpass=f=80,lowpass=f=12000,afftdn=nr=12:nf=-30:tn=1',
                        '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k', out], check=True)
    elif tool == 'silence':
        out = tool_out(src, out_dir, 'tight', '.mp4')
        gaps, dur = gaps_of(src)
        segs = keep_from_gaps(dur, gaps, DEFAULTS['pad'])
        if not segs:
            raise RuntimeError('No speech found')
        with tempfile.TemporaryDirectory() as t:
            mid = os.path.join(t, 'a.mov')
            _run_enc([FF, '-v', 'error', '-y', '-i', src, '-filter_complex',
                      cut_filter(segs, DEFAULTS['zoom'], DEFAULTS['fade'], alt=False), '-map', '[v]', '-map', '[a]'], mid)
            subprocess.run([FF, '-v', 'error', '-y', '-i', mid, '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k',
                            '-movflags', '+faststart', out], check=True)
    elif tool == 'loud':
        out = tool_out(src, out_dir, 'loud', '.mp4')
        m = loud(src)
        ln = 'loudnorm=I=-14:TP=-1:LRA=11'
        if m:
            ln += (f":measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}"
                   f":measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")
        subprocess.run([FF, '-v', 'error', '-y', '-i', src, '-map', '0:v?', '-map', '0:a',
                        '-af', ln + ',alimiter=limit=0.84:level=false,aresample=48000',
                        '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k', out], check=True)
    else:
        raise ValueError('unknown tool')
    return out


def status(d):
    p = load(d)
    order = ['transcribe', 'cut', 'captions', 'render', 'thumb']
    st = p.get('steps') or {}
    return [f"{'✓' if k in st else '○'} {k}" + (f"  {st[k]}" if k in st else '') for k in order]


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd, rest = argv[1], argv[2:]
    if cmd == 'init':
        init(rest[0], ' '.join(rest[1:]))
        print('ok', plan_path(rest[0]))
    elif cmd == 'transcribe':
        transcribe(rest[0])
    elif cmd == 'gaps':
        a = float(rest[1]) if len(rest) > 1 else None
        b = float(rest[2]) if len(rest) > 2 else None
        g, dur = gaps_of(rest[0], a, b)
        print(json.dumps({'dur': dur, 'gaps': g, 'keep': keep_from_gaps(dur, g)}, ensure_ascii=False))
    elif cmd == 'cut':
        cut(rest[0])
    elif cmd == 'captions':
        for c in captions(rest[0]):
            print(c)
    elif cmd == 'render':
        render(rest[0], rest[1] if len(rest) > 1 else None)
    elif cmd == 'thumb':
        print(thumb(rest[0], rest[1] if len(rest) > 1 else None))
    elif cmd == 'check':
        print('\n'.join(check(rest[0], rest[1] if len(rest) > 1 else None)))
    elif cmd == 'status':
        print('\n'.join(status(rest[0])))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
