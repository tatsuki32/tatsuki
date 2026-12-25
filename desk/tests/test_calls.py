"""My call link (champon own-call-link): the calls-pure block of index.html, run in node, plus the wiring around it.
Made-up events only."""
import json
import os
import re
import shutil
import subprocess
import unittest

DESK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HTML = open(os.path.join(DESK, "index.html"), encoding="utf-8").read()
SERVER = open(os.path.join(DESK, "server.py"), encoding="utf-8").read()
NODE = shutil.which("node")
M = 60000


def run(expr):
    m = re.search(r"/\* calls-pure:start.*?\*/(.*?)/\* calls-pure:end \*/", HTML, re.S)
    assert m, "the calls-pure block is missing"
    src = m.group(1) + "\nprocess.stdout.write(JSON.stringify((()=>{" + expr + "})()));"
    out = subprocess.run([NODE, "-e", src], capture_output=True, text=True, timeout=30)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


@unittest.skipUnless(NODE, "node is needed")
class Pure(unittest.TestCase):
    def test_room_is_long_random_and_valid(self):
        r = run("const rnd=()=>Array.from({length:16},()=>Math.floor(Math.random()*256));"
                "const a=[...Array(200)].map(()=>clRoom(rnd()));return {a,ok:a.every(clValid),n:new Set(a).size}")
        self.assertTrue(r["ok"])
        self.assertEqual(r["n"], 200)
        for room in r["a"]:
            self.assertRegex(room, r"^tatsuki-[a-hj-km-np-z2-9]{16}$")

    def test_url_and_doc_id(self):
        r = run("return [clUrl('tatsuki-abcdefghjkmn2345'),clDocId('ev/1:g.c'),clValid('tatsuki-short'),clValid('../x')]")
        self.assertEqual(r[0], "https://meet.jit.si/tatsuki-abcdefghjkmn2345")
        self.assertEqual(r[1], "call-ev_1_g_c")
        self.assertFalse(r[2])
        self.assertFalse(r[3])

    def test_join_is_hot_10_min_before_until_end(self):
        r = run("const e={startMs:%d,endMs:%d};return [clHot(e,%d),clHot(e,%d),clHot(e,%d),clHot(e,%d),clHot({...e,allDay:true},%d)]"
                % (100 * M, 130 * M, 89 * M, 90 * M, 129 * M, 130 * M, 100 * M))
        self.assertEqual(r, [False, True, True, False, False])

    def test_copy_text_and_password(self):
        r = run("return [clCopyText({url:'https://meet.jit.si/x'}),clCopyText({url:'u',password:'p'}),clPass([0,1,0,7])]")
        self.assertEqual(r[0], "https://meet.jit.si/x")
        self.assertEqual(r[1], "u\nPassword: p")
        self.assertEqual(r[2], "olive-harbor-0007")

    def test_note_body(self):
        r = run("return [clNoteBody({title:'Client call',url:'U'},'Quote by Jan 5','line a\\nline b','Dec 25','m1'),clNoteBody({url:'U'},'  ','','D','')]")
        self.assertEqual(r[0].split("\n"), ["Quote by Jan 5", "", "Event: Client call · Dec 25", "Room: U", "Minutes: #minutes/m1", "", "line a", "line b"])
        self.assertTrue(r[1].startswith("(no memo)\n"))

    def test_recent_calls_keep_the_note_reachable(self):
        D = 86400000
        r = run("const now=%d;const cs=[{eventId:'a',endMs:now-D},{eventId:'b',endMs:now-2*D},{eventId:'c',endMs:now-20*D},{eventId:'d',endMs:now+D},"
                "{eventId:'e',endMs:now-D,deleted:true},{eventId:'f',endMs:now-3600000}];return clRecent(cs,new Set(['f']),now).map(c=>c.eventId)".replace("D", str(D)) % (100 * D))
        self.assertEqual(r, ["a", "b"])


class Wiring(unittest.TestCase):
    def test_collection_and_loading(self):
        self.assertIn('"calls")', SERVER)
        self.assertIn('S.calls=await api("GET","/api/calls")', HTML)

    def test_join_opens_outside_and_nothing_goes_to_google(self):
        acts = HTML[HTML.index("function clActs"):HTML.index("async function clCopy")]
        self.assertIn('target="_blank"', acts)
        block = HTML[HTML.index("/* ---------- My call link"):HTML.index("const untilChip=")]
        self.assertNotIn("googleapis", block)
        self.assertNotIn("calendar.google.com/calendar/r/eventedit", block)

    def test_delete_is_logical(self):
        block = HTML[HTML.index("/* ---------- My call link"):HTML.index("const untilChip=")]
        self.assertIn("deleted:true", block)
        self.assertNotIn('"DELETE"', block)


if __name__ == "__main__":
    unittest.main()
