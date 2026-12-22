"""Check the AI-assisted shift replay, including offline controls under Node."""
from datetime import datetime
import json
from pathlib import Path
import re
import subprocess
import unittest

import shift_replay


class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = shift_replay.build()
        cls.trace = json.loads(re.search(r"const trace=(.*);", cls.page)[1])

    def test_offline_snapshot(self):
        self.assertEqual(Path(__file__).with_name("shift-replay.html").read_bytes(),
                         self.page.encode())
        self.assertEqual(len(self.trace), 3)
        self.assertIn("default-src 'none'", self.page)
        for token in ("@@", "src=", "events.db", "replica.db", "device", "session", "seq"):
            self.assertNotIn(token if token not in ("device", "session", "seq") else
                             '"' + token + '":', self.page)

    def test_every_city_refers_to_the_same_instant(self):
        ready = total = 0
        for case in self.trace:
            self.assertEqual(len(case["seasons"]), 2)
            for season in case["seasons"]:
                self.assertEqual(len(season["steps"]), 18)
                for elapsed, row in enumerate(season["steps"], -1):
                    total += 1
                    self.assertEqual(row["remaining_seconds"], (15 - elapsed)*60)
                    self.assertEqual(row["window"], "EARLY" if elapsed < 0 else
                                     "EXPIRED" if elapsed >= 15 else "OPEN")
                    ok = case["name"] == "matched" and 0 <= elapsed < 15
                    self.assertEqual(row["decision"], "READY" if ok else "HOLD")
                    ready += int(ok)
                    self.assertEqual(len(row["clocks"]), 3)
                    for clock in row["clocks"]:
                        for key in ("opened", "due", "reviewed"):
                            self.assertEqual(datetime.fromisoformat(clock[key]),
                                             datetime.fromisoformat(row[key+"_utc"].replace("Z", "+00:00")))
        self.assertEqual((ready, total), (30, 108))

    def test_data_failures_and_clock_changes(self):
        matched, late, changed = [case["seasons"] for case in self.trace]
        for i, expected in enumerate(("01:10:00-05:00", "03:10:00-04:00")):
            self.assertTrue(matched[i]["steps"][0]["clocks"][0]["due"].endswith(expected))
            self.assertEqual(late[i]["audit"]["blockers"], ["HEAD_CHANGED", "BEHIND"])
            self.assertEqual(changed[i]["audit"]["first_bad_id"], 3)
            self.assertEqual(changed[i]["audit"]["blockers"], ["DIVERGED", "HEAD_CHANGED"])

    def test_language_state_and_copied_note(self):
        ids = re.findall(r' id="([^"]+)"', self.page)
        self.assertEqual(len(ids), len(set(ids)))
        script, = re.findall(r"<script>(.*?)</script>", self.page, re.S)
        dom = "const ids=" + json.dumps(ids) + """
const assert=require('node:assert/strict');
function node(){return {textContent:"",setAttribute(k,v){this[k]=v},
    appendChild(child){this.textContent+=" "+child.textContent}}}
const nodes=Object.fromEntries(ids.map(id=>[id,node()]));
const document={getElementById:id=>nodes[id],documentElement:{},
  createElement:node,querySelectorAll:()=>[]};
nodes.slider.value="10";
"""
        tests = """
assert.match(nodes.decision.textContent,/Ready.*5 min left/);
assert.equal(nodes.a0.textContent,"01:55 UTC-04:00");
assert.equal(nodes.b0.textContent,"01:05 UTC-05:00");
assert.equal(nodes.c0.textContent,"01:10 UTC-05:00");
nodes.state1.onclick();
assert.match(nodes.note.textContent,/HEAD_CHANGED, BEHIND/);
nodes.lang.onclick();
assert.match(nodes.note.textContent,/模拟演练.*HOLD/);
assert.match(nodes.reason.textContent,/追平/);
nodes.spring.onclick();
assert.equal(nodes.state1["aria-pressed"],"true");
assert.equal(nodes.c0.textContent,"03:10 UTC-04:00");
assert.ok(nodes.note.textContent.includes("2026-03-08T15:10:00+08:00"));
nodes.state0.onclick();
for(let i=-1;i<=16;i++){
  nodes.slider.value=String(i);
  nodes.slider.oninput();
  assert.equal(nodes.box.className,i>=0&&i<15?"good":"stop");
}
assert.match(nodes.note.textContent,/HOLD.*EXPIRED/);
nodes.state2.onclick();
assert.match(nodes.reason.textContent,/#3/);
nodes.lang.onclick();
assert.match(nodes.note.textContent,/SIMULATION.*HOLD.*EXPIRED/);
assert.ok(!nodes.note.textContent.includes("READY"));
"""
        result = subprocess.run(["node","-"],input=dom+script+tests, text=True,
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr[-900:])
