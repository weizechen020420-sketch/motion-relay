# Would you approve the new classifier?

Open [the offline review](regression.html). Change the maximum drop from **2 to 3 percentage points**. The decision changes even though the scores stay fixed. The threshold is a simulated product choice. A team should choose its tolerances before the evaluation and use fresh validation data.

## Reproduce the failure

Run from this directory with Python 3.9+ and Node 20+ for the UI tests. No packages, server or raw data are required.

```sh
python3 -B regression.py --limit 2
```

Expect JSON with `passed` false and **exit 1**. The neural network gets 578 of 705 right against 552 for the 67-feature centroid. Walking falls from 79 to 76 of 100. Getting out of bed falls from 76 to 75 of 101. Only walking exceeds two points.

```sh
python3 -B regression.py neural.json --limit 3
python3 -B -m unittest -v test_regression test_regression_demo
python3 -B regression_demo.py --check
```

The first command exits **0**. Total correct may stay flat or rise. Every activity must satisfy `100 * (old_hits - new_hits) <= limit * row_total`. This uses integer counts before rounding. The CLI accepts whole limits from 0 to 100 and exits **2** on invalid input. Try `python3 -B regression.py --limit -1`. The interactive page focuses on 0 through 5.

For another run, supply a JSON file with the seven unique activity names in `classes`, the total in `recordings` and square count matrices in `cadence.confusion` and `fp32.confusion`. Both axes follow the class order. Rows are actual actions. Each action needs the same positive number of examples under both models. Matching counts alone cannot establish that the clips were identical. Verify this upstream. The generator is specific to the published comparison. Run `python3 -B regression_demo.py` to regenerate the HTML.

## Why a net loss of three can hide 24 lost hits

For an activity with n clips, a old hits and b new hits, let x count old hits that turned into misses. The four possible outcomes have counts a − x, x, b − a + x and n − b − x. All must be nonnegative. Thus the tight interval is **max(0, a − b) through min(a, n − b)**. Every integer inside gives a feasible pairing. Sum the lower and upper endpoints separately because actual activity groups are disjoint.

| Possible walking outcomes | Both right | Lost | Recovered | Both wrong |
| --- | ---: | ---: | ---: | ---: |
| Smallest loss | 76 | 3 | 0 | 21 |
| Largest loss | 55 | 24 | 21 | 0 |

Either row yields the same 79 and 76. Across all seven activities the possible loss is **4 to 127**. These are logical bounds on the existing trials. They give no probability or forecast. The pairing slider only illustrates feasible cases and never changes the policy decision. Collect matched predictions to measure the actual count.

## Evidence and scope

AI-assisted implementation and tests. This review reuses the public [aggregate matrices](neural.json) from [16 held-out wearer folds](NEURAL.md). Source credit goes to Barbara Bruno, Fulvio Mastrogiovanni and Antonio Sgorbissa, [UCI dataset 283](https://archive.ics.uci.edu/dataset/283/dataset+for+adl+recognition+with+wrist+worn+accelerometer). See [MODEL.md](MODEL.md) for attribution and reuse notes. No raw recordings or identifiers are included. This work adds a review rule and simulated pairings. It does not retrain either model, measure on-device performance, validate clinical use or switch the deployed classifier.

## 中文上手

打开网页点“中文”。第一条滑杆从 2 调到 3，走路少认对 3 段，刚好达到允许的降幅。再调到 0，起床也会超限。第二条滑杆从 3 拖到 24，观察有多少段从错变对，抵消了从对变错的损失。两种模型各自的得分一直不变。数据来自公开评测，换版规则和配对是假设。AI 辅助制作，未执行真实上线。
