"""Check the ZIP rehearsal and both languages without opening a browser."""
import json
import re
import subprocess
import unittest

from release_demo import ROOT, build, replay


class ReleaseDemoTest(unittest.TestCase):
    def test_rehearsal(self):
        self.assertEqual(replay(), [[1, 0], [4, 1], [5, 2], [4, None],
                                    [5, None], [6, None], [5, None]])

    def test_generated_page(self):
        page = build()
        self.assertEqual(page.encode(), (ROOT / "release.html").read_bytes())
        self.assertNotIn("@@", page)
        self.assertNotIn("src=", page)
        self.assertIn('href="release.html"', (ROOT / "index.html").read_text("utf8"))

    def test_controls(self):
        page = build()
        ids = re.findall(r' id="([^"]+)"', page)
        script, = re.findall(r"<script>(.*?)</script>", page, re.S)
        before = "const ids=" + json.dumps(ids) + """
const assert=require("node:assert/strict");
const nodes=Object.fromEntries(ids.map(id=>[id,{}]));
const actions=[];
nodes.cases.appendChild=b=>actions.push(b);
const document={documentElement:{},getElementById:id=>nodes[id],
 createElement:()=>({setAttribute(k,v){this[k]=v}})};
"""
        after = """
assert.equal(actions.length,7);
assert.equal(nodes.status.textContent,"Hold");
for(let k=0;k<2;k++){
 actions.forEach((b,i)=>{
  b.onclick();
  assert.equal(b['aria-pressed'],'true');
  assert.equal(actions.filter(v=>v['aria-pressed']==='true').length,1);
  assert.equal(nodes.status.className,i>2?"hold":"");
  assert.ok(nodes.action.textContent.length);
  assert.equal(nodes.status.textContent,i<3?(k?"匹配阶段 ":"Matched stage ")+i:(k?"暂停":"Hold"));
 });
 nodes.language.onclick();
 assert.equal(actions[6]['aria-pressed'],'true');
 assert.equal(document.documentElement.lang,k?"en":"zh-CN");
}
"""
        run = subprocess.run(["node", "-"], input=before+script+after, text=True,
                             capture_output=True, timeout=10)
        self.assertEqual(run.returncode, 0, run.stderr[-800:])
