"""Test generated HTML with a minimal offline DOM, without launching a browser."""
import json
import re
from pathlib import Path
import subprocess
import unittest

from forecast_demo import build

ROOT = Path(__file__).resolve().parent


class Controls(unittest.TestCase):
    def test_rebuild(self):
        page = (ROOT/"forecast.html").read_text("utf-8")
        self.assertEqual(page, build())
        self.assertIn('<script id="engine">'+(ROOT/"forecast.js").read_text("utf-8")+'</script>', page)
        self.assertNotIn("@@", page)
        self.assertNotIn("src=", page)

    def test_version_rejects_changed_aggregate_rows(self):
        from unittest.mock import patch
        from tempfile import TemporaryDirectory
        data = json.loads((ROOT/"open_set.json").read_text("utf-8"))
        row = data["points"][0]["margin"]["known"]
        row["correct"] -= 1
        row["wrong"] += 1
        with TemporaryDirectory() as tmp, patch("forecast_demo.ROOT", Path(tmp)):
            (Path(tmp)/"open_set.json").write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "MR1"):
                build()

    def simulate(self, after):
        page = build()
        nodes = {}
        for tag in re.findall('<[^>]+ id="[^"]+"[^>]*>', page):
            attrs = dict(re.findall(r'(\w+)="([^"]*)"', tag))
            self.assertNotIn(attrs["id"], nodes)
            nodes[attrs["id"]] = attrs
        js = "\n".join(re.findall(r'<script id="(?:app|codec|engine)">(.*?)</script>', page, re.S))
        before = "const nodes="+json.dumps(nodes)+""";
const assert=require("node:assert/strict");
for(const el of Object.values(nodes)) el.setAttribute=(k,v)=>el[k]=v;
const document={getElementById:id=>nodes[id],documentElement:{},querySelectorAll:()=>[]};
"""
        run = subprocess.run(["node","-"],input=before+js+after, text=True,
                             capture_output=True, timeout=10)
        self.assertEqual(run.returncode, 0, run.stderr[:1000])

    def test_budget_boundary_does_not_rewrite_the_forecast(self):
        self.simulate("""
assert.equal(nodes.boundary.hidden,false);
assert.equal(nodes.extent.textContent,"Covers 100–134 unfamiliar clips");
assert.match(nodes.coverRule.textContent,/66 clips.*0.25.*558 reviews/);
assert.match(nodes.breakpoint.textContent,/100–135.*559 reviews, short by 1/);
assert.equal(nodes.explain.hidden,false);
assert.match(nodes.pointCost.textContent,/Exactly 135.*414 reviews/);
assert.equal(nodes.outgoing.value,"MR1-100-200-558-66-30-133-09");
nodes.high.value="134"; nodes.high.oninput();
assert.match(nodes.coverRule.textContent,/At the forecast maximum/);
assert.equal(nodes.fixed.textContent,558);
nodes.fit.onclick();
assert.match(nodes.extent.textContent,/100–203/);
assert.match(nodes.coverRule.textContent,/3 clips/);
assert.match(nodes.breakpoint.textContent,/204.*581/);
nodes.lang.onclick();
assert.match(nodes.extent.textContent,/可覆盖 100–203/);
assert.match(nodes.breakpoint.textContent,/204.*还差 1 个/);
nodes.example.onclick();
assert.match(nodes.extent.textContent,/100–203/);
nodes.restore.onclick();
assert.match(nodes.extent.textContent,/100–223/);
assert.match(nodes.coverRule.textContent,/加距离检查/);
assert.match(nodes.breakpoint.textContent,/224.*还差 29 个/);
""")

    def test_coverage_handles_impossible_full_and_stale_inputs(self):
        self.simulate("""
nodes.never.onclick();
assert.match(nodes.extent.textContent,/Covers 603 unfamiliar/);
assert.match(nodes.breakpoint.textContent,/603–604.*No fixed rule/);
assert.match(nodes.pointCost.textContent,/604.*No rule/);
nodes.low.value="604"; nodes.low.oninput();
assert.match(nodes.extent.textContent,/No coverage from 604/);
assert.equal(nodes.coverRule.textContent,"");
assert.equal(nodes.explain.hidden,true);
assert.equal(nodes.pointCost.textContent,"");
nodes.base.onclick();nodes.slots.value="0";nodes.slots.oninput();
assert.match(nodes.breakpoint.textContent,/100 unfamiliar.*short by 548/);
assert.equal(nodes.explain.hidden,true);
for(const k of ["high","slots","wrong","falseCap"])nodes[k].value="839";
nodes.low.value="0";nodes.low.oninput();
assert.match(nodes.extent.textContent,/0–839/);
assert.equal(nodes.explain.hidden,true);
assert.equal(nodes.breakpoint.textContent,"");
nodes.high.value="";nodes.high.oninput();
assert.equal(nodes.boundary.hidden,true);
for(const k of ["extent","coverRule","breakpoint","pointCost"])assert.equal(nodes[k].textContent,"");
""")

    def test_simulate_controls(self):
        self.simulate("""
assert.deepEqual([nodes.fixed.textContent,nodes.informed.textContent,nodes.extra.textContent],[580,558,22]);
assert.match(nodes.message.textContent,/Short by 22/);
const first=nodes.outgoing.value;
assert.equal(first,"MR1-100-200-558-66-30-133-09");
nodes.outgoing.select=()=>nodes.outgoing.selected=true;
nodes.outgoing.focus=()=>{};
nodes.selectCode.onclick();assert.equal(nodes.outgoing.selected,true);
nodes.fit.onclick();
const active=nodes.outgoing.value;
nodes.incoming.value=first.replace("-558-", "-559-");
nodes.restore.onclick();
assert.equal(nodes.outgoing.value,active);
assert.equal(nodes.slots.value,"580");assert.equal(nodes.notice.className,"bad");
nodes.incoming.value=first;
nodes.restore.onclick();assert.equal(nodes.outgoing.value,first);
assert.match(nodes.message.textContent,/Short by 22/);
nodes.slots.value='579';nodes.slots.oninput();
assert.match(nodes.message.textContent,/Short by 1/);
nodes.fit.onclick();assert.equal(nodes.message.className,'good');
nodes.lang.onclick();assert.match(nodes.message.textContent,/够用/);
nodes.never.onclick();assert.equal(nodes.fixed.textContent,'—');
assert.match(nodes.detail.textContent,/无达标/);assert.ok(nodes.holes.d);
const failed=nodes.outgoing.value;
nodes.mix.value=603;nodes.mix.oninput();assert.notEqual(nodes.outgoing.value,failed);assert.match(nodes.detail.textContent,/786/);
nodes.known.onclick();assert.equal(nodes.fixed.textContent,425);
assert.equal(nodes.mix.disabled,true);assert.equal(nodes.holes.d,'');
nodes.low.value="";nodes.low.oninput();
assert.equal(nodes.chart.hidden,true);assert.equal(nodes.fixed.textContent,'—');
assert.equal(nodes.policy.textContent,'');
assert.equal(nodes.outgoing.value,'');assert.equal(nodes.selectCode.disabled,true);
nodes.incoming.value=failed;nodes.restore.onclick();
assert.equal(nodes.outgoing.value,failed);assert.match(nodes.detail.textContent,/无达标/);
assert.equal(nodes.fixed.textContent,'—');assert.equal(nodes.selectCode.disabled,false);
nodes.base.onclick();assert.equal(nodes.chart.hidden,false);
assert.equal(nodes.mix.disabled,false);assert.match(nodes.message.textContent,/还差 22/);
nodes.lang.onclick();assert.equal(document.documentElement.lang,"en");
""")

    def test_compare_before_accepting(self):
        self.simulate("""
const original=nodes.outgoing.value;
assert.equal(nodes.restore.disabled,true);
nodes.example.onclick();
assert.equal(nodes.incoming.value,"MR1-100-200-558-70-30-133-59");
assert.equal(nodes.outgoing.value,original);
assert.equal(nodes.preview.hidden,false);
assert.equal(nodes.heldRow.hidden,false);
assert.equal(nodes.changes.textContent,"Familiar error limit  66 → 70");
assert.equal(nodes.localResult.textContent,"Need 580 / 558 · short by 22");
assert.equal(nodes.nextResult.textContent,"Need 454 / 558 · fits");
assert.equal(nodes.heldResult.textContent,nodes.localResult.textContent);
assert.match(nodes.caution.textContent,/fails under the current limits/);
nodes.lang.onclick();
assert.match(nodes.caution.textContent,/无法通过/);
assert.match(nodes.heldResult.textContent,/还差 22/);
nodes.fit.onclick();
assert.match(nodes.localResult.textContent,/够用/);
assert.match(nodes.heldResult.textContent,/还差 22/);
nodes.mix.value=150;nodes.mix.oninput();
assert.match(nodes.changes.textContent,/滑块位置  150 → 133/);
nodes.restore.onclick();
assert.equal(nodes.preview.hidden,true);
assert.equal(nodes.incoming.value,"");
assert.equal(nodes.fixed.textContent,454);
assert.equal(nodes.outgoing.value,"MR1-100-200-558-70-30-133-59");
""")

    def test_cancel_invalid_and_incomplete_preview(self):
        self.simulate("""
const original=nodes.outgoing.value;
nodes.example.onclick();
nodes.dismiss.onclick();
assert.equal(nodes.outgoing.value,original);
assert.equal(nodes.preview.hidden,true);
nodes.incoming.value=original;nodes.incoming.oninput();
assert.equal(nodes.heldRow.hidden,true);
assert.equal(nodes.caution.textContent,"");
assert.match(nodes.changes.textContent,/six values match/);
nodes.incoming.value=original.slice(0,-1);nodes.incoming.oninput();
assert.equal(nodes.preview.hidden,true);
assert.equal(nodes.nextResult.textContent,"");
assert.equal(nodes.restore.disabled,true);
assert.match(nodes.notice.textContent,/Cannot preview/);
nodes.low.value="";nodes.low.oninput();
nodes.example.onclick();
assert.equal(nodes.localRow.hidden,true);
assert.equal(nodes.heldRow.hidden,true);
assert.match(nodes.nextResult.textContent,/454/);
assert.match(nodes.caution.textContent,/Complete/);
assert.equal(nodes.restore.disabled,false);
assert.equal(nodes.outgoing.value,"");
""")

    def test_no_solution_is_not_zero_shortfall(self):
        self.simulate("""
nodes.never.onclick();
nodes.incoming.value="MR1-603-604-839-66-19-604-04";nodes.incoming.oninput();
assert.match(nodes.nextResult.textContent,/786.*fits/);
assert.equal(nodes.heldResult.textContent,"No eligible rule");
assert.match(nodes.caution.textContent,/fails under/);
nodes.incoming.value=nodes.outgoing.value;nodes.incoming.oninput();
assert.equal(nodes.nextResult.textContent,"No eligible rule");
assert.equal(nodes.caution.textContent,"");
""")
