"""Verify the persisted snapshots and the EN / zh-CN HTML controls."""
import json
import re
import subprocess
import unittest

from timeline_demo import ROOT, build


class TimelineDemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = build()
        cls.cases = json.loads(re.search(r"const data=(.*?);", cls.page).group(1))

    def test_saved_artifact(self):
        self.assertEqual(self.page.encode(), (ROOT / "timeline.html").read_bytes())
        self.assertIn("default-src 'none'", self.page)
        for token in ("@@", "src=", "fetch(", "first_seen", "tracker-demo"):
            self.assertNotIn(token, self.page)

    def test_visible_and_pending_counts(self):
        self.assertEqual(set(self.cases), {"early", "late", "conflict"})
        for mode, rows in self.cases.items():
            self.assertEqual([r["visible"] for r in rows], [2, 2, 2, 4, 6, 8, 8])
            self.assertEqual([r["ready"] for r in rows], [0, 0, 6, 4, 2, 0, 0])
            self.assertEqual([r["missing"] for r in rows], [3, 3] + [None]*5)
            self.assertEqual([r["expected"] for r in rows],
                             [8]*7 if mode == "early" else [None]*6+[7 if mode == "conflict" else 8])
            for i, row in enumerate(rows):
                self.assertEqual(row["stored"], 7 if i < 2 else 8)
                self.assertEqual(row["blocked"], 5 if i < 2 else 0)
                self.assertEqual(row["stored"], row["ready"] + row["visible"] + row["blocked"])
                self.assertEqual(row["keys"], [1,2,4,5,6,7,8] if i < 2 else list(range(1,9)))

    def test_clock_rollback(self):
        rows = self.cases["early"]
        self.assertEqual(rows[1]["times"][1], "2026-11-01T01:59-04:00")
        self.assertEqual(rows[2]["times"], ["2026-11-01T06:00+00:00",
                                          "2026-11-01T01:00-05:00",
                                          "2026-11-01T14:00+08:00"])
        for axis in (0, 2):
            times = [row["times"][axis] for row in rows]
            self.assertEqual(times, sorted(set(times)))

    def test_bilingual_replay_and_note(self):
        ids = re.findall(r' id="([^"]+)"', self.page)
        self.assertEqual(len(ids), len(set(ids)))
        script, = re.findall(r"<script>(.*?)</script>", self.page, re.S)
        before = "const ids=" + json.dumps(ids) + """
const assert=require("node:assert/strict");
const nodes=Object.fromEntries(ids.map(id=>[id,{}]));
const label={textContent:"Example",dataset:{zh:"示例"}};
nodes.frame.value="2";
nodes.mode.value="early";
nodes.brief.select=()=>{nodes.brief.selected=true};
const document={documentElement:{},getElementById:id=>nodes[id],querySelectorAll:()=>[label]};
"""
        after = r"""
assert.equal(nodes.stored.textContent,"8 / 8");
assert.equal(nodes.visible.textContent,"2 / 8");
assert.equal(nodes.flag.textContent,"DRAIN");
assert.equal(nodes.offset.textContent,"UTC-05:00");
assert.match(nodes.brief.value,/SIMULATION.*06:00/);
assert.equal(nodes.inbox.innerHTML.match(/[+]\d/g).length,6);
nodes.prev.onclick();
assert.equal(nodes.flag.textContent,"GAP");
assert.equal(nodes.offset.textContent,"UTC-04:00");
assert.match(nodes.counts.textContent,/missing 3/);
nodes.prev.onclick();
assert.equal(nodes.prev.disabled,true);
nodes.lang.onclick();
assert.equal(label.textContent,"示例");
assert.equal(document.documentElement.lang,"zh-CN");
for(const name of ["late","early","conflict"]){
 nodes.mode.value=name;
 nodes.mode.onchange();
 assert.equal(nodes.next.disabled,true);
 assert.equal(nodes.flag.textContent,name==="conflict"?"CONFLICT":"COMPLETE");
 if(name==="conflict")assert.match(nodes.inbox.innerHTML,/!8/);
 nodes.prev.onclick();
 assert.equal(nodes.flag.textContent,name==="early"?"COMPLETE":"OPEN");
 nodes.next.onclick();
}
assert.match(nodes.action.textContent,/保留/);
assert.match(nodes.brief.value,/Keep event 8/);
nodes.select.onclick();
assert.equal(nodes.brief.selected,true);
nodes.lang.onclick();
assert.equal(label.textContent,"Example");
assert.equal(nodes.flag.textContent,"CONFLICT");
"""
        out = subprocess.run(["node","-"], input=before+script+after, text=True,
                             capture_output=True, timeout=10)
        self.assertEqual(out.returncode, 0, out.stderr[-800:])
