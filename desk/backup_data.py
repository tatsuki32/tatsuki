#!/usr/bin/env python3
"""Tatsuki's Desk — keeps desk/data/ in its own private repository (launchd, every 15 minutes).

desk/data/ is a separate git repository, ignored by the public code repository. A commit and push happen only
when something changed, and only after the scan below passes. The log holds file names and counts, never contents.

  python3 backup_data.py          one pass
  python3 backup_data.py --init URL   makes desk/data a repository with that private remote (once)
"""
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
# 2026-12-18, the person's wish: everything goes to the private backup, nothing is left out because it is personal
# (the repository is private). Left out now are only things that are not information or that GitHub cannot hold:
#  - *.pcm: raw recordings (about 115 MB an hour). Each finished one is copied first as a small .backup.m4a
#    (AAC, 32 kbps mono, about 14 MB an hour) next to it, and that copy is what goes into the backup.
#  - temporary files and caches made again by the Desk: Glance's photos (deleted after 24 hours), rendered PDF pages,
#    read-aloud and voice caches, AI Tatsuki's training candidates (cut again from the recordings), *.pt tensors.
#  - any single file over 95 MB (GitHub refuses over 100 MB), and any file that looks like it holds a key or a
#    password; both are listed in .git/info/exclude (not in .gitignore) and named in the log, so the rest still goes.
IGNORE = "*.lock\n.*.tmp\n.published\n.DS_Store\n__pycache__/\n*.pid\n*.pcm\nglance/shots/\nglance/.shot-*/\nglance/.pending/\nglance/.act-live/\nreader/pages/**/*.png\nreader/tts/cache/\nreader/tts/omni/\naitatsuki/say/\naitatsuki/train/cand/\n*.pt\n*.blend1\n"
# what the data folder's .gitignore held before 2026-12-18; these lines are taken out of it again
OLD_IGNORE = ['wise/', 'whatsapp/', 'line/', 'presents.json', 'heritage/', 'screentime/', 'glance/', 'netspeed/', 'wifilogin/', 'footprint/', 'mailclean/', 'ideas/', 'ideas.js', 'docs/ideas/', 'bank/', 'accounts/', 'notify/', 'tgnotify/', 'webhistory/', 'transcribe/', 'claude-usage/', 'lifelog/', 'body/', 'people/', 'lifeos/secrets/', 'posts/', 'site/', 'videos/', 'instagram/', 'igfans/', 'forms/', 'book/', 'reader/', 'minutes/', 'langmap/raw/', 'rhizomebox/files/', 'unimail/', 'deadlines/', 'reflect/transcribe-voice/', 'dailymail/', 'aitatsuki/', 'ainote/', 'insights/', 'poststats/', 'reel/']
BIG = 95 * 1024 * 1024
BINARY = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic", ".pdf", ".epub", ".mp3", ".m4a", ".wav", ".mp4", ".mov",
          ".webm", ".pcm", ".vrm", ".glb", ".blend", ".zip", ".pt", ".onnx", ".bin", ".sqlite", ".db", ".pdf")
FFMPEG = os.path.join(ROOT, "omnivoice", "engine", "gsv", "bin", "ffmpeg")
BRANCH = "main"
# things that must not leave this Mac even privately: keys and passwords in the clear
SECRETS = re.compile(
    r"sk-ant-[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9]{32,}|ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|gho_[A-Za-z0-9]{30,}"
    r"|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|xox[abps]-[A-Za-z0-9-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|\b(?:password|passwd|api[_-]?key|secret|token)\\?\"?\s*[:=]\s*\\?\"?[A-Za-z0-9_\-+/=!@#$%^&*]{8,}",
    re.IGNORECASE,
)


def log(msg):
    print(time.strftime("%F %T ") + msg, flush=True)


def git(*args, check=True):
    return subprocess.run(["git", "-C", DATA, *args], check=check, capture_output=True, text=True, timeout=120)


def is_repo():
    return os.path.isdir(os.path.join(DATA, ".git"))


def changed_files():
    """Paths git would add, relative to data/."""
    out = git("status", "--porcelain", "--untracked-files=all", "-z").stdout
    parts = out.split("\0")
    files, i = [], 0
    while i < len(parts) and parts[i]:
        entry = parts[i]
        status, path = entry[:2], entry[3:]
        if "R" in status or "C" in status:
            i += 1  # the old name follows; only the new one holds content
        files.append(path)  # a deleted file too: "git add -A -- <path>" records the deletion
        i += 1
    return files


# "secret: EXPORT_KEY" names a secret kept elsewhere (wrangler secret, keychain); it holds no value
SECRET_NAME = re.compile(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+")  # needs an underscore: a bare run of capitals can be a real token


def looks_secret(text):
    """True when the text holds something that looks like a key or password. A name in capitals is not one."""
    for m in SECRETS.finditer(text):
        value = re.split(r"[:=]", m.group(0), maxsplit=1)
        if len(value) == 2 and SECRET_NAME.fullmatch(value[1].strip(" \t\\\"")):
            continue
        return True
    return False


def leaks(files):
    """The files holding something that looks like a secret. Contents are never printed."""
    hits = []
    for path in files:
        if path.startswith("uploads/") or path.lower().endswith(BINARY):  # binary: a chance match means nothing
            continue
        try:
            with open(os.path.join(DATA, path), encoding="utf-8", errors="ignore") as f:
                if looks_secret(f.read()):
                    hits.append(path)
        except OSError:
            continue
    return hits


def ensure_ignore():
    """Writes IGNORE into the data folder's .gitignore, takes out the lines of OLD_IGNORE, keeps any other line."""
    os.makedirs(DATA, exist_ok=True)
    path = os.path.join(DATA, ".gitignore")
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        lines = []
    keep = [l for l in lines if l not in OLD_IGNORE]
    keep += [l for l in IGNORE.splitlines() if l not in keep]
    text = "\n".join(keep) + "\n"
    if lines != keep:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    for d in ("bank", "accounts"):  # these folders used to ignore themselves with a single "*"
        guard = os.path.join(DATA, d, ".gitignore")
        try:
            with open(guard, encoding="utf-8") as f:
                if f.read().strip() == "*":
                    os.remove(guard)
        except OSError:
            pass


def set_exclude(paths):
    """The files left out this time (too big, or looking like a secret), in .git/info/exclude between markers."""
    path = os.path.join(DATA, ".git", "info", "exclude")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        text = ""
    begin, end = "# desk-backup: begin", "# desk-backup: end"
    if begin in text:
        text = text[:text.index(begin)] + text[text.index(end) + len(end):].lstrip("\n") if end in text else text[:text.index(begin)]
    block = "\n".join(["/" + p.replace("[", "\\[").replace("*", "\\*").replace("?", "\\?") for p in sorted(paths)])
    if block:
        text = text.rstrip("\n") + ("\n" if text.strip() else "") + f"{begin}\n{block}\n{end}\n"
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def compress_recordings():
    """Each raw recording (*.pcm, 16 kHz 16-bit mono) unchanged for 10 minutes gets a small <name>.backup.m4a next
    to it, made again when the recording changes. Returns how many were made."""
    if not os.path.exists(FFMPEG):
        return 0
    made = 0
    for top, dirs, files in os.walk(DATA):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in files:
            if not name.endswith(".pcm"):
                continue
            src = os.path.join(top, name)
            out = src[:-4] + ".backup.m4a"
            try:
                st = os.stat(src)
                if time.time() - st.st_mtime < 600 or st.st_size < 32000:
                    continue  # still being recorded, or empty
                if os.path.exists(out) and os.stat(out).st_mtime >= st.st_mtime:
                    continue
                tmp = out + ".tmp.m4a"
                subprocess.run([FFMPEG, "-nostdin", "-loglevel", "error", "-y", "-f", "s16le", "-ar", "16000", "-ac", "1",
                                "-i", src, "-c:a", "aac", "-b:a", "32k", tmp], check=True, timeout=1800)
                os.replace(tmp, out)
                made += 1
            except (OSError, subprocess.SubprocessError):
                try:
                    os.remove(out + ".tmp.m4a")
                except OSError:
                    pass
    return made


def init(url):
    os.makedirs(DATA, exist_ok=True)
    if not is_repo():
        git("init", "-q", "-b", BRANCH)
    ensure_ignore()
    if git("remote", check=False).stdout.strip():
        git("remote", "set-url", "origin", url)
    else:
        git("remote", "add", "origin", url)
    log("ready")


CHURN = 5 * 1024 * 1024   # a changing file this big is sent at most once a day (a database read every hour, say)
CHUNK = 700 * 1024 * 1024  # one push stays well under GitHub's 2 GB a push


def _size(path):
    try:
        return os.path.getsize(os.path.join(DATA, path))
    except OSError:
        return 0


def _sent_state():
    path = os.path.join(DATA, ".git", "desk-big-sent.json")
    try:
        with open(path, encoding="utf-8") as f:
            return path, json.load(f)
    except (OSError, ValueError):
        return path, {}


def push():
    ahead = git("rev-list", "--count", f"origin/{BRANCH}..HEAD", check=False)
    if ahead.returncode == 0 and ahead.stdout.strip() == "0":
        return True
    try:
        subprocess.run(["git", "-C", DATA, "push", "-q", "-u", "origin", BRANCH], check=True, capture_output=True,
                       text=True, timeout=3600)
        log("sent")
        return True
    except subprocess.CalledProcessError as e:
        why = (e.stderr or "").strip().splitlines()[-1:] or ["?"]
        log("not sent, will try again: " + why[0][:200])
        return False
    except subprocess.TimeoutExpired:
        log("not sent, will try again: the push took over an hour")
        return False


def backup():
    if not is_repo():
        return log("not set up: run backup_data.py --init <private repository URL>")
    import fcntl
    lock = open(os.path.join(DATA, ".git", "desk-backup.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return log("an earlier backup is still running")  # the first full backup takes long; launchd starts every 15 min
    try:
        _backup()
    finally:
        lock.close()


def _backup():
    ensure_ignore()
    made = compress_recordings()
    if made:
        log(f"compressed {made} recordings")
    set_exclude([])
    files = changed_files()
    big = [p for p in files if _size(p) > BIG]
    hits = leaks([p for p in files if p not in big])
    if big:
        log("left out, over 95 MB (GitHub refuses over 100 MB): " + ", ".join(big))
    if hits:
        log("left out, looks like a key or a password: " + ", ".join(hits))
    set_exclude(big + hits)
    files = [p for p in files if p not in big and p not in hits]
    # a big file that changes often goes at most once a day, so the history does not fill with copies of it
    state_path, sent = _sent_state()
    now = time.time()
    tracked = set(git("ls-files", "-z").stdout.split("\0"))
    later = [p for p in files if p in tracked and _size(p) > CHURN and now - sent.get(p, 0) < 86400]
    files = [p for p in files if p not in later]
    if files:
        # in pieces of at most CHUNK bytes, each pushed before the next (the first full backup is several GB)
        chunk, size, n, done = [], 0, 0, 0
        for p in sorted(files) + [None]:
            s = _size(p) if p else 0
            if p is None or (chunk and size + s > CHUNK):
                # names go in on stdin, literally (thousands of names, and names may hold * or [)
                subprocess.run(["git", "-C", DATA, "--literal-pathspecs", "add", "-A", "--pathspec-from-file=-",
                                "--pathspec-file-nul"], input="\0".join(chunk), text=True, check=True,
                               capture_output=True, timeout=1800)
                git("-c", "user.name=Tatsuki's Desk", "-c", "user.email=desk@localhost", "commit", "-q", "-m",
                    time.strftime("backup %F %T") + (f" ({n + 1})" if p or n else ""), check=False)
                n += 1
                for q in chunk:
                    if _size(q) > CHURN:
                        sent[q] = now
                done += len(chunk)
                if p is not None and not push():
                    break
                chunk, size = [], 0
            if p is not None:
                chunk.append(p)
                size += s
        with open(state_path, "w", encoding="utf-8") as f:
            json.dump(sent, f)
        log(f"saved {done} of {len(files)} files" + (f", {len(later)} big changed files wait for tomorrow" if later else ""))
    push()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--init"] and len(sys.argv) == 3:
        init(sys.argv[2])
    else:
        backup()
