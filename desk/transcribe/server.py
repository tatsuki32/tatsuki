#!/usr/bin/env python3
"""長時間録音・文字起こしツール — ローカルサーバー(Python標準ライブラリのみ)

  python3 server.py            → http://localhost:8791/
  PORT=9000 python3 server.py  → ポート変更

安定動作のための設計:
  - 録音は数秒ごとにディスクへ追記する。ブラウザやサーバーが落ちても、そこまでの音声は残る。
  - 文字起こしは約5分ごとに無音の位置で分割し、1区間ずつ別プロセスで処理して結果を保存する。
    落ちても再起動すれば、終わっていない区間から自動で再開する。
  - 区間が失敗したら再試行し、最後はCPU処理に切り替える。それでも駄目ならその区間だけ失敗として残す。
保存先は desk/data/transcribe/sessions/ 。音声も文字もこのMacの外には出ない。
Desk のサーバー(4747)が起動時に立ち上げる(desk/transcribe_desk.py)。

話者(2026-11-21):
  - mode 'meeting': マイク(audio.pcm)=Me、Mac の音(them.pcm、TatsukiAudioTap が録る)=Them。トラックごとに文字にして時刻で並べる。
  - mode 'inperson': マイク1本を、文字にしたあと sherpa-onnx で2人(A / B)に分ける。取り込んだ録音にも後からかけられる。
  - 名前は meta の speakers、行ごとの直しは speakers.json。
  - 相手の声がブラウザのタブのとき(meta の them_web)は、録音画面がそのタブの音をもらい、them.pcm へ送る。アプリは使わない
    (Chrome のページの音は、macOS の録り方では無音になるため。2026-12-26)。
  - 会議の「相手の声」(meta の src_log): 'mac' は Mac の音を録る、'room' はマイクだけ(iPhone のスピーカー・対面)。
    録音中にも切り替えられ、'room' の間のマイクは声で2人に分けて Me / Them を推測する。

自動録音(2026-11-24、auto.py):
  - 会議リンク付きの予定の時間に、ブラウザか会議アプリがマイクを使い始めたら録り、2分使われなければ終える。初期値はオフ。
  - マイクは ~/Applications/TatsukiMeetWatch.app が audio.pcm に書く(ブラウザの録音画面は使わない)。

録音中のメモとリンク(2026-11-29、notes.py):
  - 録音中も録音後も、記録に文やリンクを足せる(notes.json。録音中は何秒目か、後からは t: None)。リンクは裏で1回だけ読み、links/ に文字を残す。
  - 議事録(ここの Make minutes と Desk の Minutes)は文字起こしに添えて読む。GET …/notes.txt が Claude に渡す形。

ブログ用に録音(2026-12-11、blogpost.py):
  - モード 'blog' は録り方は Mic only と同じ(meta の mode は 'mic'、purpose: 'blog')。メモの欄に写真(説明つき)も入る(notes.py)。
  - 議事録は作らない。「Write blog post」で Claude が Tany Blog の記事の下書き(blog/post.md)を作り、押したときだけ管理画面の下書き・予約枠へ。

英会話のレッスン(2026-12-18、lesson.py):
  - モード 'lesson' は録り方は Meeting と同じ(meta の mode は 'meeting'、purpose: 'lesson'、Them の名前は Teacher、言語は英語)。
    学ぶ言語は meta の lesson_lang(en・sr・ru・vi・eo、lesson.TARGETS)。文字起こしは英語のまま、判定はその言語だけ。
  - 議事録は作らない。文字になると見回り(lesson_pass)が自動で学びのレポートを作る:Claude が文字起こしから、Gemini が自分のマイクの音から。

文の記録と議事録(2026-11-21、docs.py):
  - kind 'text': 貼り付け・Word・PDF・テキスト・Google Docs のリンクから。本文は text.txt、会議の日は met。
  - 「Make minutes」を押したときだけ、文(録音なら文字起こし)を Claude に送って minutes.json にする。
  - 「Make it a task」で議事録の1行を Desk のタスクにする(source: transcribe)。
"""
import array
import datetime
import difflib
import json
import os
import re
import shlex
import shutil
import signal
import sys
import tempfile
import subprocess
import threading
import time
import uuid
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))  # repo root: lifeos.lib.tasks
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import auto  # noqa: E402  this folder: records a meeting on the calendar by itself
import docs  # noqa: E402  this folder: text out of files, Google Docs, minutes
import notes  # noqa: E402  this folder: notes and links added while recording
import blogpost  # noqa: E402  this folder: a Blog recording becomes a Tany Blog post
import lesson  # noqa: E402  this folder: an English lesson becomes a learning report
import newsletter  # noqa: E402  this folder: a Letter recording becomes an issue of 地球キャンパス通信

ROOT = os.path.dirname(os.path.abspath(__file__))
PUBLIC = os.path.join(ROOT, 'public')
# the page asks for this and shows "Reload" when the server was updated after the page was opened
PAGE_VERSION = str(int(os.path.getmtime(os.path.join(PUBLIC, 'index.html'))))
# 録音と文字は Desk の個人データ置き場(desk/data/transcribe)。リポジトリにも非公開の保管にも入らない
DATA = os.environ.get('TRANSCRIBE_DIR') or os.path.join(os.path.dirname(ROOT), 'data', 'transcribe')
SESSIONS = os.path.join(DATA, 'sessions')
ENGINE = os.environ.get('TRANSCRIBE_ENGINE') or os.path.join(ROOT, 'engine')
WHISPER = os.path.join(ENGINE, 'whisper-cli')
MODEL = os.path.join(ENGINE, 'models', 'ggml-large-v3-turbo.bin')
VAD_MODEL = os.path.join(ENGINE, 'models', 'ggml-silero-v5.1.2.bin')
PID_FILE = os.path.join(DATA, 'whisper.pid')
PORT = int(os.environ.get('PORT', '8791'))
DIAR = os.path.join(ENGINE, 'diar')
DIAR_BIN = os.path.join(DIAR, 'bin', 'sherpa-onnx-offline-speaker-diarization')
DIAR_SEG = os.path.join(DIAR, 'segmentation.onnx')
DIAR_EMB = os.path.join(DIAR, 'embedding.onnx')
# 会議の相手の声を録るアプリ。試験では TRANSCRIBE_TAP_CMD に偽物のコマンドを入れる
TAP_APP = os.environ.get('TRANSCRIBE_TAP_APP') or os.path.expanduser('~/Applications/TatsukiAudioTap.app')
TAP_CMD = os.environ.get('TRANSCRIBE_TAP_CMD')
MODES = ('mic', 'meeting', 'inperson')
VOICES = ('mac', 'room')
DEFAULT_SPEAKERS = {'meeting': {'me': 'Me', 'them': 'Them'},
                    'inperson': {'A': 'Speaker A', 'B': 'Speaker B', 'C': 'Speaker C', 'D': 'Speaker D'}}
PEOPLE = (2, 3, 4)  # how many voices In person splits into. Counting them automatically was tried and splits real rooms into dozens


def people_of(meta):
    return meta.get('people') if meta.get('people') in PEOPLE else 2

RATE = 16000
FFMPEG = os.environ.get('TRANSCRIBE_FFMPEG') or os.path.join(os.path.dirname(ROOT), 'omnivoice', 'engine', 'gsv', 'bin', 'ffmpeg')
BYTES_PER_SEC = RATE * 2
CHUNK_SEC = 300          # 1区間の長さの目安
SEARCH_SEC = 60          # 区間の終わり何秒の中から最も静かな位置を探すか
RECORDING_STALE_SEC = 30 # これだけ音声が届かなければ録音は中断扱い
AUTO_FINISH_SEC = 600    # 中断のまま Mac が起きている間にこれだけたったら、自動で文字起こしへ進める
AUTO_FINISH_MAX = 6 * 3600  # これより長い録音は止め忘れとみて、自動では始めない(画面のボタンからはできる)
LANGUAGES = {'ja', 'en', 'vi', 'zh', 'ko', 'auto'}
ACTIVE = ('queued', 'converting', 'transcribing', 'splitting')
ID_RE = re.compile(r'^[0-9a-f]{32}$')

lock = threading.RLock()
wake = threading.Event()
current = {'sid': None, 'proc': None}


# ---------- 保存 ----------

def sdir(sid):
    return os.path.join(SESSIONS, sid)


def write_json(path, obj):
    tmp = f'{path}.{uuid.uuid4().hex}.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read_json(path, default=None):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def load_meta(sid):
    return read_json(os.path.join(sdir(sid), 'meta.json')) if ID_RE.match(sid or '') else None


def update_meta(sid, **fields):
    with lock:
        meta = load_meta(sid)
        if meta is None:
            return None
        meta.update(fields)
        write_json(os.path.join(sdir(sid), 'meta.json'), meta)
        return meta


def pcm_path(sid):
    return os.path.join(sdir(sid), 'audio.pcm')


def file_size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def pcm_size(sid):
    return file_size(pcm_path(sid))


def mp3_name(meta):
    """'2026-12-06 Manga I want to read.mp3': the day it was recorded and its title, safe as a file name."""
    day = datetime.datetime.fromtimestamp(meta.get('created') or 0).strftime('%Y-%m-%d')
    title = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', ' ', str(meta.get('title') or 'Recording')).strip()[:80] or 'Recording'
    return f'{day} {title}.mp3'


class Mp3Error(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def make_mp3(sid):
    """The path of the recording as an MP3. Made once with the ffmpeg the voice engine brought (desk/omnivoice), kept next
    to the recording (audio.mp3) and made again only when the audio changed. Raises Mp3Error."""
    src = play_path(sid)
    if not os.path.exists(src) or not file_size(src):
        raise Mp3Error(404, 'This one has no audio')
    if not os.path.exists(FFMPEG):
        raise Mp3Error(503, 'No ffmpeg on this Mac yet. Run desk/omnivoice/gsv_setup.sh once')
    out, mark = os.path.join(sdir(sid), 'audio.mp3'), os.path.join(sdir(sid), 'audio.mp3.src')
    key = f'{os.path.basename(src)}:{file_size(src)}'
    if os.path.exists(out) and os.path.exists(mark):
        with open(mark) as f:
            if f.read() == key:
                return out
    tmp = f'{out}.{threading.get_ident()}.part'
    try:
        r = subprocess.run([FFMPEG, '-y', '-loglevel', 'error', '-f', 's16le', '-ar', str(RATE), '-ac', '1', '-i', src,
                            '-c:a', 'libmp3lame', '-b:a', '64k', '-f', 'mp3', tmp], capture_output=True, timeout=1800)
    except (OSError, subprocess.SubprocessError):
        r = None
    if not r or r.returncode or not os.path.exists(tmp):
        if os.path.exists(tmp):
            os.remove(tmp)
        raise Mp3Error(500, 'Could not make the MP3')
    os.replace(tmp, out)
    with open(mark, 'w') as f:
        f.write(key)
    return out


def mix_path(sid):
    return os.path.join(sdir(sid), 'mix.pcm')


def play_path(sid):
    """再生する音。会議は2本を重ねた mix.pcm ができていればそれ、なければマイク。"""
    return mix_path(sid) if os.path.exists(mix_path(sid)) else pcm_path(sid)


def tracks(meta):
    return ['me', 'them'] if meta.get('mode') == 'meeting' else ['me']


def track_pcm(sid, track):
    return pcm_path(sid) if track == 'me' else os.path.join(sdir(sid), 'them.pcm')


def track_suffix(track):
    return '' if track == 'me' else '-them'


def track_offset(meta, track):
    """Them の音がマイクより何秒遅れて始まったか。行の時刻をマイクの時間に合わせる。"""
    if track == 'me':
        return 0.0
    return float(meta.get('them_offset') or 0.0)


def speakers_of(meta):
    names = dict(DEFAULT_SPEAKERS.get(meta.get('mode'), {}))
    if meta.get('mode') == 'inperson':
        names = dict(list(names.items())[:people_of(meta)])
    names.update({k: v for k, v in (meta.get('speakers') or {}).items() if k in names})
    return names


def public_meta(meta):
    """録音が途絶えているものは「中断」として見せる。保存値は変えない。"""
    meta = dict(meta)
    sid = meta['id']
    meta['duration'] = file_size(play_path(sid)) / BYTES_PER_SEC
    meta['mode'] = meta.get('mode') or 'mic'
    meta['kind'] = meta.get('kind') or 'audio'
    meta['met'] = met_of(meta)
    meta['has_minutes'] = os.path.exists(os.path.join(sdir(sid), 'minutes.json'))
    meta['has_notes'] = os.path.exists(os.path.join(sdir(sid), 'notes.json'))
    if meta['has_notes']:  # Minutes makes the minute again when notes come after it
        meta['notes_at'] = os.path.getmtime(os.path.join(sdir(sid), 'notes.json'))
    meta['speakers'] = speakers_of(meta)
    if meta.get('purpose') == 'blog':
        meta['blog'] = blogpost.summary(sdir(sid))
    if meta.get('purpose') == 'lesson':
        meta['lesson'] = lesson.summary(sdir(sid))
    if meta.get('purpose') == 'letter':
        meta['letter'] = newsletter.summary(sdir(sid))
    if meta['mode'] == 'inperson':
        meta['people'] = people_of(meta)
    if meta['mode'] == 'meeting':
        meta['voice'] = current_voice(meta)
        meta['has_room'] = has_room(meta)
    if meta['status'] == 'recording' and time.time() - meta.get('last_chunk', 0) > RECORDING_STALE_SEC:
        meta['status'] = 'interrupted'
    return meta


def met_of(meta):
    """会議の日。文の記録は本人が付けた日、録音は録った日。"""
    return meta.get('met') or time.strftime('%Y-%m-%d', time.localtime(meta['created']))


def list_sessions(q=''):
    os.makedirs(SESSIONS, exist_ok=True)
    out = []
    for sid in os.listdir(SESSIONS):
        meta = load_meta(sid)
        if meta and (not q or matches(meta, q)):
            out.append(public_meta(meta))
    out.sort(key=lambda m: (m['met'], m['created']), reverse=True)
    return out


def text_path(sid):
    return os.path.join(sdir(sid), 'text.txt')


def read_text(sid):
    try:
        with open(text_path(sid), encoding='utf-8') as f:
            return f.read()
    except FileNotFoundError:
        return ''


def body_text(sid, meta):
    """議事録の材料：文の記録は本文、録音は文字起こし(話者があれば「名前: 発言」)。"""
    return read_text(sid) if meta.get('kind') == 'text' else '\n'.join(transcript_lines(sid, False))


def matches(meta, q):
    q = q.lower()
    sid = meta['id']
    if q in (meta.get('title') or '').lower():
        return True
    minutes = read_json(os.path.join(sdir(sid), 'minutes.json'), None)
    if minutes and q in json.dumps(minutes, ensure_ascii=False).lower():
        return True
    try:
        return q in body_text(sid, meta).lower()
    except OSError:
        return False


def create_session(title, language, source, status, mode='mic', voice='mac', people=2, purpose='', lesson_lang='en', them_web=False):
    sid = uuid.uuid4().hex
    os.makedirs(sdir(sid))
    now = time.time()
    meta = {'id': sid, 'title': title, 'language': language, 'source': source, 'status': status,
            'created': now, 'last_chunk': now, 'done_chunks': 0, 'total_chunks': 0, 'failed_chunks': [],
            'error': None, 'mode': mode if mode in MODES else 'mic'}
    if purpose in ('blog', 'lesson', 'letter'):
        meta['purpose'] = purpose
    if purpose == 'lesson':
        meta['speakers'] = {'me': 'Me', 'them': 'Teacher'}
        meta['lesson_lang'] = lesson.target(lesson_lang)['code']
    if meta['mode'] == 'inperson':
        meta['people'] = people if people in PEOPLE else 2
    if meta['mode'] == 'meeting':
        meta['src_log'] = [[0.0, voice if voice in VOICES else 'mac']]
        if them_web:
            meta['them_web'] = True
    write_json(os.path.join(sdir(sid), 'meta.json'), meta)
    open(pcm_path(sid), 'ab').close()
    if meta['mode'] == 'meeting' and meta['src_log'][0][1] == 'mac' and not them_web:
        start_tap(sid)
    return meta


def current_voice(meta):
    log = meta.get('src_log') or [[0.0, 'mac']]
    return log[-1][1]


def voice_spans(meta, end=1e12):
    """[(start, end, 'mac'|'room'), ...] をマイクの時間で返す。"""
    log = meta.get('src_log') or [[0.0, 'mac']]
    return [(t, log[i + 1][0] if i + 1 < len(log) else end, v) for i, (t, v) in enumerate(log)]


def voice_at(meta, t):
    v = 'mac'
    for start, _, kind in voice_spans(meta):
        if t >= start:
            v = kind
    return v


def has_room(meta):
    return meta.get('mode') == 'meeting' and any(v == 'room' for _, v in (meta.get('src_log') or []))


def switch_voice(sid, voice):
    """録音中に「相手の声」を切り替える。切り替えた時刻(マイクの時間)を残す。"""
    with lock:
        meta = load_meta(sid)
        if current_voice(meta) == voice:
            return meta
        t = max(0.0, time.time() - meta['mic_start']) if meta.get('mic_start') else 0.0
        log = [x for x in (meta.get('src_log') or [[0.0, 'mac']]) if x[0] < t] or []
        log.append([round(t, 2), voice])
        meta = update_meta(sid, src_log=log)
    if meta.get('them_web'):
        return meta  # the page itself sends (or holds back) the tab's sound
    if voice == 'mac':
        start_tap(sid)
    else:
        stop_tap(sid, wait=False)
    return meta


def create_text_session(title, met, text, src):
    """文の記録(議事録の材料)。音声は持たない。"""
    sid = uuid.uuid4().hex
    os.makedirs(sdir(sid))
    now = time.time()
    meta = {'id': sid, 'title': (title or 'Notes').strip()[:200], 'language': 'auto', 'source': src.get('kind', 'paste'),
            'status': 'done', 'created': now, 'last_chunk': now, 'done_chunks': 0, 'total_chunks': 0,
            'failed_chunks': [], 'error': None, 'mode': 'mic', 'kind': 'text', 'src': src}
    if valid_date(met):
        meta['met'] = met
    with open(text_path(sid), 'w', encoding='utf-8') as f:
        f.write(text)
    write_json(os.path.join(sdir(sid), 'meta.json'), meta)
    return meta


def valid_date(v):
    try:
        return datetime.date.fromisoformat(str(v)).isoformat() == v
    except ValueError:
        return False


def find_by_src(kind, ref):
    for m in list_sessions():
        src = m.get('src') or {}
        if src.get('kind') == kind and src.get('id') == ref:
            return m
    return None


# ---------- 議事録 ----------

def minutes_path(sid):
    return os.path.join(sdir(sid), 'minutes.json')


def run_minutes(sid):
    """裏で1回だけ Claude に頼む。結果は minutes.json、状態は meta の minutes_state。"""
    meta = load_meta(sid)
    try:
        text = body_text(sid, meta)
        if not text.strip():
            raise docs.DocError('There is no text to make minutes from yet')
        extra = notes.notes_text(sdir(sid))
        if extra:
            text = f'{text}\n\n{extra}'
        solo = meta.get('kind') != 'text' and meta.get('mode', 'mic') == 'mic'  # one person talking while working: a work memo
        minutes, usage = docs.make_minutes(meta['title'], text, met_of(meta), **({'solo': True} if solo else {}))
        with lock:
            if load_meta(sid) is None:
                return
            write_json(minutes_path(sid), {**minutes, 'at': time.time(), 'by': usage['model'], 'usage': usage})
            update_meta(sid, minutes_state='done', minutes_error=None)
    except docs.DocError as e:
        update_meta(sid, minutes_state='error', minutes_error=str(e))
    except Exception as e:  # 1件の失敗でサーバーを止めない
        print(f'[{sid[:8]}] minutes failed: {e}', flush=True)
        update_meta(sid, minutes_state='error', minutes_error='Something went wrong. Try again')


blog_jobs = {}  # sid -> start time of Claude writing the post


def blog_busy(sid):
    return sid in blog_jobs


def start_blog(sid, ask=''):
    """Claude writes (or rewrites) the post in the background. False when it is already writing."""
    with lock:
        if sid in blog_jobs:
            return False
        blog_jobs[sid] = time.time()

    def run():
        try:
            meta = load_meta(sid) or {}
            text = '\n'.join(transcript_lines(sid, True))
            blogpost.write(sdir(sid), meta.get('title', ''), text, ask)
        except docs.DocError as e:
            blogpost._set_state(sdir(sid), error=str(e))
        except Exception as e:  # noqa: BLE001
            print(f'[{sid[:8]}] blog post failed: {e}', flush=True)
            blogpost._set_state(sdir(sid), error='Something went wrong. Try again')
        finally:
            blog_jobs.pop(sid, None)
    threading.Thread(target=run, daemon=True).start()
    return True


letter_jobs = {}  # sid -> start time of Claude writing the issue
brief_job = {'running': False}


def start_letter(sid, ask=''):
    """Claude writes (or rewrites) the newsletter issue in the background. False when it is already writing."""
    with lock:
        if sid in letter_jobs:
            return False
        letter_jobs[sid] = time.time()

    def run():
        try:
            meta = load_meta(sid) or {}
            newsletter.write(sdir(sid), meta.get('title', ''), '\n'.join(transcript_lines(sid, True)), ask)
        except docs.DocError as e:
            newsletter._set_state(sdir(sid), error=str(e))
        except Exception as e:  # noqa: BLE001
            print(f'[{sid[:8]}] newsletter failed: {e}', flush=True)
            newsletter._set_state(sdir(sid), error='Something went wrong. Try again')
        finally:
            letter_jobs.pop(sid, None)
    threading.Thread(target=run, daemon=True).start()
    return True


def start_brief():
    """This week's material and Claude's ideas, in the background. False when it is already running."""
    with lock:
        if brief_job['running']:
            return False
        brief_job['running'] = True

    def run():
        try:
            newsletter.brief()
        except Exception as e:  # noqa: BLE001
            print(f'letter brief failed: {e}', flush=True)
        finally:
            brief_job['running'] = False
    threading.Thread(target=run, daemon=True).start()
    return True


lesson_jobs = {}  # sid -> start time of the lesson report being made


def my_lines(sid):
    """The owner's own lines with their mic time, for Gemini: [(seconds, text), ...]. lesson.py drops the "The room" ones."""
    return [(s['start'], s['text']) for s in assemble(sid) if s.get('spk', 'me') == 'me']


def lesson_mine(meta):
    """The mic seconds recorded with "This Mac" when some of the lesson used "The room", else None (all of it is the owner)."""
    spans = voice_spans(meta)
    if not any(v == 'room' for _, _, v in spans):
        return None
    return [(a, b) for a, b, v in spans if v == 'mac']


def start_lesson(sid):
    """Makes (or carries on with) the lesson report in the background. False when it is already running."""
    with lock:
        if sid in lesson_jobs:
            return False
        lesson_jobs[sid] = time.time()

    def run():
        try:
            meta = load_meta(sid) or {}
            lesson.run(sdir(sid), sid, meta.get('title', ''), met_of(meta), '\n'.join(transcript_lines(sid, True)),
                       my_lines(sid), pcm_path(sid), FFMPEG, DATA, mine=lesson_mine(meta), code=meta.get('lesson_lang') or 'en')
        except Exception as e:  # noqa: BLE001  one report failing never stops the server
            print(f'[{sid[:8]}] lesson report failed: {type(e).__name__}: {e}', flush=True)
            lesson._set(sdir(sid), running=None, claude={'state': 'error', 'error': 'Something went wrong. Press Make again'})
        finally:
            lesson_jobs.pop(sid, None)
    threading.Thread(target=run, daemon=True).start()
    return True


def lesson_pass():
    """Starts a report for each lesson whose text is ready and that still needs work (one at a time). Returns the id."""
    if lesson_jobs:
        return None
    for m in list_sessions():
        if m.get('purpose') == 'lesson' and m['status'] in ('done', 'partial') and lesson.needs_work(sdir(m['id'])):
            start_lesson(m['id'])
            return m['id']
    return None


def start_minutes(sid):
    meta = load_meta(sid)
    if meta.get('minutes_state') == 'running' and time.time() - meta.get('minutes_at', 0) < 900:
        return meta
    meta = update_meta(sid, minutes_state='running', minutes_error=None, minutes_at=time.time())
    threading.Thread(target=run_minutes, args=(sid,), daemon=True).start()
    return meta


def due_ms(due):
    """「2026-12-01」の形の期日だけ Desk の期日にする(ホーチミンの正午、Desk と同じ)。"""
    if not valid_date(due):
        return None
    d = datetime.datetime.fromisoformat(due + 'T12:00:00+07:00')
    return int(d.timestamp() * 1000)


def action_to_task(sid, index):
    from lifeos.lib import tasks
    with lock:
        meta = load_meta(sid)
        minutes = read_json(minutes_path(sid), None)
        if not minutes or not (0 <= index < len(minutes.get('actions') or [])):
            raise docs.DocError('That line is gone. Reload the page')
        act = minutes['actions'][index]
        if act.get('taskId'):
            return act['taskId']
        note = '\n'.join(x for x in [
            f'From the minutes of “{meta["title"]}” ({met_of(meta)})',
            f'Who: {act["who"]}' if act.get('who') else '',
            f'Due: {act["due"]}' if act.get('due') else '',
            f'http://localhost:{PORT}/?id={sid}'] if x)
        rec = tasks.add(act['what'], due=due_ms(act.get('due')), note=note, source='transcribe', source_ref=f'{sid}:{index}')
        act['taskId'] = rec['id']
        write_json(minutes_path(sid), minutes)
        return rec['id']


# ---------- Mac の音(会議の相手の声) ----------
# TatsukiAudioTap は open で起動する(画面収録の許可を Python ではなくそのアプリ自身に付けるため)。
# alive を5秒ごとに触り続け、録音画面が消えたらアプリは60秒で自分で止まる。

def touch(path):
    with open(path, 'a'):
        os.utime(path, None)


def start_tap(sid):
    folder = sdir(sid)
    if os.path.exists(os.path.join(folder, 'stop')):
        stop_tap(sid)  # 止めている途中のものが終わってから。2つが同じファイルに書かないように
    touch(os.path.join(folder, 'alive'))
    try:
        os.remove(os.path.join(folder, 'stop'))
    except FileNotFoundError:
        pass
    try:
        if TAP_CMD:
            subprocess.Popen(shlex.split(TAP_CMD) + ['record', folder], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        elif os.path.exists(TAP_APP):
            subprocess.run(['/usr/bin/open', '-n', '-g', '-a', TAP_APP, '--args', 'record', folder],
                           capture_output=True, timeout=15)
        else:
            update_meta(sid, tap_error='missing')
            return
        update_meta(sid, tap_started_at=time.time(), tap_error=None)
    except (OSError, subprocess.SubprocessError) as e:
        update_meta(sid, tap_error=str(e)[:200])


def tap_state(sid):
    """アプリが書く tap.json。5秒以上更新がなければ止まったものとして見せる。"""
    tap = read_json(os.path.join(sdir(sid), 'tap.json'), None)
    meta = load_meta(sid) or {}
    if meta.get('them_web'):
        return {'state': 'web'}
    if tap is None:
        if meta.get('tap_error') == 'missing':
            return {'state': 'error', 'error': 'missing'}
        return {'state': 'starting'}
    if tap.get('state') in ('starting', 'recording') and time.time() - tap.get('updated', 0) > 5:
        tap = {**tap, 'state': 'lost'}
    return tap


def stop_tap(sid, wait=True):
    folder = sdir(sid)
    if not os.path.isdir(folder):
        return
    touch(os.path.join(folder, 'stop'))
    deadline = time.time() + (8 if wait else 0)
    while time.time() < deadline:
        tap = read_json(os.path.join(folder, 'tap.json'), None)
        if tap is None or tap.get('state') in ('stopped', 'error') or time.time() - tap.get('updated', 0) > 5:
            return
        time.sleep(0.3)
    tap = read_json(os.path.join(folder, 'tap.json'), {}) or {}
    pid = tap.get('pid')
    if wait and pid:  # 応えないときだけ、名前を確かめてから止める
        name = subprocess.run(['ps', '-p', str(pid), '-o', 'comm='], capture_output=True, text=True).stdout
        if 'TatsukiAudioTap' in name or (TAP_CMD and name.strip()):
            try:
                os.kill(int(pid), signal.SIGTERM)
            except OSError:
                pass


def tend_taps():
    """録音中の会議のアプリを生かし続け、落ちていたら立ち上げ直す。keep_awake から5秒ごとに呼ぶ。"""
    now = time.time()
    for meta in list_sessions():
        if meta.get('mode') != 'meeting' or meta['status'] != 'recording' or current_voice(meta) != 'mac' or meta.get('them_web'):
            continue
        sid = meta['id']
        touch(os.path.join(sdir(sid), 'alive'))
        tap = tap_state(sid)
        if tap.get('state') == 'lost' and now - meta.get('tap_started_at', 0) > 30:
            print(f'[{sid[:8]}] meeting audio stopped; starting it again', flush=True)
            start_tap(sid)


def mix_tracks(sid, meta):
    """マイクと Mac の音を重ねて1本にする(再生と、Them が無いときの確認用)。文字起こしはトラックごとに行う。"""
    them = track_pcm(sid, 'them')
    if not file_size(them):
        return
    try:
        import audioop  # Python 3.12 まで。無ければ遅いが同じ計算をする
    except ImportError:
        audioop = None
    off = int(round(track_offset(meta, 'them') * RATE)) * 2
    tmp = mix_path(sid) + '.part'
    step = 1 << 20
    with open(pcm_path(sid), 'rb') as me_f, open(them, 'rb') as th_f, open(tmp, 'wb') as out:
        if off < 0:
            th_f.seek(-off)
            off = 0
        pos = 0
        while True:
            a = me_f.read(step)
            b = b''
            if pos + step > off:
                if pos < off:  # Them が始まる前の部分
                    gap = off - pos
                    b = b'\0' * gap + th_f.read(step - gap)
                else:
                    b = th_f.read(step)
            if not a and not b:
                break
            n = max(len(a), len(b)) & ~1
            a, b = a.ljust(n, b'\0')[:n], b.ljust(n, b'\0')[:n]
            if audioop:
                out.write(audioop.add(a, b, 2))
            else:
                x, y = array.array('h'), array.array('h')
                x.frombytes(a)
                y.frombytes(b)
                out.write(array.array('h', (max(-32768, min(32767, p + q)) for p, q in zip(x, y))).tobytes())
            pos += n
    os.replace(tmp, mix_path(sid))


def append_chunk(sid, offset, body, track='me'):
    """同じ位置を再送されても音声が重複しないよう、バイト位置で管理する。"""
    with lock:
        meta = load_meta(sid)
        if meta is None:
            return None
        path = track_pcm(sid, track)
        size = file_size(path)
        if size % 2:  # 書き込み途中で落ちた場合の端数
            with open(path, 'r+b') as f:
                f.truncate(size - 1)
            size -= 1
        if offset > size:
            return size  # 抜けがある。ブラウザ側は返されたsizeから送り直す
        skip = size - offset
        if skip < len(body):
            with open(path, 'ab') as f:
                f.write(body[skip:])
                f.flush()
                os.fsync(f.fileno())
            size += len(body) - skip
        if meta['status'] == 'recording':
            update_meta(sid, last_chunk=time.time())
        return size


def queue_transcription(sid, language=None, restart=False):
    with lock:
        meta = load_meta(sid)
        if meta is None:
            return None
        if restart:
            for track in ('me', 'them'):
                shutil.rmtree(os.path.join(sdir(sid), 'chunks' + track_suffix(track)), ignore_errors=True)
            for name in ('plan.json', 'plan-them.json', 'edits.json', 'speakers.json', 'diar.json'):
                try:
                    os.remove(os.path.join(sdir(sid), name))
                except FileNotFoundError:
                    pass
        fields = {'status': 'queued', 'error': None, 'failed_chunks': []}
        if language in LANGUAGES:
            fields['language'] = language
        if restart:
            fields.update(done_chunks=0, total_chunks=0)
        meta = update_meta(sid, **fields)
    wake.set()
    return meta


# ---------- 音声の分割 ----------

def quietest_offset(f, start, end):
    """[start, end) の中で最も静かな0.2秒の中央のバイト位置を返す。"""
    f.seek(start)
    raw = f.read(end - start)
    raw = raw[:len(raw) - len(raw) % 2]
    samples = array.array('h')
    samples.frombytes(raw)
    frame = RATE // 5
    best_i, best_e = 0, None
    for i in range(0, max(len(samples) - frame, 1), frame):
        energy = sum(abs(s) for s in samples[i:i + frame:4])
        if best_e is None or energy < best_e:
            best_i, best_e = i, energy
    return start + (best_i + frame // 2) * 2


def plan_chunks(sid, track='me'):
    path = os.path.join(sdir(sid), f'plan{track_suffix(track)}.json')
    plan = read_json(path)
    if plan is not None:
        return plan
    src = track_pcm(sid, track)
    size = file_size(src) & ~1
    target = CHUNK_SEC * BYTES_PER_SEC
    search = SEARCH_SEC * BYTES_PER_SEC
    plan, pos = [], 0
    if not size:
        write_json(path, plan)
        return plan
    with open(src, 'rb') as f:
        while pos < size:
            if size - pos <= target + search:
                plan.append([pos, size])
                break
            cut = quietest_offset(f, pos + target - search, pos + target)
            plan.append([pos, cut])
            pos = cut
    write_json(path, plan)
    return plan


def write_wav_slice(src, start, end, dest):
    with open(src, 'rb') as f, wave.open(dest, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        f.seek(start)
        left = end - start
        while left > 0:
            buf = f.read(min(left, 1 << 20))
            if not buf:
                break
            w.writeframes(buf)
            left -= len(buf)


# ---------- 文字起こし ----------

def collapse_repeats(segments):
    """音声認識特有の同じ文の繰り返し(4回以上連続)を1つにまとめる。"""
    out, i = [], 0
    while i < len(segments):
        j = i
        while j + 1 < len(segments) and segments[j + 1]['text'] == segments[i]['text']:
            j += 1
        if j - i + 1 >= 4:
            out.append({**segments[i], 'end': segments[j]['end']})
        else:
            out.extend(segments[i:j + 1])
        i = j + 1
    return out


def run_whisper(sid, wav, stem, language, duration, use_gpu):
    cmd = [WHISPER, '-m', MODEL, '-f', wav, '-l', language, '-t', '4', '-mc', '0',
           '-oj', '-of', stem, '-np', '--vad', '--vad-model', VAD_MODEL]
    if not use_gpu:
        cmd.append('-ng')
    timeout = max(600, duration * (8 if use_gpu else 12))
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    current['proc'] = proc
    with open(PID_FILE, 'w') as f:
        f.write(str(proc.pid))
    try:
        _, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        raise RuntimeError(f'Stopped after {int(timeout)} seconds without finishing')
    finally:
        current['proc'] = None
    if proc.returncode != 0:
        tail = err.decode('utf-8', 'replace').strip()[-300:]
        raise RuntimeError(f'Exit code {proc.returncode}: {tail}')
    with open(stem + '.json', encoding='utf-8', errors='replace') as f:
        return json.load(f).get('transcription', [])


def transcribe_chunk(sid, index, start, end, language, track='me', offset=0.0):
    """1区間を処理する。GPU2回→CPU1回の順に試す。全部失敗したら例外を投げる。"""
    work = os.path.join(sdir(sid), 'tmp')
    os.makedirs(work, exist_ok=True)
    name = f'{track}-{index:04d}'
    wav = os.path.join(work, f'{name}.wav')
    stem = os.path.join(work, name)
    write_wav_slice(track_pcm(sid, track), start, end, wav)
    duration = (end - start) / BYTES_PER_SEC
    base = start / BYTES_PER_SEC + offset
    last_error = None
    for use_gpu in (True, True, False):
        if current['sid'] != sid or load_meta(sid) is None or load_meta(sid)['status'] != 'transcribing':
            return None
        try:
            items = run_whisper(sid, wav, stem, language, duration, use_gpu)
            segments = []
            for item in items:
                text = item.get('text', '').strip()
                if text:
                    segments.append({'start': round(base + item['offsets']['from'] / 1000, 2),
                                     'end': round(base + item['offsets']['to'] / 1000, 2), 'text': text})
            return collapse_repeats(segments)
        except (RuntimeError, OSError, ValueError, KeyError) as e:
            last_error = str(e)
            print(f'[{sid[:8]}] part {index} failed (gpu={use_gpu}): {last_error}', flush=True)
    raise RuntimeError(last_error)


def copy_wav_data(src, dest):
    """WAVの音声部分だけを取り出す。afconvertは標準のwaveモジュールが読めない拡張形式を出すことがある。"""
    with open(src, 'rb') as f, open(dest, 'wb') as out:
        if f.read(4) != b'RIFF' or f.read(4) is None or f.read(4) != b'WAVE':
            raise RuntimeError('Could not read the converted audio')
        while True:
            head = f.read(8)
            if len(head) < 8:
                raise RuntimeError('The converted audio was empty')
            size = int.from_bytes(head[4:], 'little')
            if head[:4] == b'data':
                left = size
                while left > 0:
                    buf = f.read(min(left, 1 << 20))
                    if not buf:
                        break
                    out.write(buf)
                    left -= len(buf)
                return
            f.seek(size + size % 2, 1)


def convert_source(sid, meta):
    """取り込んだファイルをMac標準のafconvertで16kHzモノラルに変換する。"""
    src = os.path.join(sdir(sid), meta['source_file'])
    tmp = os.path.join(sdir(sid), 'converted.wav')
    result = subprocess.run(['/usr/bin/afconvert', '-f', 'WAVE', '-d', f'LEI16@{RATE}', '-c', '1', src, tmp],
                            capture_output=True, timeout=3600)
    if result.returncode != 0:
        raise RuntimeError("This file type can't be read. Use m4a, mp3, wav, aiff, aac or caf.")
    copy_wav_data(tmp, pcm_path(sid) + '.part')
    os.replace(pcm_path(sid) + '.part', pcm_path(sid))
    os.remove(tmp)
    os.remove(src)
    update_meta(sid, source_file=None)


def prepare_meeting(sid, meta):
    """録音が終わった会議：Mac の音のアプリを止め、2本の時刻のずれを決め、再生用に重ねる。"""
    stop_tap(sid)
    tap = read_json(os.path.join(sdir(sid), 'tap.json'), {}) or {}
    fields = {}
    if 'them_offset' not in meta:
        mic, them = meta.get('mic_start'), meta.get('them_start') or tap.get('started')
        fields['them_offset'] = round(them - mic, 3) if mic and them else 0.0
    if tap.get('apps'):
        fields['tap_apps'] = tap['apps']
    if fields:
        meta = update_meta(sid, **fields)
    if not os.path.exists(mix_path(sid)):
        mix_tracks(sid, meta)
    return meta


def process(sid):
    meta = load_meta(sid)
    current['sid'] = sid
    if meta.get('source_file'):
        update_meta(sid, status='converting')
        convert_source(sid, meta)
    if meta.get('mode') == 'meeting':
        meta = prepare_meeting(sid, meta)
    update_meta(sid, status='transcribing', started_at=time.time())
    plans = {t: plan_chunks(sid, t) for t in tracks(meta)}
    failed = []
    done = 0
    for t, plan in plans.items():
        cdir = os.path.join(sdir(sid), 'chunks' + track_suffix(t))
        os.makedirs(cdir, exist_ok=True)
        done += sum(os.path.exists(os.path.join(cdir, f'{i:04d}.json')) for i in range(len(plan)))
    update_meta(sid, total_chunks=sum(len(p) for p in plans.values()), done_chunks=done, resumed_chunks=done)
    for t, plan in plans.items():
        cdir = os.path.join(sdir(sid), 'chunks' + track_suffix(t))
        for i, (start, end) in enumerate(plan):
            path = os.path.join(cdir, f'{i:04d}.json')
            if os.path.exists(path):
                continue
            if load_meta(sid) is None or load_meta(sid)['status'] != 'transcribing':
                return
            off = track_offset(meta, t)
            try:
                segments = transcribe_chunk(sid, i, start, end, load_meta(sid)['language'], t, off)
            except RuntimeError as e:
                failed.append({'index': i, 'track': t, 'start': start / BYTES_PER_SEC + off,
                               'end': end / BYTES_PER_SEC + off, 'error': str(e)})
                update_meta(sid, failed_chunks=failed)
                continue
            if segments is None:
                return
            write_json(path, segments)
            done += 1
            update_meta(sid, done_chunks=done)
    shutil.rmtree(os.path.join(sdir(sid), 'tmp'), ignore_errors=True)
    needs_split = load_meta(sid).get('mode') == 'inperson' or has_room(load_meta(sid))
    if needs_split and not os.path.exists(os.path.join(sdir(sid), 'diar.json')):
        update_meta(sid, status='splitting')
        try:
            write_json(os.path.join(sdir(sid), 'diar.json'), diarize(sid))
            update_meta(sid, diar_error=None)
        except RuntimeError as e:
            print(f'[{sid[:8]}] speaker split failed: {e}', flush=True)
            update_meta(sid, diar_error=str(e)[:300])
        if load_meta(sid) is None:
            return
    update_meta(sid, status='partial' if failed else 'done', finished_at=time.time())


def diar_ready():
    return all(os.path.exists(p) for p in (DIAR_BIN, DIAR_SEG, DIAR_EMB))


DIAR_LINE = re.compile(r'^\s*([\d.]+)\s*--\s*([\d.]+)\s+speaker_(\d+)\s*$')


def diarize(sid):
    """マイク1本の録音を2人に分ける。[[start, end, 'A'|'B'], ...] を返す。先に話した人が A。"""
    if not diar_ready():
        raise RuntimeError("The speaker engine isn't installed. Run setup.sh once.")
    work = os.path.join(sdir(sid), 'tmp')
    os.makedirs(work, exist_ok=True)
    wav = os.path.join(work, 'diar.wav')
    size = pcm_size(sid) & ~1
    write_wav_slice(pcm_path(sid), 0, size, wav)
    duration = size / BYTES_PER_SEC
    meta = load_meta(sid) or {}
    n = people_of(meta) if meta.get('mode') == 'inperson' else 2  # the room parts of a meeting: me and the phone
    cmd = [DIAR_BIN, f'--clustering.num-clusters={n}', f'--segmentation.pyannote-model={DIAR_SEG}',
           f'--embedding.model={DIAR_EMB}', '--segmentation.num-threads=4', '--embedding.num-threads=4', wav]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    current['proc'] = proc
    try:
        out, _ = proc.communicate(timeout=max(600, duration))
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        raise RuntimeError('The speaker split took too long')
    finally:
        current['proc'] = None
        shutil.rmtree(work, ignore_errors=True)
    if proc.returncode != 0:
        raise RuntimeError(f'Exit code {proc.returncode}: {out.decode("utf-8", "replace").strip()[-300:]}')
    turns, names = [], {}
    for line in out.decode('utf-8', 'replace').splitlines():
        m = DIAR_LINE.match(line)
        if m:
            label = names.setdefault(m.group(3), 'ABCD'[min(len(names), 3)])
            turns.append([float(m.group(1)), float(m.group(2)), label])
    return turns


def speaker_for(seg, turns):
    """その行と最も長く重なる話者。重ならなければ最も近い話者。"""
    best, best_overlap, nearest, nearest_gap = None, 0.0, None, None
    for start, end, label in turns:
        overlap = min(seg['end'], end) - max(seg['start'], start)
        if overlap > best_overlap:
            best, best_overlap = label, overlap
        gap = max(start - seg['end'], seg['start'] - end, 0)
        if nearest_gap is None or gap < nearest_gap:
            nearest, nearest_gap = label, gap
    return best or nearest


def room_me_voice(mac_lines, turns, swap=False):
    """The room の間、どちらの声が自分か。This Mac の間にマイクで話していた声に近い方。無ければ先に話した方(A)。"""
    score = {}
    for x in mac_lines:
        for start, end, label in turns:
            overlap = min(x['end'], end) - max(x['start'], start)
            if overlap > 0:
                score[label] = score.get(label, 0) + overlap
    mine = max(score, key=score.get) if score else 'A'
    if swap:
        mine = 'B' if mine == 'A' else 'A'
    return mine


def norm_text(text):
    return re.sub(r'[\s、。,.!?！？「」"\'-]+', '', text).lower()


def drop_echo(me, them):
    """スピーカーで聞くと相手の声がマイクにも入る。Them とほぼ同じ時刻・同じ文の Me の行は消す。"""
    out = []
    for seg in me:
        near = ''.join(t['text'] for t in them if t['start'] < seg['end'] + 1.5 and t['end'] > seg['start'] - 1.5)
        a, b = norm_text(seg['text']), norm_text(near)
        if a and b and (a in b or difflib.SequenceMatcher(None, a, b).ratio() > 0.6):
            continue
        out.append(seg)
    return out


def assemble(sid):
    meta = load_meta(sid) or {}
    edits = read_json(os.path.join(sdir(sid), 'edits.json'), {})
    by_track = {}
    for t in tracks(meta):
        plan = read_json(os.path.join(sdir(sid), f'plan{track_suffix(t)}.json'), [])
        prefix = '' if t == 'me' else 't'
        rows = []
        for i in range(len(plan)):
            for j, seg in enumerate(read_json(os.path.join(sdir(sid), 'chunks' + track_suffix(t), f'{i:04d}.json'), [])):
                key = f'{prefix}{i}:{j}'
                rows.append({**seg, 'key': key, 'text': edits.get(key, seg['text'])})
        by_track[t] = rows
    mode = meta.get('mode')
    if mode == 'meeting':
        mid = lambda x: (x['start'] + x['end']) / 2
        on_mac = [x for x in by_track['me'] if voice_at(meta, mid(x)) == 'mac']
        in_room = [x for x in by_track['me'] if voice_at(meta, mid(x)) == 'room']
        me = [{**x, 'spk': 'me'} for x in drop_echo(on_mac, by_track.get('them', []))]
        turns = read_json(os.path.join(sdir(sid), 'diar.json'), None) if in_room else None
        if turns:
            mine = room_me_voice(on_mac, turns, meta.get('room_swap'))
            me += [{**x, 'spk': 'me' if speaker_for(x, turns) == mine else 'them'} for x in in_room]
        else:
            me += [{**x, 'spk': 'me'} for x in in_room]  # 声で分ける前・分けられなかったとき
        out = sorted(me + [{**x, 'spk': 'them'} for x in by_track.get('them', [])], key=lambda x: (x['start'], x['end']))
    else:
        out = by_track['me']
        turns = read_json(os.path.join(sdir(sid), 'diar.json'), None) if mode == 'inperson' else None
        if turns:
            out = [{**s, 'spk': speaker_for(s, turns) or 'A'} for s in out]
    fixes = read_json(os.path.join(sdir(sid), 'speakers.json'), {}) if mode in DEFAULT_SPEAKERS else {}
    for s in out:
        if s['key'] in fixes:
            s['spk'] = fixes[s['key']]
    return out


def transcript_lines(sid, with_time):
    """書き出しの行。話者があるときは「名前: 発言」で、同じ人が続く行は1つにまとめる。"""
    meta = load_meta(sid) or {}
    names = speakers_of(meta)
    rows = []
    for s in assemble(sid):
        spk = s.get('spk')
        if spk and rows and rows[-1][1] == spk:
            rows[-1][2].append(s['text'])
        else:
            rows.append([s['start'], spk, [s['text']]])
    sep = '' if meta.get('language') in ('ja', 'zh') else ' '
    out = []
    for start, spk, texts in rows:
        head = f'[{format_time(start)}] ' if with_time else ''
        who = f'{names.get(spk, spk)}: ' if spk else ''
        out.append(head + who + sep.join(texts))
    return out


def format_time(sec):
    sec = int(sec)
    return f'{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}'


def worker():
    # 前回の異常終了で残ったエンジンのプロセスを止める
    try:
        with open(PID_FILE) as f:
            pid = int(f.read())
        name = subprocess.run(['ps', '-p', str(pid), '-o', 'comm='], capture_output=True, text=True).stdout
        if 'whisper-cli' in name:
            os.kill(pid, 9)
    except (OSError, ValueError):
        pass
    while True:
        waiting = [m for m in reversed(list_sessions()) if m['status'] in ACTIVE]
        if not waiting:
            current['sid'] = None
            wake.wait(5)
            wake.clear()
            continue
        sid = waiting[0]['id']
        try:
            if not (os.path.exists(WHISPER) and os.path.exists(MODEL) and os.path.exists(VAD_MODEL)):
                raise RuntimeError("The speech engine isn't installed. Run setup.sh once.")
            process(sid)
        except Exception as e:  # 1件の失敗で全体を止めない
            print(f'[{sid[:8]}] error: {e}', flush=True)
            update_meta(sid, status='error', error=str(e))
        current['sid'] = None


stale_since = {}  # 録音の id -> 中断に気づいた時刻(monotonic。スリープ中は進まない)


def finish_stale():
    """途中で切れた録音(ふたを閉じた・画面を閉じた・再起動)を、本人が押さなくても文字にする。文字になると議事録ができる。
    スリープ明けに画面が録音を続けることがあるので、起きている時間で AUTO_FINISH_SEC 待つ。進めた id を返す。"""
    now = time.monotonic()
    stopped = {m['id']: m for m in list_sessions() if m['status'] == 'interrupted' and not m.get('auto')}
    for sid in [x for x in stale_since if x not in stopped]:
        del stale_since[sid]  # 続きが届いたか、本人が押した
    done = []
    for sid, meta in stopped.items():
        if now - stale_since.setdefault(sid, now) < AUTO_FINISH_SEC:
            continue
        if not 0 < pcm_size(sid) <= AUTO_FINISH_MAX * RATE * 2:
            continue
        with lock:
            fresh = load_meta(sid)
            if not fresh or fresh['status'] != 'recording' or time.time() - fresh.get('last_chunk', 0) <= RECORDING_STALE_SEC:
                continue
            if fresh.get('mode') == 'meeting':
                stop_tap(sid, wait=False)
            queue_transcription(sid)
        del stale_since[sid]
        print(f'[{sid[:8]}] recording stopped early; transcribing what was saved', flush=True)
        done.append(sid)
    return done


def keep_awake():
    """録音中と文字起こし中だけ、Macのスリープを止める。"""
    proc = None
    while True:
        try:
            tend_taps()
        except OSError as e:
            print(f'meeting audio check failed: {e}', flush=True)
        try:
            finish_stale()
        except Exception as e:  # この見回りが落ちても、スリープ止めは続ける
            print(f'stopped-early check failed: {type(e).__name__}', flush=True)
        try:
            lesson_pass()
        except Exception as e:  # noqa: BLE001
            print(f'lesson check failed: {type(e).__name__}', flush=True)
        busy = any(m['status'] in ACTIVE or m['status'] == 'recording' for m in list_sessions())
        if busy and proc is None:
            proc = subprocess.Popen(['/usr/bin/caffeinate', '-i', '-s', '-w', str(os.getpid())])
        elif not busy and proc is not None:
            proc.terminate()
            proc.wait()
            proc = None
        time.sleep(5)


# ---------- HTTP ----------

class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def send_mp3(self, sid, meta):
        """The recording as an MP3 to hand to other apps or AIs (2026-12-06)."""
        if meta['status'] == 'recording':
            return self.fail(409, 'Wait until the recording ends')
        try:
            out = make_mp3(sid)
        except Mp3Error as e:
            return self.fail(e.code, str(e))
        name = mp3_name(meta)
        size = file_size(out)
        self.send_response(200)
        self.send_header('Content-Type', 'audio/mpeg')
        self.send_header('Content-Length', str(size))
        self.send_header('Content-Disposition', f"attachment; filename=\"recording.mp3\"; filename*=UTF-8''{quote(name)}")
        self.end_headers()
        if self.command == 'HEAD':
            return
        with open(out, 'rb') as f:
            shutil.copyfileobj(f, self.wfile, 1 << 18)

    def send_body(self, code, body, ctype='application/json; charset=utf-8', extra=None):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def send_obj(self, obj, code=200):
        self.send_body(code, json.dumps(obj, ensure_ascii=False).encode('utf-8'))

    def fail(self, code, message):
        self.close_connection = True
        self.send_obj({'error': message}, code)

    def body(self):
        self.body_read = True
        return self.rfile.read(int(self.headers.get('Content-Length') or 0))

    def body_json(self):
        try:
            return json.loads(self.body() or b'{}')
        except ValueError:
            return {}

    def allowed(self):
        """他のWebサイトからこのサーバーを操作されないよう、自分の画面からの要求だけ受ける。"""
        host = (self.headers.get('Host') or '').split(':')[0]
        origin = self.headers.get('Origin')
        if host not in ('localhost', '127.0.0.1'):
            return False
        return origin is None or re.match(r'^http://(localhost|127\.0\.0\.1):\d+$', origin) is not None

    def route(self):
        url = urlparse(self.path)
        return url.path.strip('/').split('/'), parse_qs(url.query)

    def dispatch(self, method):
        if not self.allowed():
            return self.fail(403, 'Forbidden')
        parts, query = self.route()
        self.body_read = False
        try:
            self.handle_route(method, parts, query)
            # 読まなかった本文が残ると、同じ接続の次の要求が壊れる
            if not self.body_read and not self.close_connection:
                self.body()
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def do_GET(self):
        self.dispatch('GET')

    def do_HEAD(self):
        self.dispatch('GET')

    def do_POST(self):
        self.dispatch('POST')

    def do_PATCH(self):
        self.dispatch('PATCH')

    def do_PUT(self):
        self.dispatch('PUT')

    def do_DELETE(self):
        self.dispatch('DELETE')

    def handle_route(self, method, parts, query):
        if method == 'GET' and parts in ([''], ['index.html']):
            return self.send_file('index.html', 'text/html; charset=utf-8')
        if method == 'GET' and parts == ['worklet.js']:
            return self.send_file('worklet.js', 'text/javascript; charset=utf-8')
        if method == 'GET' and parts == ['floatcards.js']:  # Floating words: the same corner card the Desk draws
            with open(os.path.join(os.path.dirname(ROOT), 'floatcards.js'), 'rb') as f:
                return self.send_body(200, f.read(), 'text/javascript; charset=utf-8')
        if parts[0] != 'api':
            return self.fail(404, 'Not found')
        if parts[1:2] == ['floatcards']:  # the words, OK and Got it live in the Desk (4747): pass them through
            return self.floatcards_relay(method)
        if parts[1:] == ['status'] and method == 'GET':
            ready = all(os.path.exists(p) for p in (WHISPER, MODEL, VAD_MODEL))
            free = shutil.disk_usage(ROOT).free
            return self.send_obj({'engine_ready': ready, 'free_bytes': free, 'diar_ready': diar_ready(),
                                  'tap_ready': bool(TAP_CMD) or os.path.exists(TAP_APP), 'version': PAGE_VERSION})
        if parts[1:] == ['auto'] and method == 'GET':
            return self.send_obj(auto.view(check=query.get('check', ['0'])[0] == '1'))
        if parts[1:] == ['auto'] and method == 'POST':
            code, answer = auto.act(self.body_json())
            return self.send_obj(answer, code)
        if parts[1:] == ['upload'] and method == 'POST':
            return self.handle_upload(query)
        if parts[1:] == ['texts'] and method == 'POST':
            data = self.body_json()
            text = docs.clean(str(data.get('text') or ''))
            if not text:
                return self.fail(400, 'Paste some text first')
            if len(text) > docs.MAX_CHARS:
                return self.fail(400, f'This is longer than {docs.MAX_CHARS:,} characters. Split it into parts first')
            title = str(data.get('title') or '').strip() or text.split('\n', 1)[0][:60]
            return self.send_obj(public_meta(create_text_session(title, data.get('met'), text, {'kind': 'paste'})))
        if parts[1:] == ['gdoc', 'status'] and method == 'GET':
            return self.send_obj(docs.drive_status())
        if parts[1:] == ['gdoc', 'connect'] and method == 'POST':
            try:
                return self.send_obj({'url': docs.start_connect()})
            except docs.DocError as e:
                return self.fail(400, str(e))
        if parts[1:] == ['gdoc'] and method == 'POST':
            data = self.body_json()
            try:
                fid = docs.file_id(data.get('url'))
                old = find_by_src('gdoc', fid)
                if old and not data.get('again'):
                    return self.send_obj({**old, 'existing': True})
                got = docs.read_drive(fid)
            except docs.NotConnected as e:
                return self.send_obj({'error': str(e), 'connect': True}, 409)
            except docs.DocError as e:
                return self.fail(400, str(e))
            meta = create_text_session(got['title'], data.get('met') or got['met'], got['text'], {'kind': 'gdoc', 'id': got['id']})
            return self.send_obj(public_meta(meta))
        if parts[1:] == ['sessions']:
            if method == 'GET':
                return self.send_obj(list_sessions(query.get('q', [''])[0].strip()[:100]))
            if method == 'POST':
                data = self.body_json()
                language = data.get('language') if data.get('language') in LANGUAGES else 'ja'
                purpose = data.get('mode') if data.get('mode') in ('blog', 'lesson', 'letter') else ''
                mode = {'blog': 'mic', 'lesson': 'meeting', 'letter': 'mic'}.get(purpose) or (data.get('mode') if data.get('mode') in MODES else 'mic')
                lesson_lang = lesson.target(data.get('lesson_lang'))['code']
                if purpose == 'lesson':
                    language = 'en'  # lessons are mostly taught in English, whatever language they teach
                default = {'meeting': 'Meeting %Y-%m-%d %H:%M', 'inperson': 'Conversation %Y-%m-%d %H:%M'}
                lesson_fmt = 'Lesson %Y-%m-%d %H:%M' if lesson_lang == 'en' else lesson.TARGETS[lesson_lang]['name'] + ' lesson %Y-%m-%d %H:%M'
                fmt = {'blog': 'Blog %Y-%m-%d %H:%M', 'lesson': lesson_fmt, 'letter': 'Letter %Y-%m-%d %H:%M'}.get(purpose) or default.get(mode, 'Recording %Y-%m-%d %H:%M')
                title = str(data.get('title') or '')[:200] or time.strftime(fmt)
                voice = data.get('voice') if data.get('voice') in VOICES else 'mac'
                people = data.get('people') if data.get('people') in PEOPLE else 2
                return self.send_obj(public_meta(create_session(title, language, 'recording', 'recording', mode, voice, people, purpose, lesson_lang,
                                                                bool(data.get('them_web')))))
        if parts[1:] == ['letter', 'brief']:
            if method == 'GET':
                return self.send_obj({'brief': newsletter.last_brief(), 'running': brief_job['running']})
            if method == 'POST':
                start_brief()
                return self.send_obj({'running': True})
        if len(parts) >= 3 and parts[1] == 'sessions':
            return self.handle_session(method, parts[2], parts[3:], query)
        return self.fail(404, 'Not found')

    def handle_session(self, method, sid, rest, query):
        meta = load_meta(sid)
        if meta is None:
            return self.fail(404, 'Recording not found')
        if not rest:
            if method == 'GET':
                extra = {'tap': tap_state(sid)} if meta.get('mode') == 'meeting' else {}
                extra['minutes'] = read_json(minutes_path(sid), None)
                if meta.get('kind') == 'text':
                    return self.send_obj({**public_meta(meta), **extra, 'segments': [], 'text': read_text(sid)})
                return self.send_obj({**public_meta(meta), **extra, 'segments': assemble(sid)})
            if method == 'PATCH':
                data = self.body_json()
                fields = {}
                if 'title' in data:
                    fields['title'] = str(data.get('title') or '').strip()[:200] or meta['title']
                if isinstance(data.get('speakers'), dict):
                    allowed = DEFAULT_SPEAKERS.get(meta.get('mode'), {})
                    names = {k: str(v).strip()[:40] or allowed[k] for k, v in data['speakers'].items() if k in allowed}
                    fields['speakers'] = {**(meta.get('speakers') or {}), **names}
                if 'met' in data and valid_date(data['met']):
                    fields['met'] = data['met']
                if 'room_swap' in data and meta.get('mode') == 'meeting':
                    fields['room_swap'] = bool(data['room_swap'])
                return self.send_obj(public_meta(update_meta(sid, **fields) if fields else meta))
            if method == 'DELETE':
                if meta.get('auto') and meta['status'] == 'recording':  # erase it, and do not start again for this meeting
                    code, _ = auto.act({'op': 'discard', 'id': sid})
                    if code == 200 and not os.path.exists(sdir(sid)):
                        return self.send_obj({'ok': True})
                    # it ended in the meantime: erase it the usual way
                stop_tap(sid, wait=False)
                with lock:
                    update_meta(sid, status='deleted')
                    proc = current.get('proc')
                    if current.get('sid') == sid and proc:
                        proc.kill()
                    shutil.rmtree(sdir(sid), ignore_errors=True)
                return self.send_obj({'ok': True})
        action = rest[0] if rest else ''
        if meta.get('kind') == 'text' and action in ('chunk', 'finish', 'transcribe', 'split', 'voice', 'audio.wav', 'audio.mp3'):
            return self.fail(409, 'This entry is text, not a recording')
        if action == 'notes':
            return self.handle_notes(method, sid, meta, rest[1:])
        if action == 'photos' and method == 'GET' and len(rest) == 2 and re.fullmatch(r'\d+\.jpg', rest[1]):
            path = os.path.join(sdir(sid), 'photos', rest[1])
            if not os.path.exists(path):
                return self.fail(404, 'Not found')
            with open(path, 'rb') as f:
                return self.send_body(200, f.read(), 'image/jpeg', {'Cache-Control': 'private, max-age=3600'})
        if action == 'blog':
            return self.handle_blog(method, sid, meta, rest[1:])
        if action == 'letter':
            return self.handle_letter(method, sid, meta, rest[1:])
        if action == 'lesson':
            if meta.get('purpose') != 'lesson':
                return self.fail(404, 'Not a lesson')
            if method == 'GET':
                return self.send_obj({**lesson.view(sdir(sid)), 'busy': sid in lesson_jobs, 'target': lesson.target(meta.get('lesson_lang'))})
            if method == 'POST' and rest[1:] == ['again']:
                if meta['status'] in ACTIVE or meta['status'] == 'recording':
                    return self.fail(409, 'Wait until the text is ready')
                if sid in lesson_jobs:
                    return self.fail(409, 'The report is being made')
                lesson.again(sdir(sid))
                start_lesson(sid)
                return self.send_obj({**lesson.view(sdir(sid)), 'busy': True, 'target': lesson.target(meta.get('lesson_lang'))})
            return self.fail(404, 'Not found')
        if action == 'notes.txt' and method == 'GET':
            return self.send_body(200, notes.notes_text(sdir(sid)).encode('utf-8'), 'text/plain; charset=utf-8')
        if action == 'chunk' and method == 'POST':
            try:
                offset = int(query.get('offset', [''])[0])
            except ValueError:
                return self.fail(400, 'Bad offset')
            track = 'them' if query.get('track', [''])[0] == 'them' else 'me'
            if track == 'them' and not meta.get('them_web'):  # the app writes them.pcm in this one
                return self.fail(409, 'This recording does not take the other voice from the page')
            return self.send_obj({'size': append_chunk(sid, offset, self.body(), track)})
        if action == 'minutes':
            if method == 'POST' and len(rest) == 1:
                if meta['status'] in ACTIVE or meta['status'] == 'recording':
                    return self.fail(409, 'Wait until the text is ready')
                return self.send_obj(public_meta(start_minutes(sid)))
            if method == 'PUT' and len(rest) == 1:  # 本人の直し。タスクにした印は残す
                with lock:
                    old = read_json(minutes_path(sid), {}) or {}
                    new = docs.normalize_minutes(self.body_json().get('minutes') or {})
                    ids = {a['what']: a.get('taskId') for a in old.get('actions', []) if a.get('taskId')}
                    for a in new['actions']:
                        a['taskId'] = a.get('taskId') or ids.get(a['what'], '')
                    write_json(minutes_path(sid), {**old, **new, 'edited': time.time()})
                return self.send_obj({'ok': True})
            if method == 'POST' and rest[1:] == ['task']:
                try:
                    task_id = action_to_task(sid, int(self.body_json().get('index', -1)))
                except (docs.DocError, ValueError) as e:
                    return self.fail(400, str(e))
                except Exception as e:  # Desk が止まっているなど
                    return self.fail(502, f"Couldn't add the task to the Desk: {e}")
                return self.send_obj({'taskId': task_id})
        if action == 'clock' and method == 'POST':
            # 録音画面が、マイクの最初の音の時刻を知らせる(Them とのずれの計算に使う)
            data = self.body_json()
            key = 'them_start' if 'them_start' in data else 'mic_start'
            try:
                start = float(data.get(key))
            except (TypeError, ValueError):
                return self.fail(400, 'Bad time')
            if not meta.get(key):
                update_meta(sid, **{key: start})
            return self.send_obj({'ok': True})
        if action == 'voice' and method == 'POST':
            voice = self.body_json().get('voice')
            if meta.get('mode') != 'meeting' or voice not in VOICES:
                return self.fail(400, 'Unknown choice')
            if meta['status'] != 'recording':
                return self.fail(409, 'Only while recording')
            return self.send_obj(public_meta(switch_voice(sid, voice)))
        if action == 'tap' and method == 'GET':
            return self.send_obj(tap_state(sid))
        if action in ('finish', 'transcribe') and method == 'POST' and meta.get('auto') and meta['status'] == 'recording':
            auto.act({'op': 'stop', 'id': sid})
            return self.send_obj(public_meta(load_meta(sid)))
        if action == 'finish' and method == 'POST':
            if meta.get('mode') == 'meeting':
                stop_tap(sid, wait=False)
            return self.send_obj(public_meta(queue_transcription(sid)))
        if action == 'split' and method == 'POST':
            # 文字にした録音を、あとから2人に分ける
            if meta['status'] in ACTIVE or meta['status'] == 'recording' or meta.get('mode') == 'meeting':
                return self.fail(409, "This recording can't be split now")
            with lock:
                for name in ('diar.json', 'speakers.json'):
                    try:
                        os.remove(os.path.join(sdir(sid), name))
                    except FileNotFoundError:
                        pass
                people = self.body_json().get('people')
                update_meta(sid, mode='inperson', status='queued', diar_error=None,
                            people=people if people in PEOPLE else people_of(meta))
            wake.set()
            return self.send_obj(public_meta(load_meta(sid)))
        if action == 'transcribe' and method == 'POST':
            data = self.body_json()
            if meta['status'] in ACTIVE and not data.get('restart'):
                return self.send_obj(public_meta(meta))
            return self.send_obj(public_meta(queue_transcription(sid, data.get('language'), bool(data.get('restart')))))
        if action == 'segments' and method == 'PATCH':
            data = self.body_json()
            with lock:
                path = os.path.join(sdir(sid), 'edits.json')
                if 'spk' in data:  # この行の話者だけ直す
                    if data['spk'] not in DEFAULT_SPEAKERS.get(meta.get('mode'), {}):
                        return self.fail(400, 'Unknown speaker')
                    path = os.path.join(sdir(sid), 'speakers.json')
                    fixes = read_json(path, {})
                    fixes[str(data.get('key'))] = data['spk']
                    write_json(path, fixes)
                    return self.send_obj({'ok': True})
                edits = read_json(path, {})
                edits[str(data.get('key'))] = str(data.get('text', ''))
                write_json(path, edits)
            return self.send_obj({'ok': True})
        if action == 'audio.wav' and method == 'GET':
            return self.send_audio(sid)
        if action == 'audio.mp3' and method == 'GET':
            return self.send_mp3(sid, meta)
        if action == 'transcript.txt' and method == 'GET':
            with_time = query.get('ts', ['0'])[0] == '1'
            lines = transcript_lines(sid, with_time)
            body = ('\n'.join(lines) + '\n').encode('utf-8')
            return self.send_body(200, body, 'text/plain; charset=utf-8',
                                  {'Content-Disposition': 'attachment; filename="transcript.txt"'})
        return self.fail(404, 'Not found')

    def handle_notes(self, method, sid, meta, rest):
        """GET the list (with the links to show in the minutes), POST a note, DELETE one. During the recording a note keeps
        the second it was added at; after it (2026-11-29, the owner's wish) it is marked as added later (t: None)."""
        folder = sdir(sid)
        if method == 'GET' and not rest:
            return self.send_obj({'notes': notes.public(notes.load(folder)), 'materials': notes.materials(folder),
                                  'recording': meta['status'] == 'recording'})
        if method == 'POST' and not rest:
            if int(self.headers.get('Content-Length') or 0) > 1_000_000:
                return self.fail(413, f'A note can be at most {notes.NOTE_MAX:,} characters')
            live = meta['status'] == 'recording' and meta.get('kind') != 'text'
            t = file_size(pcm_path(sid)) / BYTES_PER_SEC if live else None
            try:
                note = notes.add(folder, self.body_json().get('text'), t)
            except ValueError as e:
                return self.fail(400, str(e))
            if note['links']:
                notes.read_later(folder, note['id'])
            return self.send_obj(note)
        if method == 'POST' and rest == ['photo']:
            self.body_read = True
            length = int(self.headers.get('Content-Length') or 0)
            if length > notes.PHOTO_MAX:
                return self.fail(413, 'A photo can be at most 25 MB')
            data = self.rfile.read(length)
            live = meta['status'] == 'recording' and meta.get('kind') != 'text'
            t = file_size(pcm_path(sid)) / BYTES_PER_SEC if live else None
            from urllib.parse import unquote
            try:
                note = notes.add_photo(folder, data, unquote(self.headers.get('X-File-Name') or 'photo.jpg'), t,
                                       unquote(self.headers.get('X-Caption') or ''))
            except ValueError as e:
                return self.fail(400, str(e))
            return self.send_obj(note)
        if method == 'PATCH' and len(rest) == 1 and rest[0].isdigit():
            try:
                note = notes.set_text(folder, int(rest[0]), self.body_json().get('text'))
            except ValueError as e:
                return self.fail(400, str(e))
            if note is None:
                return self.fail(404, 'Photo not found')
            return self.send_obj(note)
        if method == 'DELETE' and len(rest) == 1 and rest[0].isdigit():
            if not notes.remove(folder, int(rest[0])):
                return self.fail(404, 'Note not found')
            return self.send_obj({'ok': True})
        return self.fail(404, 'Not found')

    def handle_blog(self, method, sid, meta, rest):
        """The post a Blog recording becomes (blogpost.py). Writing runs in the background; the page polls GET."""
        folder = sdir(sid)
        if method == 'GET' and not rest:
            return self.send_obj({'post': blogpost.read(folder), 'state': blogpost.state(folder),
                                  'versions': blogpost.versions(folder), 'writing': blog_busy(sid)})
        if method == 'GET' and rest == ['preview']:
            return self.send_body(200, blogpost.preview(folder, sid).encode('utf-8'), 'text/html; charset=utf-8')
        if method == 'GET' and len(rest) == 2 and rest[0] == 'img':
            path = blogpost.photo_file(folder, rest[1])
            if not path:
                return self.fail(404, 'Not found')
            with open(path, 'rb') as f:
                return self.send_body(200, f.read(), 'image/jpeg')
        if method == 'POST' and not rest:
            if meta['status'] in ACTIVE or meta['status'] == 'recording':
                return self.fail(409, 'Wait until the text is ready')
            ask = str(self.body_json().get('ask') or '').strip()[:1000]
            if not start_blog(sid, ask):
                return self.fail(409, 'Claude is already writing it')
            return self.send_obj({'writing': True})
        try:
            if method == 'PUT' and not rest:
                data = self.body_json()
                return self.send_obj({'post': blogpost.save(folder, data.get('fields') or {}, data.get('body')), 'versions': blogpost.versions(folder)})
            if method == 'POST' and rest == ['restore']:
                return self.send_obj({'post': blogpost.restore(folder, str(self.body_json().get('id') or '')), 'versions': blogpost.versions(folder)})
            if method == 'POST' and rest == ['send']:
                return self.send_obj({'state': blogpost.send(folder)})
            if method == 'POST' and rest == ['queue']:
                return self.send_obj({'state': blogpost.queue(folder)})
        except docs.DocError as e:
            return self.fail(400, str(e))
        return self.fail(404, 'Not found')

    def handle_letter(self, method, sid, meta, rest):
        """The issue a Letter recording becomes (newsletter.py). Writing runs in the background; the page polls GET."""
        folder = sdir(sid)
        if method == 'GET' and not rest:
            return self.send_obj({'issue': newsletter.read(folder), 'state': newsletter.state(folder),
                                  'versions': newsletter.versions(folder), 'writing': sid in letter_jobs})
        if method == 'GET' and rest == ['preview']:
            return self.send_body(200, newsletter.preview(folder, sid).encode('utf-8'), 'text/html; charset=utf-8')
        if method == 'GET' and len(rest) == 2 and rest[0] == 'img':
            path = newsletter.photo_file(folder, rest[1])
            if not path:
                return self.fail(404, 'Not found')
            with open(path, 'rb') as f:
                return self.send_body(200, f.read(), 'image/jpeg')
        if method == 'POST' and not rest:
            if meta['status'] in ACTIVE or meta['status'] == 'recording':
                return self.fail(409, 'Wait until the text is ready')
            if not start_letter(sid, str(self.body_json().get('ask') or '').strip()[:1000]):
                return self.fail(409, 'Claude is already writing it')
            return self.send_obj({'writing': True})
        try:
            if method == 'PUT' and not rest:
                data = self.body_json()
                return self.send_obj({'issue': newsletter.save(folder, data.get('title'), data.get('body')), 'versions': newsletter.versions(folder)})
            if method == 'POST' and rest == ['restore']:
                return self.send_obj({'issue': newsletter.restore(folder, str(self.body_json().get('id') or '')), 'versions': newsletter.versions(folder)})
            if method == 'POST' and rest == ['send']:
                return self.send_obj({'state': newsletter.send(folder, sid)})
        except docs.DocError as e:
            return self.fail(400, str(e))
        return self.fail(404, 'Not found')

    def floatcards_relay(self, method):
        """Floating words (desk/floatcards.py): GET next, POST ok / known, relayed to the Desk server. Quiet when it is down."""
        import urllib.request
        import urllib.error
        url = (os.environ.get('FLOATCARDS_DESK_URL') or lesson.DESK).rstrip('/') + self.path
        data = self.body() if method == 'POST' else None
        req = urllib.request.Request(url, data=data, method=method, headers={'Content-Type': 'application/json'} if data is not None else {})
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=20) as r:
                return self.send_body(r.status, r.read(), r.headers.get('Content-Type') or 'application/json; charset=utf-8')
        except urllib.error.HTTPError as e:
            return self.send_body(e.code, e.read())
        except OSError:
            return self.send_obj({'cards': [], 'why': 'desk'})

    def send_file(self, name, ctype):
        with open(os.path.join(PUBLIC, name), 'rb') as f:
            self.send_body(200, f.read(), ctype)

    def handle_upload(self, query):
        self.body_read = True
        name = os.path.basename(query.get('name', ['audio'])[0])
        language = query.get('language', ['ja'])[0]
        length = int(self.headers.get('Content-Length') or 0)
        if not length:
            return self.fail(400, f'{os.path.basename(name)}: the file is empty')
        title = os.path.splitext(name)[0][:200] or 'Imported audio'
        if os.path.splitext(name)[1].lower() in docs.DOC_EXT:
            return self.handle_doc_upload(name, length, title)
        mode = 'inperson' if query.get('mode', [''])[0] == 'inperson' else 'mic'
        try:
            people = int(query.get('people', ['2'])[0])
        except ValueError:
            people = 2
        meta = create_session(title, language if language in LANGUAGES else 'ja', 'file', 'uploading', mode, 'mac', people)
        sid = meta['id']
        ext = re.sub(r'[^a-zA-Z0-9.]', '', os.path.splitext(name)[1])[:8]
        path = os.path.join(sdir(sid), 'source' + ext)
        left = length
        try:
            with open(path, 'wb') as f:
                while left > 0:
                    buf = self.rfile.read(min(left, 1 << 20))
                    if not buf:
                        raise ConnectionError
                    f.write(buf)
                    left -= len(buf)
        except (ConnectionError, OSError):
            shutil.rmtree(sdir(sid), ignore_errors=True)
            self.close_connection = True
            return None
        update_meta(sid, source_file=os.path.basename(path), status='queued')
        wake.set()
        return self.send_obj(public_meta(load_meta(sid)))

    def handle_doc_upload(self, name, length, title):
        """Word・PDF・テキストのファイル。文字を取り出して文の記録にする。元のファイルは残さない。"""
        if length > 50 * 1024 * 1024:
            self.close_connection = True
            return self.fail(400, 'This file is over 50 MB')
        tmp = tempfile.mkdtemp(dir=DATA)
        try:
            path = os.path.join(tmp, 'file' + os.path.splitext(name)[1].lower())
            left = length
            with open(path, 'wb') as f:
                while left > 0:
                    buf = self.rfile.read(min(left, 1 << 20))
                    if not buf:
                        self.close_connection = True
                        return None
                    f.write(buf)
                    left -= len(buf)
            try:
                text = docs.extract(path, name)
            except docs.DocError as e:
                return self.fail(400, f'{name}: {e}')
            meta = create_text_session(title, docs.guess_date(name), text, {'kind': 'file', 'name': name})
            return self.send_obj(public_meta(meta))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def send_audio(self, sid):
        src = play_path(sid)
        size = file_size(src) & ~1
        header = wav_header(size)
        total = size + len(header)
        start, end, code = 0, total - 1, 200
        match = re.match(r'bytes=(\d*)-(\d*)$', self.headers.get('Range') or '')
        if match and (match.group(1) or match.group(2)):
            if match.group(1):
                start = int(match.group(1))
                end = min(int(match.group(2) or end), end)
            else:
                start = max(total - int(match.group(2)), 0)
            code = 206
            if start > end:
                self.send_response(416)
                self.send_header('Content-Range', f'bytes */{total}')
                self.send_header('Content-Length', '0')
                self.end_headers()
                return
        self.send_response(code)
        self.send_header('Content-Type', 'audio/wav')
        self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Content-Length', str(end - start + 1))
        if code == 206:
            self.send_header('Content-Range', f'bytes {start}-{end}/{total}')
        self.end_headers()
        if self.command == 'HEAD':
            return
        if start < len(header):
            self.wfile.write(header[start:end + 1])
        pos = max(start - len(header), 0)
        left = end + 1 - max(start, len(header))
        with open(src, 'rb') as f:
            f.seek(pos)
            while left > 0:
                buf = f.read(min(left, 1 << 18))
                if not buf:
                    break
                self.wfile.write(buf)
                left -= len(buf)


def wav_header(size):
    le32 = lambda n: n.to_bytes(4, 'little')
    le16 = lambda n: n.to_bytes(2, 'little')
    return (b'RIFF' + le32(36 + size) + b'WAVEfmt ' + le32(16) + le16(1) + le16(1) + le32(RATE)
            + le32(BYTES_PER_SEC) + le16(2) + le16(16) + b'data' + le32(size))


class Here:
    """このファイルの名前を auto.py から使えるようにする(起動の仕方によらない)。"""
    def __getattr__(self, name):
        try:
            return globals()[name]
        except KeyError:
            raise AttributeError(name) from None


auto.attach(Here())


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64


def main():
    os.makedirs(SESSIONS, exist_ok=True)
    for meta in list_sessions():  # 取り込みの途中で落ちたものは、続きを受け取れないのでエラーにする
        if meta['status'] == 'uploading':
            update_meta(meta['id'], status='error', error="The import didn't finish. Choose the file again.")
        notes.resume(sdir(meta['id']))  # links that were being read when the server stopped
    server = Server(('127.0.0.1', PORT), Handler)  # このMacの中からだけ接続できる
    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=keep_awake, daemon=True).start()
    if PORT == 8791 or os.environ.get('TRANSCRIBE_AUTO'):  # a test copy never listens to this Mac by itself
        threading.Thread(target=auto.watch, daemon=True).start()
    print(f'Transcribe: http://localhost:{PORT}/', flush=True)
    server.serve_forever()


if __name__ == '__main__':
    main()
