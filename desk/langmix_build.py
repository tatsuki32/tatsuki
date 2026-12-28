"""Mixed languages (desk/langmix.js): the Desk's own labels in every language Google Translate lists, made once by Claude.

  python3 desk/langmix_build.py          fill what is missing (safe to stop and run again)
  python3 desk/langmix_build.py status   how many words each language has

Only the fixed English labels below are sent, never his data. Claude leaves a word out when it is not sure, so a rare
language can have few words or none. The result is desk/langmix.json: {"words": [...], "langs": {code: {"n": name, "w": {word: text}}}}.
"""
import json, os, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
import translate_langs

OUT = os.path.join(ROOT, "langmix.json")
MODEL = "claude-sonnet-5-6"
SKIP = {"en", "ja"}  # English is the line above; Japanese is his own language, so it is no contest
# label -> what it means here (a lone word is easy to translate wrongly)
WORDS = {
    "Home": "the start screen", "Today": "", "Tasks": "things to do", "Calendar": "", "Replies": "answers to messages",
    "Habits": "", "Notes": "written notes", "Settings": "", "Money": "", "Sleep": "noun", "Weight": "body weight",
    "Steps": "walking steps", "Workouts": "physical exercise", "Meals & Calories": "", "Screen Time": "time spent on screens",
    "Words": "vocabulary", "Cards": "flash cards", "Reader": "a screen for reading books", "Translate": "", "Language Map": "",
    "Learn videos": "videos to learn from", "Deadlines": "", "Bookings": "reservations", "People": "", "Minutes": "written record of a meeting",
    "Meeting check": "", "Notifications": "", "Reflections": "thoughts looking back", "Ideas": "", "Presents": "gifts",
    "Wins": "things achieved", "Followers": "", "Forms": "forms to fill in", "Genres": "", "Insights": "", "Summary": "",
    "Usage": "", "Tools": "", "Belongings": "things I own", "Secretary": "", "Talk": "conversation", "Agents": "helpers who do work",
    "Focus": "concentration", "Study Focus": "concentrated study", "Internet Speed": "", "Footprint": "carbon footprint",
    "Web History": "", "Accounts": "website accounts", "Bank Accounts": "", "Awaiting Reply": "", "Day": "one day", "Time": "",
    "Transcribe": "turn speech into text", "Team Board": "a notice board for a team", "Small Utilities": "small tools",
    "Projects": "", "Not doing": "decided not to do", "Done": "finished", "In progress": "", "Not started": "", "This week": "", "This month": "",
    "Tomorrow": "", "Yesterday": "", "Later": "", "Now": "", "Next": "", "Schedule": "", "Timeline": "", "Menu": "", "Keys": "keyboard keys",
    "Search": "", "Save": "", "Cancel": "", "Delete": "", "Edit": "", "Add": "", "Copy": "", "Close": "", "Start": "", "Stop": "",
    "Open": "verb", "Send": "", "Back": "go back", "Show more": "", "Try again": "", "Refresh": "", "Undo": "", "History": "",
    "Overview": "", "Budget": "", "Review": "", "Photo Picker": "a screen for choosing photos", "World News": "",
    "Daily World Heritage": "one World Heritage site a day", "Good morning": "", "Good afternoon": "", "Good evening": "",
}
LIST = list(WORDS)


def ask(codes, run=subprocess.run):
    langs = "\n".join(f"{c}: {translate_langs.NAMES[c]}" for c in codes)
    words = "\n".join(f"{i}. {w}" + (f"  ({n})" if n else "") for i, (w, n) in enumerate(WORDS.items(), 1))
    prompt = f"""Translate these app screen labels into each language below. Use the usual word a native speaker expects on a
screen, in that language's normal script, as short as the English. The words in brackets explain the meaning; do not translate them.
Leave a number out if you are not sure the word is right in that exact language. Never guess, never borrow from a related language,
never put the English word unless speakers really use it. An empty object is a fine answer for a language you do not know well.

Languages:
{langs}

Labels:
{words}

Answer with JSON only: {{"<code>": {{"<number>": "<text>"}}}}"""
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "CLAUDECODE")}
    r = run(["claude", "-p", "--safe-mode", "--no-session-persistence", "--model", MODEL, "--tools", ""], input=prompt,
            capture_output=True, text=True, timeout=900, env=env, cwd="/")
    m = re.search(r"\{.*\}", r.stdout, re.S)
    if not m:
        raise RuntimeError((r.stdout + r.stderr)[:300])
    return json.loads(m.group(0))


def clean(raw, codes):
    """Only asked languages, real numbers, short one-line text; the same text as the English is no contest."""
    out = {}
    for c in codes:
        got = {}
        for k, v in (raw.get(c) or {}).items():
            if not (str(k).isdigit() and 1 <= int(k) <= len(LIST) and isinstance(v, str)):
                continue
            w, v = LIST[int(k) - 1], " ".join(v.split())
            if v and len(v) <= 48 and v.lower() != w.lower() and not re.search(r"[<>{}\[\]]", v):
                got[w] = v
        out[c] = {"n": translate_langs.NAMES[c], "w": got}
    return out


def load():
    try:
        with open(OUT, encoding="utf-8") as f:
            return json.load(f)
    except OSError:
        return {"langs": {}}


def main():
    d = load()
    if sys.argv[1:] == ["status"]:
        n = {c: len(x["w"]) for c, x in d["langs"].items()}
        print(len(n), "languages asked,", sum(v > 0 for v in n.values()), "with words,", sum(n.values()), "texts")
        print("few or none:", {c: v for c, v in n.items() if v < 30})
        return
    todo = [c for c in translate_langs.NAMES if c not in SKIP and c not in d["langs"]]
    groups = [todo[i:i + 6] for i in range(0, len(todo), 6)]

    def one(g):
        try:
            return clean(ask(g), g)
        except Exception as e:
            print("failed", g, str(e)[:200], flush=True)
            return {}
    with ThreadPoolExecutor(6) as ex:
        for f in as_completed([ex.submit(one, g) for g in groups]):
            d["langs"].update(f.result())
            d["words"] = LIST
            with open(OUT + ".tmp", "w", encoding="utf-8") as fh:
                json.dump(d, fh, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
            os.replace(OUT + ".tmp", OUT)
            print(len(d["langs"]), "done", flush=True)


if __name__ == "__main__":
    main()
