"""Check the migration drill with real files and an offline UI stand-in."""
import json
import re
import subprocess
import unittest

from backup_demo import build, ROOT


class MigrationDrill(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = build()
        cls.data = json.loads(re.search(r"const data=(.*);", cls.html).group(1))

    def test_checked_in_replay(self):
        self.assertEqual(self.html.encode(), (ROOT / "backup.html").read_bytes())
        self.assertIn('href="backup.html"', (ROOT / "index.html").read_text(encoding="utf-8"))
        self.assertIn("default-src 'none'", self.html)
        for token in ("@@", "src=", "fetch(", "source.db"):
            self.assertNotIn(token, self.html)

    def test_integrity_alone_would_pass_both_bad_copies(self):
        raw, live, stale, final = self.data["checks"]
        self.assertTrue(all(c[4] for c in self.data["checks"]))
        self.assertEqual([c[5] for c in self.data["checks"]], [False, True, False, True])
        self.assertEqual([c[0]-c[1] for c in self.data["checks"]], [2,0,1,0])
        self.assertEqual(live[1:4], stale[1:4])
        self.assertEqual(raw[2], 1)
        self.assertEqual(final[2:], [4,1,True,True])

    def test_delayed_confirmation_preserves_first_arrival(self):
        r = self.data["restored"]
        self.assertEqual(r["attempts"], [[11,2,201],[12,3,201],[14,None,None],[15,1,200]])
        self.assertEqual(r["arrivals"], [[1,10],[2,11],[3,12]])
        self.assertEqual((r["next_id"],r["remaining"]), (4,0))

    def test_controls(self):
        ids = re.findall(r' id="([^"]+)"', self.html)
        self.assertEqual(len(ids), len(set(ids)))
        script, = re.findall(r"<script>(.*?)</script>", self.html, re.S)
        before = "const ids=" + json.dumps(ids) + """
const assert=require('node:assert/strict');
const nodes=Object.fromEntries(ids.map(id=>[id,{setAttribute(k,v){this[k]=v}}]));
const document={documentElement:{},getElementById:id=>nodes[id]};
"""
        after = """
assert.match(nodes.verdict.textContent,/Hold/);
assert.equal(nodes.b.textContent,"0");
nodes.lang.onclick();
assert.equal(document.documentElement.lang,"zh-CN");
for(const i of [1,2,3,0]){
 nodes["s"+i].onclick();
 assert.equal(nodes["s"+i]["aria-pressed"],"true");
 assert.equal(nodes.detail.hidden,i!==3);
 assert.equal(nodes.panel.className,i%2?"":"warn");
 assert.equal(nodes.b.textContent,String([0,2,2,3][i]));
 if(i===3){
   assert.match(nodes.rows.innerHTML,/已有，未重复写入/);
   assert.match(nodes.end.textContent,/待确认 0/);
 }
}
nodes.s3.onclick();
nodes.lang.onclick();
assert.equal(nodes.detail.hidden,false);
assert.match(nodes.end.textContent,/Next ID 4/);
"""
        subprocess.run(["node","-"],input=before+script+after,text=True,check=True,timeout=10)
