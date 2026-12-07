#!/usr/bin/env python3
"""Monthly mentor talks for the 2027 plan (/mentor).

Five fictional mentors live in desk/data/mentor/personas/<id>.md (private).
This script only gathers what a talk needs and saves what came out of it:

  python3 desk/mentor.py list                 # the five mentors and their next date
  python3 desk/mentor.py context <id>         # persona, plan, past notes, open homework (JSON)
  python3 desk/mentor.py save <id> <file> [--homework "..."]
                                              # keep the notes, and the homework as a Desk task
  python3 desk/mentor.py plan-refresh <read_doc.json>
                                              # rewrite the plan text from a Google Docs read

Everything stays in desk/data/ (git-ignored). Nothing is sent anywhere.
"""
import calendar
import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("DESK_DATA_DIR") or os.path.join(ROOT, "data")
MENTOR = os.path.join(DATA, "mentor")
PLAN_TXT = os.path.join(DATA, "plan", "plan-2027.txt")

ORDER = ["mind", "habit", "money", "manager", "founder"]
ROLE = {"mind": "Mind care", "habit": "Habits", "money": "Money",
        "manager": "Manager", "founder": "Founder"}
DAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}


def _schedule():
    try:
        with open(os.path.join(MENTOR, "schedule.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"mentors": {}}


def _persona_path(mid):
    return os.path.join(MENTOR, "personas", mid + ".md")


def name_of(mid):
    """The persona's name from its first heading, e.g. '真柴 遥（ましば はるか）'."""
    try:
        with open(_persona_path(mid), encoding="utf-8") as f:
            head = f.readline().strip().lstrip("# ")
    except OSError:
        return ""
    if "「" in head:
        return head.split("「", 1)[1].split("」", 1)[0].strip()
    for sep in ("：", ":"):
        if sep in head:
            head = head.split(sep, 1)[1]
    return head.strip()


def next_date(rule, start, today=None):
    """Next date for a monthly rule like '1MO' (first Monday) on or after today."""
    today = today or dt.date.today()
    n, wd = int(rule[0]), DAYS[rule[1:]]
    first_from = dt.date(2027, 1, 1)
    y, m = today.year, today.month
    for _ in range(14):
        days = [d for d in calendar.Calendar().itermonthdates(y, m) if d.month == m and d.weekday() == wd]
        d = days[n - 1]
        if d >= today and d >= first_from:
            return d.isoformat() + " " + start
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return ""


def _notes_dir(mid):
    return os.path.join(MENTOR, "notes", mid)


def past_notes(mid, keep=3):
    d = _notes_dir(mid)
    try:
        names = sorted(n for n in os.listdir(d) if n.endswith(".md"))
    except OSError:
        return []
    out = []
    for n in names[-keep:]:
        with open(os.path.join(d, n), encoding="utf-8") as f:
            out.append({"date": n[:-3], "text": f.read()})
    return out


def open_homework(mid):
    """Desk tasks made by earlier talks with this mentor that are not finished."""
    sys.path.insert(0, os.path.dirname(ROOT))
    try:
        from lifeos.lib import tasks
        rows = tasks.all_tasks()
    except Exception as e:  # the Desk may be down; the talk still works
        return [{"error": str(e)}]
    return [{"id": t["id"], "title": t.get("title"), "status": t.get("status")}
            for t in rows if t.get("source") == "mentor"
            and str(t.get("sourceRef", "")).startswith(mid + ":")
            and t.get("status") not in ("done", "dropped", "archived")]


def context(mid):
    if mid not in ORDER:
        raise SystemExit("unknown mentor: " + mid + " (one of " + ", ".join(ORDER) + ")")
    sch = _schedule().get("mentors", {}).get(mid, {})
    with open(_persona_path(mid), encoding="utf-8") as f:
        persona = f.read()
    try:
        with open(PLAN_TXT, encoding="utf-8") as f:
            plan = f.read()
    except OSError:
        plan = ""
    notes = past_notes(mid)
    return {
        "id": mid, "role": ROLE[mid], "name": name_of(mid),
        "today": dt.date.today().isoformat(),
        "first_talk": not notes,
        "minutes": 30 if not notes else sch.get("min", 50),
        "next": next_date(sch["rule"], sch["start"]) if sch.get("rule") else "",
        "persona": persona, "plan": plan,
        "past_notes": notes, "open_homework": open_homework(mid),
    }


def save(mid, path, homework=""):
    if mid not in ORDER:
        raise SystemExit("unknown mentor: " + mid)
    with open(path, encoding="utf-8") as f:
        text = f.read().strip()
    if not text:
        raise SystemExit("empty notes")
    day = dt.date.today().isoformat()
    os.makedirs(_notes_dir(mid), exist_ok=True)
    out = os.path.join(_notes_dir(mid), day + ".md")
    mode = "a" if os.path.exists(out) else "w"
    with open(out, mode, encoding="utf-8") as f:
        f.write(("\n\n---\n\n" if mode == "a" else "") + text + "\n")
    task = None
    if homework.strip():
        sys.path.insert(0, os.path.dirname(ROOT))
        from lifeos.lib import tasks
        task = tasks.add("Mentor homework (" + ROLE[mid] + "): " + homework.strip(),
                         note="From the monthly talk with " + name_of(mid) + " on " + day + ".",
                         source="mentor", source_ref=mid + ":" + day)
    return {"saved": out, "task": task and task["id"]}


def plan_text(doc):
    """Plain text of a Google Docs read_doc JSON (headings as #N, tables as | rows |)."""
    c = doc.get("content", doc)
    lines = ["TITLE " + str(c.get("title", ""))]

    def para(p):
        return "".join(x.get("textRun", {}).get("content", "") for x in p.get("elements", []))

    def body(items):
        for e in items:
            if "paragraph" in e:
                s = para(e["paragraph"]).rstrip()
                st = e["paragraph"].get("paragraphStyle", {}).get("namedStyleType", "")
                if s.strip():
                    lines.append(("#" + st[-1] + " " if st.startswith("HEADING") else "") + s)
            elif "table" in e:
                for r in e["table"].get("tableRows", []):
                    cells = [" ".join(para(q["paragraph"]).strip() for q in cell.get("content", []) if "paragraph" in q)
                             for cell in r.get("tableCells", [])]
                    lines.append("| " + " | ".join(cells) + " |")

    def tabs(ts):
        for t in ts:
            lines.append("\n=== TAB " + str(t.get("tabProperties", {}).get("title", "")))
            body(t.get("documentTab", {}).get("body", {}).get("content", []))
            tabs(t.get("childTabs", []))

    tabs(c.get("tabs", []))
    return "\n".join(lines) + "\n"


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return
    cmd = argv[0]
    if cmd == "list":
        sch = _schedule().get("mentors", {})
        for mid in ORDER:
            s = sch.get(mid, {})
            nx = next_date(s["rule"], s["start"]) if s.get("rule") else ""
            print(f"{mid:8} {ROLE[mid]:10} {name_of(mid)}  next: {nx}  talks: {len(past_notes(mid, 999))}")
    elif cmd == "context" and len(argv) == 2:
        print(json.dumps(context(argv[1]), ensure_ascii=False, indent=1))
    elif cmd == "save" and len(argv) >= 3:
        hw = argv[argv.index("--homework") + 1] if "--homework" in argv else ""
        print(json.dumps(save(argv[1], argv[2], hw), ensure_ascii=False))
    elif cmd == "plan-refresh" and len(argv) == 2:
        with open(argv[1], encoding="utf-8") as f:
            text = plan_text(json.load(f))
        os.makedirs(os.path.dirname(PLAN_TXT), exist_ok=True)
        with open(PLAN_TXT, "w", encoding="utf-8") as f:
            f.write(text)
        print(json.dumps({"saved": PLAN_TXT, "chars": len(text)}))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
