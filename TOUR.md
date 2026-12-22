# Four decisions in Motion Relay

Open [tour.html](tour.html) locally. It contains all four tables, the language switch and the expandable decisions. No server, installation or account is required to view it. The footer links are optional. Press Tab and Space to switch languages or open a decision.

## Reproduce

Use Python 3.9+ in the project directory.

```sh
python3 -B -m unittest -v test_tour_evidence test_tour
python3 -B tour.py --check
```

The first command tests disposable copies with altered counts, bad status transitions, a fabricated successful exit and a missing simulation flag. The second regenerates the page in memory and fails on any byte difference. Run without the flag to rebuild after reviewing a change. The generator uses only the local reports and template. The portable HTML is a snapshot, so a later change in a source report requires regeneration.

| Question | Evidence | Reproduce the underlying check |
| --- | --- | --- |
| When can the model ranking reverse? | [Class proportions](MIX.md) | `python3 -B mix_demo.py --check` |
| When does an extra slot matter? | [Review limits](CAPACITY.md) | `python3 -B capacity_demo.py --check` |
| Was the write committed? | [Loopback delivery](WIRE.md) | `python3 -B wire_demo.py --check` |
| What remains to be handed over? | [Incident journal](INCIDENTS.md) | `python3 -B incident_demo.py --check` |

For the last two, allow child processes, SQLite and local loopback sockets. The page itself never executes those experiments. The gap is neural accuracy minus centroid accuracy in percentage points. Review slots count clips, not staff. The two delivery experiments have separate clocks and event sets. Do not combine their counts into one pipeline.

AI-assisted engineering portfolio. The first two cases use [aggregate wrist activity results](MODEL.md#data-credit) and hypothetical scenarios. No training data are bundled. The last two use synthetic inputs and local fault injection. These results do not establish clinical performance or production reliability.

## 中文上手

打开 tour.html，点右上角 EN / 中文。先看表中两种条件的差异，再展开“该怎么做？”。可以先讲第三组：发送端都没收到回复，但一种情况根本没连上，另一种已经写入。重试时保留原编号，接收端才能识别重复消息。最后一组中，恢复上传时仍缺一条，不能直接交接成“全部收齐”。

## When one more unfamiliar clip changes the policy

Open [the review panel](tour.html#capacity) and change the unfamiliar count with the number buttons or arrow keys. The page contains four precomputed scenarios. To calculate your own, run this in the project directory.

```sh
python3 -B -m unittest test_novelty test_tour
python3 -B - <<'PY'
import json
from novelty import project
with open("open_set.json", encoding="utf-8") as source:
    report = json.load(source)
for n in (133, 134, 135, 603, 604):
    result = project(report, n, 425, 66, 18)
    print(n, result["minimum"], result["shortfall"])
PY
```

| Unfamiliar in 839 | Minimum slots | Gap at 425 | Limiting factor |
| ---: | ---: | ---: | --- |
| 133 | 558 | 133 | Original setting exceeds the familiar error cap |
| 134 | 425 | 0 | Original batch, both caps bind |
| 135 | 559 | 134 | Original setting exceeds the unfamiliar error cap |
| 603 | 786 | 361 | Margin 0.40 reaches the unfamiliar cap |
| 604 | None | None | All 12 settings fail even with unlimited slots |

For a batch with n unfamiliar clips, scale each known count by (839 − n)/705 and each unfamiliar count by n/134. At 135 the original guarded rule would accept 18 × 135/134 ≈ 18.13 unfamiliar clips in expectation. Rounding to 18 would approve it incorrectly. Margin 0.25 needs 433 × 704/705 + 125 × 135/134 ≈ 558.32 reviews. Round up once to 559. The jump comes from switching between discrete settings.

The planner compares exact fractions. It reports the lightest eligible workload separately from the feasible setting with the most correct automatic labels. The simulation assumes constant within-group rates, known composition and one slot per clip. It does not estimate uncertainty or guarantee service levels. Validate with fresh labeled batches before setting staffing levels. AI-assisted implementation using public aggregates only.

**中文上手**　打开第二组，先点 134，再点 135。总数不变，陌生动作多一段就使原方案预计误收超过上限，改用更严的规则才需要多复核 134 段。点 604 时，现有 12 种设置都不能达标，单纯加人没有用。这里算的是模拟工作量，不能直接当作真实排班人数。

## Choose a rule before the batch arrives

[Open the shift planning switch](tour.html#advance). The first view assumes the exact number of unfamiliar clips is known before choosing a setting. Turn on **Lock one rule in advance** to plan with only a forecast range. This independent scenario keeps the same 839 clips but changes the false accept cap to 30. It compares **expected** counts, under constant within-group rates.

Run in the project directory with Python 3.9+ and the standard library. The five arguments are the lowest and highest unfamiliar counts, available review slots, allowed wrong familiar labels and allowed unfamiliar false accepts.

```sh
python3 -B -m unittest test_range_plan test_range_demo
python3 -B range_demo.py --check
python3 -B range_demo.py --limits 100 200 558 66 30
python3 -B range_demo.py --limits 100 200 580 66 30
```

The 558-slot command deliberately exits 1. With precise foreknowledge, all 101 mixes fit by switching settings. If the device needs one setting for the entire range, 579 still fails. At 580 the command exits 0. The lowest-demand eligible setting uses margin 0.25. At 200 unfamiliar clips its expected workload is 639 × 433/705 + 200 × 125/134 ≈ 579.03, rounded up to 580. The 22-slot difference measures the cost of committing early. It stays 22 even when the budget changes. A null minimum means the error limits cannot be met. Invalid ranges exit 2.

Each count varies linearly with the mix. The fixed-policy solver checks each setting at both endpoints and takes the worse value of each metric separately. Those values need not occur together. Independent tests enumerate every integer mix for selected ranges using raw group counts. The informed comparison also scans all integer mixes because the winning setting can change in the interior.

AI-assisted simulation from public UCI aggregates. The exact mix may be unknown even after inference. The informed result is a benchmark, not a deployable forecast. No staffing times, patient data, confidence bounds or service guarantees are implied.

**中文上手**　打开第二组下面的“交班前就得定好规则”，勾选“提前锁定同一套规则”。这次把误收上限改成 30 段。只知道陌生动作有 100 到 200 段时，班前要按 580 个复核名额做准备。558 个名额只有在能提前知道准确构成并按需换规则时才够。一个名额代表处理一段动作。
