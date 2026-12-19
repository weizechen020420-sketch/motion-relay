# Can a weekly report quote this number?

Three implementations agreed on 705 of 705 classifications. The original model was correct on 499 of 705 held-out recordings. An assistant drafting a report could turn the first result into a misleading claim of perfect accuracy. This offline tool checks one structured proposal against a small catalog of local evidence before rendering a sentence in English and Chinese.

[Inspect the 20 handwritten challenges](claims.json) · [Read the validator](claims.py) · [Run the tests](test_claims.py)

**Scope of evaluation.** Ten accepted and ten rejected examples exercise the validator. All were written specifically for this fixture. No language model generated these responses. The counts measure fixture outcomes only. They provide no estimate of a model's error rate.

## Try one claim

Run from this directory with Python 3.9 or later. The standard library and the checked-in reports suffice.

```sh
python3 -B -m unittest -v test_claims
python3 -B claims.py --check
echo '{"source":"metrics.json","metric":"accuracy","value":339,"denominator":405,"scope":"accepted_at_015"}' | python3 -B claims.py --stdin
```

The accepted result includes this sentence in `en`.

> At margin ≥ 0.15, the original model was correct on 339/405 (83.70%) automatically accepted held-out recordings.

Change only `scope` to `held_out_all`. The result becomes `ok=false` with `reason="denominator_mismatch"`. The full test population contains 705 trials. Changing the denominator alone to 705 would still fail because the count of correct predictions before review is 499.

## Connect a report-writing assistant

1. Read the `schema` property of [claims.json](claims.json) as the tool's JSON input schema. Offer the source table below as context. Ask the assistant for a single proposed fact per call.
2. Pass its tool arguments as one UTF-8 JSON object on standard input. Use a fixed argument list and keep proposed values out of shell commands. `value` is the integer numerator. Both counts must match exactly, even if a different fraction gives the same percentage.
3. Require a successful process exit and `ok=true`. Insert the returned `en` or `zh` verbatim and attach the approved source. On rejection, keep the fixed explanation for review and omit that sentence. Keep model-written text outside the verified section.
4. To evaluate a model later, save separate, redacted tool-call traces, tag the model and prompt versions, and independently label what each task requested. Track incorrect acceptances, incorrect rejections and omissions separately. A model can return a true fact unrelated to the question.

```python
import json
import subprocess
import sys
from pathlib import Path

tool = Path("claims.py").resolve()
catalog = json.loads(tool.with_name("claims.json").read_bytes())
input_schema = catalog["schema"]
proposal = catalog["cases"][0]["input"]  # Replace with a single tool call.
run = subprocess.run(
    [sys.executable, "-B", str(tool), "--stdin"],
    input=json.dumps(proposal, allow_nan=False).encode("utf-8"),
    capture_output=True, timeout=5,
)
run.check_returncode()
result = json.loads(run.stdout)
if result["ok"] is True:
    print(result["en"])
    print(result["zh"])
```

The transport accepts up to 4,096 bytes and requires exactly five fields. Duplicate keys, floating-point tokens, extra prose and other JSON values are rejected. The schema constrains the shape and vocabularies. The Python validator additionally checks compatible combinations, integer token types and exact counts. Exit codes are 0 for acceptance, 1 for rejection and 2 for local evidence or command errors.

## Allowed combinations

| Source | Metric | Scope | Numerator / denominator |
| --- | --- | --- | --- |
| [metrics.json](metrics.json) | `accuracy` | `held_out_all` | 499 / 705 correct before review, from the confusion matrix diagonal |
| [metrics.json](metrics.json) | `accuracy` | `accepted_at_015` | 339 / 405 correct among accepted trials, cross-checked with the connected pipeline |
| [metrics.json](metrics.json) | `coverage` | `held_out_all` | 405 / 705 automatically accepted at margin ≥ 0.15 |
| [parity.json](parity.json) | `winner_agreement` | `shared_model` | 705 / 705 identical winners across Python, C99 and JavaScript |
| [cadence.json](cadence.json) | `accuracy` | `exploratory_folds` | 552 / 705 correct on the same participant folds used to investigate errors |
| [pipeline.json](pipeline.json) | `correct_on_time` | `simulated_outage_fifo` | 182 / 705 timely correct automatic labels |
| [pipeline.json](pipeline.json) | `correct_on_time` | `simulated_outage_priority` | 171 / 705 timely correct automatic labels |
| [pipeline.json](pipeline.json) | `review_on_time` | `simulated_outage_fifo` | 189 / 300 review requests received on time |
| [pipeline.json](pipeline.json) | `review_on_time` | `simulated_outage_priority` | 225 / 300 review requests received on time |
| [receipt.json](receipt.json) | `duplicate_replies` | `local_http_ack` | 6 / 78 local HTTP requests recognized as retries |

Each pipeline batch has a simulated 20-second outage and a five-second deadline. A timely review request says nothing about how quickly a human responded. The separate HTTP test simulates lost acknowledgements and keeps 72 unique events after 78 requests.

## Reproduction and limits

`python3 -B claims.py --check` rebuilds all ten supported facts, checks each hand-authored expected decision and compares the full UTF-8 output with the saved fixture byte for byte. Running without flags prints the fixture to stdout. After intentional evidence changes, review affected counts, examples and expectations before replacing the fixture.

Only five repository filenames are read for evidence. The program treats source strings as identifiers, rejects symlinks and builds output from trusted templates. It checks selected cross-report invariants and trusts the local reports and code. It cannot authenticate files, assess arbitrary prose, establish clinical validity, verify live network behavior or detect cherry-picking across otherwise correct sentences. Check the upstream experiments and review the complete report before publication.
