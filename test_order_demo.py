"""Audit the stimulus and controls independently of the scoring CLI."""
import json
import re
import subprocess
import unittest

from order_demo import ROOT, build, scenarios, stimulus


class OrderDemoTests(unittest.TestCase):
    def test_only_order_and_labels_changed(self):
        original = (ROOT / "triage_prompt.md").read_text().splitlines()
        prompt, mapping = stimulus()
        revised = prompt.splitlines()
        self.assertEqual(original[:3], revised[:3])
        self.assertEqual(original[-1], revised[-1])
        self.assertEqual(len(mapping), 14)
        by_id = dict(line.split(" ", 1) for line in original[3:-1])
        self.assertTrue(set(mapping).isdisjoint(by_id))
        self.assertNotEqual(list(mapping.values()), list(by_id))
        self.assertCountEqual(mapping.values(), by_id.keys())
        self.assertEqual(revised[3:-1], [k+" "+by_id[v] for k, v in mapping.items()])

    def test_recordings_and_error_controls(self):
        observed, flip, stable = [scenarios(stimulus()[1])[k] for k in ("observed","flip","stable")]
        self.assertEqual(observed["both_exact"], 14)
        self.assertEqual((flip["original_exact"], flip["variant_exact"]), (14,13))
        self.assertEqual((stable["original_exact"], stable["variant_exact"]), (13,13))
        self.assertEqual((stable["changed_evidence"], stable["changed_action"]), (0,0))
        self.assertEqual((flip["changed_evidence"], flip["changed_action"]), (1,1))
        for report in (flip, stable):
            bad, = [row for row in report["rows"] if not row["variant_ok"]]
            self.assertEqual((bad["id"], bad["alias"]), ("T05","T54"))
            self.assertEqual(bad["reference"], ["INVESTIGATE","missing","unexpected"])
            self.assertEqual(bad["b"], ["MATCH","matched"])

    def test_rebuild_without_network(self):
        artifacts = build()
        for name, content in artifacts.items():
            self.assertEqual((ROOT / name).read_bytes(), content.encode())
        self.assertIn("default-src 'none'", artifacts["order.html"])
        for marker in ("@@", "fetch(", "src="):
            self.assertNotIn(marker, artifacts["order.html"])

    def test_interactive_filters_and_translation(self):
        page = build()["order.html"]
        ids = re.findall(' id="([^"]+)"', page)
        self.assertEqual(len(ids), len(set(ids)))
        script, = re.findall(r"<script>(.*?)</script>", page, re.S)
        before = "const ids=" + json.dumps(ids) + """
const assert=require("node:assert/strict");
const nodes=Object.fromEntries(ids.map(id=>[id,{}]));
nodes.mode.value="observed";
const label={textContent:"Demo",dataset:{zh:"演示"}};
const document={documentElement:{},getElementById:id=>nodes[id],querySelectorAll:()=>[label]};
"""
        after = r"""
assert.equal(nodes.score.textContent,"14 / 14");
assert.equal(nodes.rows.innerHTML.match(/<tr /g).length,14);
nodes.filter.checked=true;
nodes.filter.onchange();
assert.equal(nodes.empty.hidden,false);
assert.equal(nodes.rows.innerHTML,"");
nodes.mode.value="flip";
nodes.mode.onchange();
assert.equal(nodes.same.textContent,"13 / 14");
assert.equal(nodes.empty.hidden,true);
assert.match(nodes.rows.innerHTML,/T05 \/ T54/);
assert.match(nodes.rows.innerHTML,/Action changed/);
nodes.lang.onclick();
assert.equal(label.textContent,"演示");
assert.equal(document.documentElement.lang,"zh-CN");
nodes.mode.value="stable";
nodes.mode.onchange();
assert.equal(nodes.same.textContent,"14 / 14");
assert.equal(nodes.score.textContent,"13 / 14");
assert.match(nodes.rows.innerHTML,/都判错/);
assert.match(nodes.rows.innerHTML,/缺少消息、多出消息/);
nodes.lang.onclick();
assert.equal(label.textContent,"Demo");
assert.match(nodes.rows.innerHTML,/Same error/);
"""
        subprocess.run(["node","-"],input=before+script+after,text=True,check=True,timeout=10)
