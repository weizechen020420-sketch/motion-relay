"""Rebuild all schedules and exercise the portable replay without a browser."""
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from fair_demo import ROOT, STREAMS, build, receive, turn
from receiver import Inbox


class FairReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = build()

    def test_page(self):
        self.assertEqual(self.page.encode(), (ROOT / "fair.html").read_bytes())
        self.assertNotIn("@@", self.page)
        self.assertNotIn("src=", self.page)
        self.assertIn("default-src 'none'", self.page)

    def test_sequences(self):
        schedules = json.loads(re.search(r'const traces=(.*?);', self.page).group(1))
        self.assertEqual(len(schedules), 6)
        for burst in (4, 12, 24):
            for gap in (0, 1):
                pair = schedules[f"{burst}-{gap}"]
                a = [f"A{i}" for i in range(1, burst+1)]
                expected = a + ["B1", "B2", "C1", "C2"]
                self.assertEqual(sum(pair["fixed"], []), expected)
                head = (["A1", "C1", "A2", "C2", "A3", "B1", "A4", "B2"] if gap
                        else ["A1", "B1", "C1", "A2", "B2", "C2"])
                self.assertEqual(sum(pair["rotate"], []), head + a[4 if gap else 2:])
                self.assertEqual(len(pair["rotate"]), len(pair["fixed"]))

    def test_die_after_cursor_update_before_commit(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "inbox.db"
            with closing(Inbox(path)) as inbox:
                for name, _ in STREAMS:
                    for seq in (1, 2):
                        receive(inbox, name, seq, 0)
                turn(inbox.db, "rotate")
            script = """
import os, sqlite3, sys
from fair_demo import turn
db = sqlite3.connect(sys.argv[1])
db.create_function("kill_writer", 0, lambda: os._exit(74))
db.execute('''CREATE TEMP TRIGGER die AFTER UPDATE ON fair_cursor
              BEGIN SELECT kill_writer(); END''')
turn(db, "rotate")
"""
            p = subprocess.run([sys.executable, "-B", "-c", script, str(path)], cwd=ROOT,
                               timeout=12, text=True, capture_output=True)
            self.assertEqual(p.returncode, 74, p.stderr)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
                self.assertEqual(db.execute("SELECT count(*) FROM ordered_events").fetchone(), (2,))
                self.assertEqual(db.execute("SELECT device FROM fair_cursor").fetchone(), ("b",))
                self.assertEqual(turn(db, "rotate"), [("c", "demo", 1), ("a", "demo", 2)])

    def test_interactive_controls(self):
        ids = re.findall(r' id="([^"]+)"', self.page)
        script, = re.findall(r"<script>(.*?)</script>", self.page, re.S)
        before = "const ids=" + json.dumps(ids) + """
const assert=require("node:assert/strict");
const nodes=Object.fromEntries(ids.map(id=>[id,{}]));
const document={documentElement:{},getElementById:id=>nodes[id]};
nodes.gap.checked=false;
nodes.burst.value="12";
nodes.tick.value="2";
"""
        after = r"""
assert.equal(nodes.gain.textContent,"8 → 2");
assert.equal(nodes.cost.textContent,"6 → 8");
assert.equal(nodes.duration.textContent,"8 → 8");
assert.doesNotMatch(nodes.fixed.innerHTML,/C1/);
assert.match(nodes.rotate.innerHTML,/C1/);
nodes.start.onclick();
assert.doesNotMatch(nodes.rotate.innerHTML,/C1/);
nodes.end.onclick();
assert.match(nodes.fixed.innerHTML,/C1/);
nodes.burst.value="24";nodes.burst.onchange();
assert.equal(nodes.gain.textContent,"14 → 2");
nodes.gap.checked=true;nodes.gap.onchange();
assert.equal(nodes.gain.textContent,"14 → 1");
assert.doesNotMatch(nodes.rotate.innerHTML,/B1/);
nodes.tick.value=3;nodes.tick.oninput();
assert.match(nodes.rotate.innerHTML,/B1/);
assert.doesNotMatch(nodes.rotate.innerHTML,/B2/);
nodes.lang.onclick();
assert.equal(document.documentElement.lang,"zh-CN");
assert.equal(nodes.clock.textContent,"当前轮次 3 / 14");
nodes.end.onclick();
assert.equal(nodes.new.textContent,nodes.old.textContent);
nodes.burst.value="4";nodes.burst.onchange();
assert.equal(nodes.tick.max,4);
assert.equal(nodes.tick.value,2);
nodes.lang.onclick();
assert.equal(document.documentElement.lang,"en");
"""
        p = subprocess.run(["node","-"], input=before+script+after,
                           capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode, 0, p.stderr[-900:])
