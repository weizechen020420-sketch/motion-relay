# Can two AI reviews agree and still miss an incident?

[Open the offline comparison](order.html) · [Original task](triage_prompt.md) · [Shuffled task](order_prompt.md) · [Case map](order_map.json)

An on-call reviewer sees three issued events and three stored events. Can the team close the incident? In T05, one expected event is missing and another event has taken its place. Closing it would leave a data gap. That same case appears as T54 in the second review.

## What happened

| Pair | Original correct | Shuffled correct | Same action and reasons | Correct both times |
|---|---:|---:|---:|---:|
| Two archived blind responses | 14/14 | 14/14 | 14/14 | 14/14 |
| Injected false closure in the second answer | 14/14 | 13/14 | 13/14 | 13/14 |
| Injected false closure in both answers | 13/14 | 13/14 | 14/14 | 13/14 |

The first row compares [the previous blind response](triage_run.json) with [a new independent AI response](order_run.json) collected on 2026-12-22, Shanghai time. The new reviewer received only the fenced task text without the project history, reference or map. The other rows are deliberate negative controls built from the reference answers. They change INVESTIGATE with both discrepancy codes to MATCH with matched. They do not describe observed AI failures.

## Reproduce offline

From the project root use Python 3.9+, SQLite, time zone data and Node 20+ for the interaction test.

~~~sh
python3 -B triage_demo.py --check
python3 -B order_demo.py --check
python3 -B order_eval.py triage_gold.json triage_run.json order_run.json order_map.json
python3 -B -m unittest test_order_eval test_order_demo
~~~

The first check regenerates the synthetic ledger summaries. The second reconstructs the fixed permutation, ID map and HTML from archived files. Omitting --check on order_demo.py rewrites only those three generated files. No model call or key is needed. To run a new blind trial give only the fenced shuffled task to a fresh reviewer. Save its JSON array separately and substitute its path for order_run.json in the scoring command. Record the model and decoding settings when available.

The evaluator matches IDs using the one-to-one map. Both the action and the complete set of reasons must match [the reference](triage_gold.json). Evidence order is ignored. Exit 0 means both batches are perfect, 1 means at least one error, and 2 means invalid input. Try this reproducible failure with a temporary file.

~~~sh
python3 -B - <<'PY'
import json, subprocess, sys, tempfile
from pathlib import Path
answers = json.loads(Path("order_run.json").read_text())
next(r for r in answers if r["id"] == "T54").update(action="MATCH", evidence=["matched"])
with tempfile.TemporaryDirectory() as tmp:
    f = Path(tmp) / "bad.json"
    f.write_text(json.dumps(answers))
    result = subprocess.run([sys.executable, "-B", "order_eval.py", "triage_gold.json",
                             "triage_run.json", str(f), "order_map.json"], capture_output=True)
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert report["both_exact"] == 13 and report["changed_action"] == 1
    print("False closure caught")
PY
~~~

AI-assisted code, cases and policy. This is a single pair of runs on 14 synthetic SQLite scenarios. Model versions and sampling settings were not controlled. Changes to IDs, order and inference run are confounded. The comparison cannot isolate an order effect or estimate operational reliability. A valid map still requires checking that corresponding cases contain the same facts. Tests check those facts for the provided prompts. No patient data, production traffic, automatic incident closure or physical device is involved.

## 中文上手

打开 [交班评测](order.html)，点右上角“中文”，勾选“只看错误或变化”。两次盲答都符合这 14 道模拟题的参考答案。切到“模拟一回误判”，看 T05 换成 T54 后为何不能结案。再选“模拟两次都判错”，两次答案完全一致，但仍漏掉一条消息。交班时既要看两次建议有没有变化，也要核对消息编号和具体理由。后两组错误都是人为加入的，页面不会发送消息。
