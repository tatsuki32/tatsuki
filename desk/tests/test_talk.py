"""Talk (#talk): the checks on Claude's answer (desk/talk.py) and the talk-pure block of index.html, run in node.
Made-up people only; no Claude."""
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

DESK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, DESK)
import talk  # noqa: E402

HTML = open(os.path.join(DESK, "index.html"), encoding="utf-8").read()
NODE = shutil.which("node")
TODAY = datetime.date(2026, 12, 26)
TEXT = "僕: 資料は 週明けに送ります。\n山田: 会場は僕が「渋谷」で押さえるね"


def answer(**p):
    base = {"text": "資料を送る", "task": "Send the slides", "owner": "me", "due": "2026-12-28", "quote": "資料は週明けに送ります"}
    return {"who": "山田さん", "me": ["a"] * 9, "them": None, "agreed": [{**base, **p}], "think": list("abcd"), "unclear": [], "line": "x\ny"}


class Tidy(unittest.TestCase):
    def one(self, talked=TODAY, **p):
        return talk.tidy(answer(**p), TEXT, talked, TODAY)["agreed"][0]

    def test_a_real_quote_stays_and_a_made_up_one_goes(self):
        self.assertTrue(self.one()["quote"])
        self.assertTrue(self.one(quote="会場は僕が渋谷で押さえるね")["quote"])
        for q in ("明日までに必ず送ります", "", "。", "です", None):
            self.assertEqual(self.one(quote=q)["quote"], "", q)

    def test_curly_and_straight_apostrophes_are_the_same(self):
        r = talk.tidy(answer(quote="I'll send it"), "Me: I’ll send it", TODAY, TODAY)
        self.assertTrue(r["agreed"][0]["quote"])

    def test_dates(self):
        self.assertEqual(self.one()["due"], "2026-12-28")
        for d in ("2026-13-40", "Monday", "", None, "2026-12-01", "2090-01-01"):
            self.assertEqual((self.one(due=d)["due"], self.one(due=d)["past"]), ("", ""), d)

    def test_a_day_already_past_is_told_but_is_no_due_date(self):
        p = self.one(talked=datetime.date(2026, 12, 1), due="2026-12-10")
        self.assertEqual((p["due"], p["past"]), ("", "2026-12-10"))

    def test_lists_are_short_and_broken_answers_do_not_crash(self):
        r = talk.tidy(answer(owner="boss"), TEXT, TODAY, TODAY)
        self.assertEqual((len(r["me"]), r["them"], len(r["think"]), r["line"]), (6, [], 3, "x y"))
        self.assertEqual(r["agreed"][0]["owner"], "unclear")
        self.assertEqual(talk.tidy({"agreed": ["x", {}, None], "me": "no"}, TEXT, TODAY, TODAY)["agreed"], [])


class Split(unittest.TestCase):
    def test_empty_and_too_long_are_refused_in_words(self):
        self.assertEqual(talk.handle("split", {"text": " "})[0], 400)
        code, j = talk.handle("split", {"text": "あ" * (talk.MAX_TEXT + 1)})
        self.assertEqual(code, 400)
        self.assertIn("60,000", j["error"])
        self.assertEqual(talk.handle("other", {})[0], 404)

    def test_what_claude_gets(self):
        with mock.patch.object(talk, "_ask", return_value=answer()) as ask, mock.patch.dict(os.environ, {"TALK_FAKE": ""}):
            talk.split({"text": TEXT, "me": "僕", "date": "2026-12-24"}, TODAY)
            sent = ask.call_args[0][0]
            self.assertIn('labelled "僕"', sent)
            self.assertIn("2026-12-24 (Thursday)", sent)
            talk.split({"text": TEXT, "date": "2027-05-05"}, TODAY)
            self.assertIn("2026-12-26", ask.call_args[0][0])  # a day to come counts as today

    def test_nothing_is_written(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"TALK_FAKE": "1", "DESK_DATA_DIR": d}):
            self.assertEqual(talk.handle("split", {"text": TEXT})[0], 200)
            self.assertEqual(os.listdir(d), [])
        self.assertNotRegex(open(talk.__file__, encoding="utf-8").read(), r"\bopen\(|\.write\(|print\(")


@unittest.skipUnless(NODE, "node is needed")
class Page(unittest.TestCase):
    def run_js(self, expr):
        src = re.search(r"/\* talk-pure:start.*?\*/(.*?)/\* talk-pure:end \*/", HTML, re.S).group(1)
        out = subprocess.run([NODE, "-e", src + "\nprocess.stdout.write(JSON.stringify((()=>{" + expr + "})()))"], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def labels(self, text):
        return {x["name"]: x["lines"] for x in self.run_js("return tlkLabels(%s)" % json.dumps(text))}

    def test_labels_as_people_paste_them(self):
        self.assertEqual(self.labels("僕: やあ\n田中： どうも\n僕: 10:00でいい？"), {"僕": 2, "田中": 1})
        self.assertEqual(self.labels("16:10\t田中\tどうも\n16:11\t三郎\tやあ"), {"田中": 1, "三郎": 1})
        self.assertEqual(self.labels("[2026/12/25, 16:10:03] Ken: hi\n25/12/2026, 16:11 - Mia: yo"), {"Ken": 1, "Mia": 1})
        self.assertEqual(self.labels("[00:01:05] Me: hello\n[00:01:09] Them: hi"), {"Me": 1, "Them": 1})
        self.assertEqual(self.labels("https://example.com/a\n10:30 集合\nただの文。"), {})

        self.assertEqual(self.labels("午後4:10\t田中\tどうも\n4:10 PM\tKen\thi\n\u200e[2026/12/25, 16:10:03] Mia: yo"), {"田中": 1, "Ken": 1, "Mia": 1})
        many = self.labels("僕: a\n田中: b\n場所: 渋谷\n日時: 明日\n費用: 0\n定員: 9\n議題: x")
        self.assertIn("僕", many)
        self.assertIn("田中", many)

    def test_a_promise_for_the_note_is_never_lost(self):
        r = self.run_js("""const p={text:'会場',on:true,to:'note'},st={line:'my words',r:{who:'K',line:'gist',agreed:[p]}};
          tlkSync(st,p);const a=[st.line];p.to='task';tlkSync(st,p);a.push(st.line);
          st.line=null;st.r.lineSaved=true;a.push(tlkNoted(st));p.to='note';a.push(tlkNoted(st),tlkLine(st.r));p.noted=true;return [...a,tlkNoted(st),tlkLine(st.r)]""")
        self.assertEqual(r, ["my words・会場", "my words", True, False, "K: 会場", True, ""])

    def test_who_is_me(self):
        js = "const l=n=>n.map(name=>({name,lines:1}));return [tlkMe(l(['僕','田中'])),tlkMe(l(['A','B'])),tlkMe(l(['A','B']),'B'),tlkMe(l(['A','B']),''),tlkMe([]),tlkMe(l(['A','B']),'gone')]"
        self.assertEqual(self.run_js(js), ["僕", None, "B", "", "", None])

    def test_ticks_titles_and_the_line(self):
        r = self.run_js("""const r={who:'山田さん',line:'WSは1月',agreed:tlkItems({agreed:[
          {text:'資料を送る',task:'Send it',owner:'me',due:'2027-01-06',quote:'q'},{text:'会場[渋谷]',task:'Book it',owner:'them',due:'2027-01-08',quote:'q'},
          {text:'なぞ',task:'X',owner:'me',due:'',quote:''}]})};
          const a=[r.agreed.map(p=>p.on),tlkToTask(r).length,tlkLine(r),tlkTitle(r.agreed[1],r.who)];
          r.agreed[1].on=true;r.agreed[0].added=true;return [...a,tlkLine(r),tlkToTask(r).length]""")
        self.assertEqual(r, [[True, False, False], 1, "山田さん: WSは1月", "Waiting for 山田さん: Book it", "山田さん: WSは1月・会場（渋谷） (1/8)", 0])


class Wiring(unittest.TestCase):
    def test_screen_and_route(self):
        for s in ('id:"talk"', 'talk:"do"', '  talk:"Talk:', 'viewId()==="talk"'):
            self.assertIn(s, HTML)
        self.assertIn('startswith("/api/talk/")', open(os.path.join(DESK, "server.py"), encoding="utf-8").read())


if __name__ == "__main__":
    unittest.main()
