"""Exercise the generated offline app with a minimal DOM and Node."""
import json
from pathlib import Path
import re
import subprocess
import unittest

import mount_demo


class MountDemoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = mount_demo.build()

    def test_snapshot(self):
        self.assertEqual(Path(__file__).with_name("mount.html").read_bytes(), self.page.encode())
        self.assertNotIn("@@", self.page)
        self.assertNotIn("src=", self.page)
        self.assertIn("default-src 'none'", self.page)
        ids = re.findall(r' id="([^"]+)"', self.page)
        self.assertEqual(len(ids), len(set(ids)))

    def simulate(self, after):
        ids = re.findall(r' id="([^"]+)"', self.page)
        script, = re.findall(r'<script>(.*?)</script>', self.page, re.S)
        before = "const ids=" + json.dumps(ids) + """
const assert=require('node:assert/strict');
const nodes=Object.fromEntries(ids.map(id=>[id,{style:{},setAttribute(k,v){this[k]=v}}]));
nodes.share.value='10';
nodes.prevalence.value='1';
nodes.penalty.value='5';
nodes.floor.value='63';
nodes.ceiling.value='42';
nodes.coverage.value='95';
nodes.block.value='1';
nodes.activity.value='0';
nodes.frame.value='z90';
const label={textContent:'Turn',dataset:{zh:'旋转'}};
const document={documentElement:{},getElementById:id=>nodes[id],querySelectorAll:()=>[label]};
"""
        result = subprocess.run(["node", "-"], input=before+script+after,
                                text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr[-900:])

    def test_ui(self):
        self.simulate("""
assert.equal(nodes.range.textContent,"470.40 – 483.00");
assert.equal(nodes.stable.textContent,"473.00");
assert.equal(nodes["d-y180"].textContent,"-2.60");
assert.equal(nodes["d-z90"].textContent,"+10.00");
assert.equal(nodes.winner.textContent,"Direction matters");
nodes.lang.onclick();
assert.equal(label.textContent,"旋转");
assert.equal(document.documentElement.lang,"zh-CN");
assert.match(nodes.winner.textContent,/方向/);
nodes.p17.onclick();
assert.equal(nodes.p17["aria-pressed"],"true");
assert.match(nodes.reason.textContent,/1.20/);
nodes.p0.onclick();
assert.equal(nodes.range.textContent,"499.00");
assert.equal(nodes.p17["aria-pressed"],"false");
nodes.lang.onclick();
assert.equal(label.textContent,"Turn");
nodes.p100.onclick();
assert.equal(nodes.range.textContent,"213.00 – 339.00");
nodes.p10.onclick();
assert.equal(nodes.percent.textContent,"10%");
for(let n=0;n<=100;n++){
  nodes.share.value=String(n);
  nodes.share.oninput();
  assert.equal(nodes.result.className,n<10?"full":n<17?"mixed":"norm");
  for(const key of ids.filter(k=>k.startsWith("b-"))){
    const bar=nodes[key], left=parseFloat(bar.style.left), width=parseFloat(bar.style.width);
    assert(left>=0 && width>=0 && left+width<=100.000001);
    const gap=Number(nodes["d-"+key.slice(2)].textContent);
    assert.equal(bar.className,gap<0?"neg":"");
    assert.equal(width===0,gap===0);
    assert(Math.abs((gap<0?left+width:left)-50)<1e-8);
  }
}
""")

    def test_drill_controls(self):
        self.assertIn('<option value="z90" selected>', self.page)
        self.assertIn('<select id="activity"><option value="0" data-zh="上楼">', self.page)
        self.simulate("""
assert.equal(nodes.comparison.className,"reversal");
assert.match(nodes.comparison.textContent,/483.00 .*473.00.*Climb stairs.*102.*33.30 .*70.00/);
assert.equal(nodes.axis6.textContent,"63.10");
assert.equal(nodes.mag6.textContent,"19.00");
nodes.activity.value="2";nodes.activity.onchange();
assert.equal(nodes.comparison.className,"");
assert.equal(nodes.axis2.textContent,"77.80");
assert.equal(nodes.mark0.textContent,"");
assert.match(nodes.mark2.textContent,/correct/);
nodes.frame.value="y180";nodes.frame.onchange();
nodes.lang.onclick();
assert.match(nodes.comparison.textContent,/Y .*180°.*起床.*74.30/);
assert.match(nodes.mark2.textContent,/正确/);
nodes.p100.onclick();
assert.equal(nodes.axis2.textContent,"59.00");
nodes.stairs.onclick();
assert.equal(nodes.p10["aria-pressed"],"true");
assert.equal(nodes.axis6.textContent,"63.10");
assert.match(nodes.comparison.textContent,/上楼.*相反/);
""")

    def test_every_displayed_cell(self):
        cases = json.loads(Path(__file__).with_name("rotation.json").read_text("utf-8"))["scenarios"]
        self.simulate("const source=" + json.dumps(cases) + """
for(const key of Object.keys(source).filter(k=>k!=="identity")){
  nodes.frame.value=key;
  for(let p=0;p<=100;p++){
    nodes.share.value=String(p);
    nodes.share.oninput();
    for(let i=0;i<7;i++){
      nodes.activity.value=String(i);
      nodes.activity.onchange();
      for(let j=0;j<7;j++){
        assert.equal(nodes["row"+j].className,i===j?"hit":"");
        for(const [model,cell,bar] of [["full","axis","a"],["norm","mag","m"]]){
          const row=source.identity[model].confusion[i];
          const rotated=source[key][model].confusion[i][j];
          const n=row[j]+p*(rotated-row[j])/100;
          assert.equal(nodes[cell+j].textContent,n.toFixed(2));
          const percent=100*n/row.reduce((a,b)=>a+b);
          assert(Math.abs(parseFloat(nodes[bar+j].style.width)-percent)<1e-8);
        }
      }
    }
  }
}
""")

    def test_alert_controls(self):
        self.assertIn('href="#alerts"', self.page)
        self.assertIn('id="prevalence" type="range" min="0" max="100" step="1" value="1"', self.page)
        self.simulate("""
assert.equal(nodes.fullPrecision.textContent,"7.7%");
assert.equal(nodes.fullTrue.textContent,"3.26");
assert.equal(nodes.fullFalse.textContent,"39.24");
assert.equal(nodes.normPrecision.textContent,"10.4%");
assert.equal(nodes.fullNote.className,"warn");
nodes.often.onclick();
assert.equal(nodes.fullPrecision.textContent,"67.3%");
assert.equal(nodes.fullNote.className,"");
assert.equal(nodes.often["aria-pressed"],"true");
assert.equal(nodes.axis6.textContent,"63.10");
nodes.lang.onclick();
assert.match(nodes.scenario.textContent,/上楼.*200$/);
assert.equal(nodes.frequency.textContent,"20%");
nodes.rare.onclick();
assert.match(nodes.fullNote.textContent,/误报/);
nodes.activity.value="3";nodes.activity.onchange();
nodes.frame.value="x180";nodes.frame.onchange();
nodes.p100.onclick();
assert.match(nodes.scenario.textContent,/倒水.*180°.* 10$/);
assert.equal(nodes.fullPrecision.textContent,"—");
assert.equal(nodes.fullNote.textContent,"没有提示");
assert.equal(nodes.fullSplit.className,"split empty");
assert.equal(nodes.fullFill.style.width,"0%");
assert.equal(nodes.normFalse.textContent,"36.00");
nodes.stairs.onclick();
nodes.prevalence.value="0";nodes.prevalence.oninput();
assert.equal(nodes.fullPrecision.textContent,"0.0%");
assert.equal(nodes.fullSplit.className,"split");
nodes.prevalence.value="100";nodes.prevalence.oninput();
assert.equal(nodes.fullPrecision.textContent,"100.0%");
assert.equal(nodes.normFill.style.width,"100%");
""")

    def test_alert_projection_matches_python(self):
        from mount import alerts, CLASSES, FRAMES
        report = json.loads(Path(__file__).with_name("rotation.json").read_text("utf-8"))
        checks = [[i, frame, p, q, alerts(report, p, frame, name, q)]
                  for i, name in enumerate(CLASSES) for frame in FRAMES
                  for p in [0, 10, 69, 100] for q in [0, 1, 20, 93, 100]]
        self.simulate("const checks=" + json.dumps(checks) + """
for(const [i,frame,p,q,pair] of checks){
  nodes.activity.value=String(i);
  nodes.frame.value=frame;
  nodes.share.value=String(p);
  nodes.prevalence.value=String(q);
  nodes.prevalence.oninput();
  for(const [key,score] of Object.entries(pair)){
    const text=s=>nodes[key+s].textContent;
    assert.equal(text("True"),score.true.toFixed(2));
    assert.equal(text("False"),score.false.toFixed(2));
    const n=score.precision;
    assert.equal(text("Precision"),n===null?"—":(100*n).toFixed(1)+"%");
    assert(Math.abs(parseFloat(nodes[key+"Fill"].style.width)-100*(n??0))<1e-8);
    assert.equal(nodes[key+"Note"].className,score.false>score.true?"warn":"");
  }
}
""")

    def test_policy_switches_and_reproduction(self):
        self.assertIn('href="#decision"', self.page)
        self.assertIn('id="penalty" type="range" min="1" max="100" step="1" value="5"', self.page)
        self.simulate("""
nodes.p100.onclick();
nodes.often.onclick();
nodes.pour.onclick();
assert.equal(nodes.bands.textContent,"1–5 → Never alert   |   6 → Axis   |   7–100 → Magnitude");
assert.equal(nodes.neverPolicy.className,"lowest");
assert.equal(nodes.neverMissed.textContent,"10.00");
assert.equal(nodes.alwaysErrors.textContent,"990.00");
nodes.w6.onclick();
assert.equal(nodes.fullPolicy.className,"lowest");
assert.equal(nodes.neverPolicy.className,"");
assert.equal(nodes.fullLoss.textContent,"56.86");
assert.equal(nodes.normLoss.textContent,"57.00");
assert.equal(nodes.command.textContent,
  "python3 -B mount.py --percent 10 --frame z90 --activity pour_water --prevalence 1 --miss-cost 6");
nodes.lang.onclick();
nodes.w7.onclick();
assert.match(nodes.caseSummary.textContent,/倒水.*1%.*10%.*90°/);
assert.match(nodes.choice.textContent,/仅幅值.*60.50/);
assert.equal(nodes.w6["aria-pressed"],"false");
assert.equal(nodes.w7["aria-pressed"],"true");
assert.equal(nodes.normPolicy.className,"lowest");
assert.equal(nodes.fullMissed.textContent,"3.75");
assert.equal(nodes.normMissed.textContent,"3.50");
nodes.stairs.onclick();
assert.match(nodes.command.textContent,/climb_stairs .*--miss-cost 7$/);
""")

    def test_exact_and_apparent_ties(self):
        self.simulate("""
nodes.activity.value="1";nodes.frame.value="x180";
nodes.penalty.value="10";nodes.p100.onclick();
assert.equal(nodes.fullLoss.textContent,"87.00");
assert.equal(nodes.normLoss.textContent,"87.00");
assert.match(nodes.choice.textContent,/Tied.*Axis.*Magnitude/);
assert.equal(nodes.normPolicy.className,"lowest");
nodes.share.value="3";nodes.frame.value="z90";nodes.prevalence.value="17";
nodes.w6.onclick();
assert.equal(nodes.fullLoss.textContent,"213.36");
assert.equal(nodes.normLoss.textContent,"213.36");
assert.equal(nodes.fullPolicy.className,"lowest");
assert.equal(nodes.normPolicy.className,"");
assert.match(nodes.choice.textContent,/Rounding/);
nodes.lang.onclick();
assert.match(nodes.choice.textContent,/未舍入/);
""")

    def test_policy_range_matches_python(self):
        from mount import CLASSES, FRAMES, decision
        report = json.loads(Path(__file__).with_name("rotation.json").read_text("utf-8"))
        checks = []
        for i, name in enumerate(CLASSES):
            for j, frame in enumerate(FRAMES):
                p, q = (31*i+17*j) % 101, [0, 1, 7, 17, 42, 100][j]
                results = [decision(report, p, frame, name, q, w) for w in range(1, 101)]
                checks.append([i, frame, p, q, [r["best"] for r in results],
                               [results[k-1]["policies"] for k in [1, 6, 100]]])
        self.simulate("const checks=" + json.dumps(checks) + """
for(const [i,frame,p,q,expected,scores] of checks){
  nodes.activity.value=String(i);
  nodes.frame.value=frame;nodes.share.value=String(p);nodes.prevalence.value=String(q);
  const names={Axis:"full",Magnitude:"norm","Never alert":"never","Always alert":"always"};
  for(const [j,w] of [1,6,100].entries()){
    nodes.penalty.value=String(w);nodes.penalty.oninput();
    const expanded=[];
    for(const band of nodes.bands.textContent.split(/ *[|] */)){
      const [span,models]=band.split(" → ");
      const [start,end=start]=span.split("–").map(Number);
      assert.equal(start,expanded.length+1);
      for(let k=start;k<=end;k++)expanded.push(models.split(" / ").map(m=>names[m]));
    }
    assert.deepEqual(expanded,expected);
    for(const [key,obj] of Object.entries(scores[j])){
      assert.equal(nodes[key+"Policy"].className,expected[w-1].includes(key)?"lowest":"");
      assert.equal(nodes[key+"Loss"].textContent,obj.loss.toFixed(2));
      assert.equal(nodes[key+"Errors"].textContent,obj.false.toFixed(2));
      assert.equal(nodes[key+"Missed"].textContent,obj.missed.toFixed(2));
    }
  }
}
""")

    def test_limit_failure_recovery_and_zero_targets(self):
        self.assertIn('href="#limits"', self.page)
        self.simulate("""
nodes.often.onclick();
nodes.tryLimit.onclick();
assert.equal(nodes.limitResult.className,"blocked");
assert.match(nodes.status.textContent,/No policy/);
assert.match(nodes.required.textContent,/43.*short by 1/);
assert.equal(nodes.fullRecall.textContent,"62.50%");
assert.equal(nodes.fullWhy.textContent,"Too many misses");
assert.equal(nodes.normVolume.textContent,"42.50");
assert.equal(nodes.normWhy.textContent,"Over budget");
assert.equal(nodes.limitCommand.textContent,
  "python3 -B mount.py --percent 10 --frame z90 --activity pour_water --prevalence 1 --miss-cost 5 --min-recall 63 --max-alerts 42");
nodes.fit.onclick();
assert.equal(nodes.ceiling.value,"43");
assert.equal(nodes.normLimit.className,"lowest");
assert.equal(nodes.fit.disabled,true);
assert.match(nodes.limitCommand.textContent,/--max-alerts 43$/);
assert.equal(nodes.neverPolicy.className,"lowest");
assert.equal(nodes.neverLimit.className,"");
nodes.floor.value="62";nodes.floor.oninput();
assert.match(nodes.required.textContent,/41$/);
nodes.fit.onclick();
assert.equal(nodes.fullLimit.className,"lowest");
nodes.lang.onclick();
assert.match(nodes.status.textContent,/三轴/);
nodes.prevalence.value="0";nodes.prevalence.oninput();
assert.equal(nodes.fit.disabled,true);
assert.equal(nodes.normRecall.textContent,"—");
assert.match(nodes.required.textContent,/没有目标动作/);
nodes.floor.value="0";nodes.floor.oninput();
nodes.fit.onclick();
assert.equal(nodes.ceiling.value,"0");
assert.equal(nodes.neverLimit.className,"lowest");
""")

    def test_hidden_budget_overflow_and_tie(self):
        self.simulate("""
nodes.activity.value="2";nodes.prevalence.value="52";
nodes.floor.value="70";nodes.ceiling.value="404";nodes.p0.onclick();
assert.equal(nodes.fullVolume.textContent,">404");
assert.equal(nodes.limitResult.className,"blocked");
assert.match(nodes.required.textContent,/405/);
nodes.fit.onclick();
assert.equal(nodes.fullLimit.className,"lowest");
nodes.activity.value="1";nodes.prevalence.value="1";
nodes.floor.value="10";nodes.frame.value="x180";
nodes.ceiling.value="1000";nodes.penalty.value="10";nodes.p100.onclick();
assert.match(nodes.status.textContent,/Axis .*Magnitude/);
assert.equal(nodes.normLimit.className,"lowest");
assert.equal(nodes.fullLimit.className,"lowest");
""")

    def test_limit_display_matches_exact_solver(self):
        from mount import CLASSES, FRAMES, limits
        report = json.loads(Path(__file__).with_name("rotation.json").read_text("utf-8"))
        checks = []
        for i, name in enumerate(CLASSES):
            for j, frame in enumerate(FRAMES):
                for q, floor, cap in [(0, 0, 0), (0, 1, 1000), (1, 63, 42),
                                       (50, 30, 500), (100, 100, 1000)]:
                    p = (11*i + 7*j) % 101
                    result = limits(report, p, frame, name, q, 5, floor, cap)
                    checks.append([i, frame, p, q, floor, cap, result])
        self.simulate("const checks=" + json.dumps(checks) + """
for(const [i,frame,p,q,floor,cap,expected] of checks){
  nodes.activity.value=String(i);nodes.frame.value=frame;
  nodes.share.value=String(p);nodes.prevalence.value=String(q);
  nodes.floor.value=String(floor);nodes.ceiling.value=String(cap);
  nodes.ceiling.oninput();
  assert.equal(nodes.limitResult.className,expected.best.length?"lowest":"blocked");
  for(const [k,obj] of Object.entries(expected.policies)){
    const reason=nodes[k+"Why"].textContent;
    assert.equal(nodes[k+"Limit"].className,expected.best.includes(k)?"lowest":"");
    assert.equal(/Over budget/.test(reason),!obj.passes_budget);
    assert.equal(/Too many misses|No targets/.test(reason),!obj.passes_recall);
  }
  const required=expected.required_budget;
  assert.equal(nodes.fit.disabled,required===null||required===cap);
  if(required!==null){
    nodes.fit.onclick();
    assert.equal(nodes.ceiling.value,String(required));
    assert.equal(nodes.limitResult.className,"lowest");
  }
}
""")

    def test_batch_risk_reproduction_and_shared_capacity(self):
        self.assertIn('href="#risk"', self.page)
        self.assertIn('<option selected value="95">', self.page)
        self.simulate("""
nodes.often.onclick();nodes.p100.onclick();nodes.batchExample.onclick();
assert.match(nodes.riskCase.textContent,/Pour water.*1%.*10%.*90°.*63%/);
assert.equal(nodes.limitResult.className,"lowest");
assert.equal(nodes.riskResult.className,"blocked");
assert.equal(nodes.normRisk.textContent,"42.86%");
assert.equal(nodes.normBudget.textContent,"53");
assert.equal(nodes.fullBudget.textContent,"51");
assert.equal(nodes.fullState.textContent,"Detection requirement unmet");
assert.match(nodes.riskGap.textContent,/10$/);
assert.equal(nodes.riskCommand.textContent,
  "python3 -B mount.py --percent 10 --frame z90 --activity pour_water --prevalence 1 --miss-cost 5 --min-recall 63 --max-alerts 43 --coverage 95");
nodes.applyBudget.onclick();
assert.equal(nodes.normRisk.textContent,"4.62%");
assert.equal(nodes.riskResult.className,"lowest");
assert.equal(nodes.applyBudget.disabled,true);
assert.equal(nodes.ceiling.value,"53");
assert.equal(nodes.slots.value,"53");
nodes.slots.value="52";nodes.slots.oninput();
assert.equal(nodes.normRisk.textContent,"6.21%");
assert.equal(nodes.ceilingText.textContent,"52");
nodes.coverage.value="99";nodes.coverage.onchange();
assert.equal(nodes.normBudget.textContent,"58");
nodes.lang.onclick();
assert.match(nodes.riskTitle.textContent,/99%.*58/);
nodes.coverage.value="90";nodes.coverage.onchange();
assert.equal(nodes.normBudget.textContent,"51");
assert.equal(nodes.normState.textContent,"两项达标");
nodes.prevalence.value="0";nodes.prevalence.oninput();
assert.equal(nodes.applyBudget.disabled,true);
assert.match(nodes.riskTitle.textContent,/没有目标动作/);
""")

    def test_batch_tail_numerical_edges(self):
        self.simulate("""
nodes.batchExample.onclick();
assert.equal(nodes.neverRisk.textContent,"0.00%");
assert.equal(nodes.alwaysRisk.textContent,"100.00%");
nodes.slots.value="1000";nodes.slots.oninput();
assert.equal(nodes.alwaysRisk.textContent,"0.00%");
assert.equal(nodes.normRisk.textContent,"0.00%");
nodes.slots.value="110";nodes.slots.oninput();
assert.equal(nodes.normRisk.textContent,"<0.01%");
assert(parseFloat(nodes.normBar.style.width)>0);
nodes.slots.value="0";nodes.slots.oninput();
assert.equal(nodes.normRisk.textContent,">99.99%");
nodes.floor.value="0";nodes.floor.oninput();
assert.equal(nodes.riskTitle.textContent,"95% · Minimum capacity per batch 0");
""")

    def test_batch_risk_against_python(self):
        from mount import CLASSES, FRAMES, overload
        report = json.loads(Path(__file__).with_name("rotation.json").read_text("utf-8"))
        checks = []
        for i, name in enumerate(CLASSES):
            for j, frame in enumerate(FRAMES):
                for coverage in (90, 95, 99):
                    p, q = (13*i + j) % 101, [0, 1, 17, 40, 85, 100][j]
                    cap = 10*q
                    for block in (1, 2, 5, 10, 20):
                        result = overload(report, p, frame, name, q, 5, 63, cap, coverage, block)
                        checks.append([i, frame, p, q, cap, coverage, block, result])
        self.simulate("const checks=" + json.dumps(checks) + """
for(const [i,frame,p,q,cap,confidence,block,res] of checks){
  nodes.block.value=String(block);
  nodes.activity.value=String(i);nodes.frame.value=frame;
  nodes.share.value=String(p);nodes.prevalence.value=String(q);
  nodes.ceiling.value=String(cap);nodes.coverage.value=String(confidence);
  nodes.block.onchange();
  assert.equal(nodes.slots.value,String(cap));
  for(const [k,row] of Object.entries(res.policies)){
    const risk=parseFloat(nodes[k+"Bar"].style.width)/100;
    assert(Math.abs(risk-row.risk)<1e-12);
    assert.equal(nodes[k+"Budget"].textContent,String(row.budget));
    assert.equal(nodes[k+"Bar"].className,row.passes_recall && row.budget<=cap?"safe":"");
  }
  const need=res.required_budget;
  assert.equal(nodes.applyBudget.disabled,need===null||need===cap);
  if(need!==null){
    nodes.applyBudget.onclick();
    assert.equal(nodes.slots.value,String(need));
    assert.equal(nodes.riskResult.className,"lowest");
  }
}
""")

    def test_burst_preset_and_capacity_steps(self):
        self.simulate("""
nodes.often.onclick();nodes.p100.onclick();
nodes.burstExample.onclick();
assert.equal(nodes.block.value,"5");
assert.equal(nodes.slots.value,"53");
assert.equal(nodes.normBase.hidden,false);
assert.equal(nodes.normBase.textContent,"Independent · 4.62% overflow · 53 slots needed");
assert.equal(nodes.normRisk.textContent,"23.30%");
assert.equal(nodes.normMean.textContent,"Mean alerts · 42.50");
assert.equal(nodes.normBudget.textContent,"65");
assert.equal(nodes.riskResult.className,"blocked");
assert.equal(nodes.riskCommand.textContent,
 "python3 -B mount.py --percent 10 --frame z90 --activity pour_water --prevalence 1 --miss-cost 5 --min-recall 63 --max-alerts 53 --coverage 95 --block-size 5");
nodes.lang.onclick();
assert.match(nodes.normBase.textContent,/独立触发.*4.62%.*53/);
for(const [cap,risk] of [[54,"23.30%"],[55,"14.67%"],[64,"8.63%"]]){
  nodes.slots.value=String(cap);nodes.slots.oninput();
  assert.equal(nodes.normRisk.textContent,risk);
  assert.equal(nodes.normState.textContent,"容量不足");
}
nodes.applyBudget.onclick();
assert.equal(nodes.slots.value,"65");
assert.equal(nodes.normRisk.textContent,"4.76%");
assert.equal(nodes.normState.textContent,"两项达标");
assert.equal(nodes.applyBudget.disabled,true);
nodes.batchExample.onclick();
assert.equal(nodes.block.value,"1");
assert.equal(nodes.normBase.hidden,true);
assert.equal(nodes.normRisk.textContent,"42.86%");
assert(!nodes.riskCommand.textContent.includes("--block-size"));
""")

    def test_replay_window_boundaries_and_provenance(self):
        self.assertIn('href="#merge"', self.page)
        self.simulate(r"""
assert.equal(nodes.volume.textContent,"9 messages → 5 notifications");
assert.match(nodes.detail.textContent,/1 retry removed.*3 grouped.*8 unique/);
assert.match(nodes.tickets.textContent,/0–4 s    #1 #2 #3\n/);
assert.match(nodes.tickets.textContent,/5–6 s    #4 #5/);
nodes.mergeOff.onclick();
assert.equal(nodes.volume.textContent,"9 messages → 8 notifications");
assert.equal(nodes.mergeOff["aria-pressed"],"true");
for(const [w,total] of [8,8,6,5,5,5,5,4,4,4,4].entries()){
  nodes.seconds.value=String(w);nodes.seconds.oninput();
  const lines=nodes.tickets.textContent.split("\n");
  assert.equal(lines.length,total);
  assert.equal(nodes.mergeCommand.textContent,"python3 -B mount.py --merge-window "+w+" --events events.json");
  const ids=lines.flatMap(line=>line.match(/#\d+/g).map(id=>line.slice(0,6)+id));
  assert.equal(new Set(ids).size,8);
  assert.equal(ids.length,8);
  if(w===6)assert.match(lines[0],/0–5 s    #1 #2 #3 #4$/);
}
""")

    def test_conflict_clears_results_and_recovers(self):
        self.simulate(r"""
nodes.mergeFail.onclick();
assert.equal(nodes.tickets.textContent,"");
assert.equal(nodes.mergeResult.className,"blocked");
assert.equal(JSON.parse(nodes.trace.textContent).at(-1).activity,"drink_glass");
nodes.lang.onclick();
assert.equal(nodes.volume.textContent,"整批拒绝");
nodes.mergeOn.onclick();
assert.equal(nodes.volume.textContent,"9 条消息 → 5 条通知");
assert.match(nodes.tickets.textContent,/A \/ S1    倒水/);
assert.match(nodes.tickets.textContent,/B \/ S1    倒水/);
assert.match(nodes.tickets.textContent,/A \/ S2    倒水/);
assert.match(nodes.tickets.textContent,/喝水/);
assert.equal(JSON.parse(nodes.trace.textContent).at(-1).activity,"pour_water");
assert.equal(nodes.mergeResult.className,"lowest");
""")

    def test_sqlite_replay_snapshots(self):
        snapshots = json.loads(re.search(r"const recovery=(.*);", self.page)[1])
        self.assertEqual(snapshots["exit"], 73)
        start, retry, following, rollback, replay = snapshots["steps"]
        self.assertEqual(start["groups"], retry["groups"])
        self.assertEqual((retry["unique"], retry["retries"]), (0, 3))
        self.assertEqual((following["unique"], following["notifications"]), (5, 3))
        self.assertEqual(following["groups"][0]["seqs"], [1, 2, 3])
        self.assertEqual(following["groups"], rollback["groups"])
        self.assertEqual(rollback["groups"], replay["groups"])
        self.assertEqual((replay["unique"], replay["notifications"], replay["retries"]), (0, 0, 9))

    def test_sqlite_replay_controls(self):
        self.simulate("""
assert.equal(nodes.groupCount.textContent,"2");
nodes.saveStep1.onclick();
assert.equal(nodes.newCount.textContent,"0");
assert.equal(nodes.retryCount.textContent,"3");
nodes.saveStep2.onclick();
assert.equal(nodes.storedCount.textContent,"8");
assert.equal(nodes.newCount.textContent,"3");
assert.match(nodes.savedGroups.textContent,/#1 #2 #3/);
nodes.saveStep3.onclick();
nodes.lang.onclick();
assert.match(nodes.stepExplain.textContent,/整批回滚/);
assert.equal(nodes.ledger.className,"blocked");
assert(!nodes.savedGroups.textContent.includes("#7"));
nodes.saveStep4.onclick();
assert.equal(nodes.retryCount.textContent,"9");
assert.equal(nodes.groupCount.textContent,"5");
assert.equal(nodes.saveStep3["aria-pressed"],"false");
assert.equal(nodes.saveStep4["aria-pressed"],"true");
nodes.saveStep0.onclick();
assert.equal(nodes.storedCount.textContent,"3");
""")

    def test_sync_pages_match_receipt_and_preserve_group(self):
        cases = json.loads(re.search(r"const scenarios=(.*);", self.page)[1])
        self.assertEqual([item["history"] for item in cases], [100, 1000, 10000])
        for item in cases:
            n = item["history"]
            self.assertEqual(item["receipt"], dict(received=3, unique=2, retries=1,
                                                   notifications=1, cursor=n+2))
            self.assertEqual([p["next_cursor"] for p in item["pages"]], [n+1, n+2])
            self.assertEqual([p["has_more"] for p in item["pages"]], [True, False])
            self.assertEqual([p["changes"][0]["group_id"] for p in item["pages"]], [n+1, n+1])
            self.assertEqual(item["page_bytes"], sum(len(json.dumps(p).encode())
                                                     for p in item["pages"]))
            self.assertLess(item["receipt_bytes"] + item["page_bytes"], item["full_bytes"])

    def test_sync_resumes_only_after_apply(self):
        self.simulate("""
assert.equal(nodes.fullBytes.textContent,"242,684 bytes");
assert.equal(nodes.receiptBytes.textContent,"79 bytes");
assert.match(nodes.syncVolume.textContent,/420 bytes/);
assert.match(nodes.position.textContent,/10,000 .*10,002/);
nodes.read1.onclick();
nodes.lang.onclick();
assert.match(nodes.position.textContent,/10,001 .*10,002/);
assert.equal(nodes.read1["aria-pressed"],"true");
nodes.read2.onclick();
assert.match(nodes.readNote.textContent,/10002.*10001/);
assert.match(nodes.position.textContent,/10,002 .*10,002/);
nodes.hist0.onclick();
assert.equal(nodes.fullBytes.textContent,"2,370 字节");
assert.equal(nodes.read0["aria-pressed"],"true");
assert.match(nodes.position.textContent,/100 .*102/);
nodes.hist1.onclick();
assert.equal(nodes.receiptBytes.textContent,"78 字节");
nodes.read2.onclick();
assert.match(nodes.readNote.textContent,/1002.*1001/);
""")

    def test_reader_crash_trace(self):
        trace = json.loads(re.search(r"const checkpoints=(.*);", self.page)[1])
        self.assertEqual([s["saved"] for s in trace], [2, 2, 4, 6, 6])
        self.assertEqual([s["exit"] for s in trace], [0, 74, 0, 73, 0])
        self.assertEqual([s["reply"] is None for s in trace], [False, True, False, True, False])
        self.assertEqual(trace[0]["rows"], trace[1]["rows"])
        self.assertEqual(trace[3]["rows"], trace[4]["rows"])
        self.assertEqual(trace[4]["reply"], dict(before=6, after=6, applied=0, has_more=False))
        self.assertEqual(trace[4]["rows"], [[1, 1], [2, 1], [3, 1], [4, 1], [5, 1], [6, 6]])

    def test_reader_crash_controls(self):
        self.simulate("""
assert.match(nodes.cpProgress.textContent,/2 .*6 .*Success/);
nodes.cp1.onclick();
assert.equal(nodes.rec3.className,"undone");
assert.match(nodes.cpNote.textContent,/rolled back/);
nodes.lang.onclick();
assert.equal(nodes.cp1["aria-pressed"],"true");
assert.match(nodes.cpProgress.textContent,/2 .*6 .*74/);
nodes.cp2.onclick();
assert.equal(nodes.rec3.className,"saved");
assert.equal(nodes.rec5.className,"");
assert.match(nodes.cpGroups.textContent,/提醒 #1 ← 1, 2, 3, 4$/);
nodes.cp3.onclick();
assert.match(nodes.cpProgress.textContent,/6 .*6 .*73/);
const completed=nodes.cpGroups.textContent;
nodes.cp4.onclick();
assert.match(nodes.cpNote.textContent,/新增 0 条/);
assert.equal(nodes.cpGroups.textContent,completed);
assert.match(completed,/提醒 #6 ← 6$/);
nodes.lang.onclick();
assert.match(nodes.cpNote.textContent,/six events/);
nodes.cp0.onclick();
assert.equal(nodes.rec3.className,"");
assert.equal(nodes.cp4["aria-pressed"],"false");
""")

    def test_migration_audit_matches_disposable_replica_snapshots(self):
        cases = json.loads(re.search(r"const audits=(.*);", self.page)[1])
        self.assertEqual([item["exit"] for item in cases], [3, 3, 0, 0])
        self.assertEqual([item["result"]["first_bad_id"] for item in cases], [3, 4, None, None])
        self.assertEqual([item["result"]["status"] for item in cases],
                         ["DIVERGED", "DIVERGED", "BEHIND", "MATCH"])
        for item in cases:
            result = item["result"]
            self.assertEqual(item["source"], list(range(6)))
            matches = 0
            for second, copied in zip(item["source"], item["replica"]):
                if copied != second:
                    break
                matches += 1
            self.assertEqual(matches, result["checked"])
        self.assertEqual(cases[0]["replica"][2], 3)
        self.assertIsNone(cases[1]["replica"][3])
        self.assertEqual(cases[2]["replica"][4:], [None, None])

    def test_migration_controls_and_translation(self):
        self.simulate("""
assert.equal(nodes.audit0["aria-pressed"],"true");
assert.match(nodes.auditVerdict.textContent,/event #3/);
assert.equal(nodes.srcTime2.textContent,"2");
assert.equal(nodes.copyTime2.textContent,"3");
assert.equal(nodes.copyTime2.className,"different");
nodes.audit1.onclick();
assert.equal(nodes.copyTime2.className,"");
assert.equal(nodes.copyTime3.textContent,"—");
assert.equal(nodes.copyTime3.className,"different");
nodes.lang.onclick();
assert.match(nodes.auditVerdict.textContent,/第 4 条/);
assert.match(nodes.auditEvidence.textContent,/进度 6 .*进度 6 .*匹配 3 .*退出码 3/);
nodes.audit2.onclick();
assert.equal(nodes.copyTime3.className,"");
assert.equal(nodes.copyTime4.className,"waiting");
assert.match(nodes.auditEvidence.textContent,/BEHIND/);
assert.equal(nodes.auditDecision.className,"blocked");
nodes.audit3.onclick();
assert.equal(nodes.auditDecision.className,"lowest");
assert.equal(nodes.copyTime5.textContent,"5");
assert.equal(nodes.copyTime5.className,"");
assert.match(nodes.auditVerdict.textContent,/6 条记录完全一致/);
nodes.lang.onclick();
assert.equal(nodes.audit3["aria-pressed"],"true");
assert.match(nodes.auditEvidence.textContent,/MATCH/);
""")

    def test_cutover_codes_across_both_plans(self):
        cases = json.loads(re.search(r"const cutoverCases=(.*);", self.page)[1])
        self.assertEqual([row["plain_exit"] for row in cases], [0, 0, 0, 0, 3])
        self.assertEqual([[plan["exit"] for plan in row["plans"]] for row in cases],
                         [[4, 4], [0, 4], [4, 4], [4, 0], [3, 3]])
        self.assertEqual([row["audit"]["cursor"] for row in cases], [4, 6, 6, 7, 7])
        self.assertEqual([row["audit"]["head"] for row in cases], [6, 6, 7, 7, 7])
        self.assertEqual(cases[2]["plans"][0]["blockers"], ["HEAD_CHANGED", "BEHIND"])
        self.assertEqual(cases[4]["plans"][1]["blockers"], ["DIVERGED"])
        self.assertEqual(cases[4]["audit"]["first_bad_id"], 3)

    def test_plan_toggle_preserves_moment_and_language(self):
        self.simulate("""
assert.equal(nodes.moment3["aria-pressed"],"true");
assert.equal(nodes.target0["aria-pressed"],"true");
assert.equal(nodes.valPlan.textContent,"6");
assert.equal(nodes.valSource.textContent,"7");
assert.equal(nodes.valCopy.textContent,"7");
assert.match(nodes.gateProof.textContent,/0 .MATCH.*4 .HOLD/);
nodes.target1.onclick();
assert.equal(nodes.moment3["aria-pressed"],"true");
assert.equal(nodes.gateBox.className,"lowest");
assert.match(nodes.gateProof.textContent,/0 .PASS/);
nodes.lang.onclick();
assert.equal(nodes.target1["aria-pressed"],"true");
assert.match(nodes.gateAdvice.textContent,/7 条/);
nodes.moment4.onclick();
assert.match(nodes.gateAdvice.textContent,/第 3 条/);
assert.match(nodes.gateProof.textContent,/3 .HOLD/);
nodes.moment2.onclick();
nodes.target0.onclick();
assert.match(nodes.gateAdvice.textContent,/编号是 7.*编号是 6.*没追平/);
assert.equal(nodes.gateBox.className,"blocked");
nodes.moment0.onclick();
assert.equal(nodes.valCopy.textContent,"4");
assert.ok(parseFloat(nodes.barCopy.style.width)<parseFloat(nodes.barPlan.style.width));
assert.match(nodes.gateProof.textContent,/0 .BEHIND.*4 .HOLD/);
nodes.moment1.onclick();
assert.match(nodes.gateTitle.textContent,/通过/);
nodes.lang.onclick();
assert.match(nodes.gateTitle.textContent,/PASS/);
assert.equal(nodes.target0["aria-pressed"],"true");
""")
