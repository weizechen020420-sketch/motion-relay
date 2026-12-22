"""Exercise the actual inline script in a small Node DOM stand-in."""
import json
from pathlib import Path
import re
import subprocess
import unittest

from regression import evaluate
from regression_demo import build


class DemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = build()
        cls.ids = re.findall(r' id="([^"]+)"', cls.page)

    def test_snapshot(self):
        self.assertEqual(self.page.encode(), Path(__file__).with_name("regression.html").read_bytes())
        self.assertEqual(len(self.ids), len(set(self.ids)))
        self.assertNotIn("@@", self.page)
        self.assertNotIn("src=", self.page)
        self.assertIn("default-src 'none'", self.page)

    def run_js(self, checks):
        script, = re.findall(r'<script>(.*?)</script>', self.page, re.S)
        harness = "const ids=" + json.dumps(self.ids) + """
const assert=require("node:assert/strict");
const nodes=Object.fromEntries(ids.map(id=>[id,{style:{}}]));
nodes.limit.value="2";
const title={textContent:"Example",dataset:{zh:"示例"}};
const document={documentElement:{},getElementById:id=>nodes[id],querySelectorAll:()=>[title]};
"""
        p = subprocess.run(["node", "-"], input=harness+script+checks,
                           capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode, 0, p.stderr[-1200:])

    def test_limits_agree_with_python(self):
        data = json.loads(Path(__file__).with_name("neural.json").read_text("utf-8"))
        expected = [evaluate(data, cap)["passed"] for cap in range(6)]
        self.run_js("const expected=" + json.dumps(expected) + """
assert.equal(nodes.reason.textContent, "Over the limit · Walking");
expected.forEach((ok,i)=>{
  limit.value=String(i);
  limit.oninput();
  assert.equal(nodes.result.className==="good",ok);
  assert.equal(nodes.readout.textContent,String(i));
  if(i===0) assert.match(nodes.reason.textContent,/Walking, Getting out of bed/);
});
""")

    def test_all_attainable_overlaps_and_language(self):
        self.run_js("""
assert.equal(lost.min,3);
assert.equal(lost.max,24);
assert.equal(report.rows.length,7);
report.rows.forEach((r,i)=>{
  activity.value=String(i);
  activity.onchange();
  assert.equal(Number(lost.value),r.lo);
  for(let x=r.lo;x<=r.hi;x++){
    lost.value=String(x);
    lost.oninput();
    const a=[0,1,2,3].map(j=>Number(nodes["v"+j].textContent));
    assert.ok(a.every(v=>v>=0));
    assert.equal(a[0]+a[1],r.base);
    assert.equal(a[0]+a[2],r.new);
    assert.equal(a[1],x);
    assert.equal(a.reduce((s,v)=>s+v,0),r.n);
  }
});
nodes.lang.onclick();
assert.equal(document.documentElement.lang,"zh-CN");
assert.equal(title.textContent,"示例");
assert.match(nodes.reason.textContent,/走路/);
assert.equal(activity.value,"6");
assert.equal(nodes.chosen.textContent,"16");
assert.match(nodes.activity.innerHTML,/倒水/);
nodes.lang.onclick();
assert.equal(title.textContent,"Example");
assert.equal(nodes.chosen.textContent,"16");
""")
