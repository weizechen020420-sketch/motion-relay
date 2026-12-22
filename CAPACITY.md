# Can the review team handle this batch?

[Open the planner](capacity.html) · [Inspect the published counts](open_set.json) · [Review the evaluation protocol](OPEN_SET.md)

A wearable can assign one of seven labels or defer a clip to a human. The review team has a fixed number of slots. A low deferral count can hide two kinds of mistakes. The model can confuse two familiar actions, or give an unfamiliar action a familiar label. The planner puts separate limits on both.

## Reproduce offline

Use Python 3.9+ and Node 20+ in this directory. No training data, server, account or additional packages are needed.

```sh
python3 -B -m unittest -v test_capacity
node --test test_capacity.cjs
python3 -B capacity_demo.py --check
python3 -B capacity_demo.py --limits 425 66 18
```

The arguments are review slots, wrong known labels and unfamiliar false acceptances, in that order. Exit 0 means a policy fits. Exit 1 returns a valid infeasibility result with a null choice. Exit 2 rejects invalid inputs. Without options the generator rebuilds the self-contained page. Node tests exercise its script using DOM stand-ins.

| Slots | Wrong cap | False cap | Result | Correct automatically | Reviews |
| ---: | ---: | ---: | --- | ---: | ---: |
| 424 | 66 | 18 | Short by one slot | — | — |
| 425 | 66 | 18 | Guarded 0.15 | 330 | 425 |
| 425 | 66 | 21 | Margin 0.15 | 339 | 413 |
| 839 | 66 | 3 | No tested policy meets the error caps | — | — |

Try the failure cases individually.

```sh
python3 -B capacity_demo.py --limits 424 66 18
python3 -B capacity_demo.py --limits 839 66 3
python3 -B capacity_demo.py --limits -1 66 18
```

At 424 slots, margin 0.15 fits the budget but mislabels 21 unfamiliar clips, exceeding the cap by three. Guarded 0.15 defers 309 familiar and 116 unfamiliar clips. It meets both error limits but needs one more slot. With a false cap of three even the smallest observed false count (four) fails. An all-manual fallback is outside the twelve tested policies.

## Decision rule and limitations

Read the six published margin thresholds with and without the distance guard. Verify the 705 familiar and 134 unfamiliar clips separately in each row. Count one slot per deferral. All three limits are inclusive. Among feasible rows maximize correct automatic decisions. Break ties by fewer reviews, fewer false acceptances, fewer wrong known labels, margin alone, then lower threshold. The minimum budget ignores only the slot constraint. A null minimum means the error limits alone exclude every row.

The UI bounds inputs by the relevant batch sizes. The Python API also accepts larger nonnegative integer limits. No interpolation, retraining or live deployment occurs. Selecting a policy on the evaluation batch is exploratory. No future accuracy or reviewer performance follows from this comparison.

AI-assisted portfolio experiment using aggregate UCI wrist activity counts (Bruno et al., 2012). The unfamiliar clips come from five participants. The fixed batch, assumed caps and one-slot review cost do not model a live stream, staffing hours, medical safety or clinical decisions. See [attribution and data handling](MODEL.md#data-credit).

## 中文上手

打开页面，先看 424 个复核名额为什么不够。普通方案只需复核 413 段，可惜把 21 段陌生动作认成了已知动作，超过上限 3 段。点“增加一个名额”，带距离检查的方案就能满足三项限制。再点“严控误收”，即使有 839 个名额，现有 12 个方案仍然全部超限。这时要考虑更换规则或另设全部人工复核流程。每个名额只代表复核一段，不能直接换算成人数。
