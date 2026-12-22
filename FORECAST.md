# Budget reviews before a wearable batch arrives

[Open the interactive calculator](forecast.html). Save the HTML alone to use it offline. It embeds the 12 rows derived from the [aggregate report](open_set.json). It needs no account, network, model download or raw recordings.

## Reproduce the decision

Start with **22 short**. Keep 839 clips in total and 100 to 200 unfamiliar ones. Allow up to 66 expected errors on familiar clips and 30 expected false accepts on unfamiliar clips. Change the available reviews from 558 to 579 and then 580. The shortfall drops from 22 to 1 to 0. The cost of committing to a rule remains 22. Move the slider to inspect the requirement if the actual mix were known.

- **Exact fit** uses margin 0.25 as the lowest-demand eligible setting. For 200 unfamiliar clips the estimate is 433 × 639/705 + 125 × 200/134 ≈ 579.031. Allocate 580 reviews.
- **No eligible rule** changes the false accept cap to 18. For 603 unfamiliar clips, the lightest eligible setting requires 786 reviews. At 604 all settings exceed the cap. A full budget of 839 cannot fix that.
- **Known mix** uses the original 134 unfamiliar clips. Both planning modes need 425 reviews and the slider is locked.

## Check the calculation

With Python 3.9+ and Node 20+ in the project directory, run

```sh
python3 -B forecast_demo.py --check
python3 -B -m unittest -v test_forecast test_forecast_ui
python3 -B range_demo.py --limits 100 200 580 66 30
```

Rebuild with `python3 -B forecast_demo.py` after reviewing source changes. The JavaScript implementation enumerates each integer composition with a shared denominator of 705 × 134. The Python fixed-rule reference checks endpoints using exact fractions. The separate informed reference reselects the rule at each composition. Across all compositions it reports the highest of those minima. The teal curve is the latter pointwise demand. It never implies that the device can identify unknown actions in advance.

Each allowed policy must pass both expected error limits before rounding. Round up the peak review count only once. The dashboard always displays the rule needing the fewest reviews, even if extra capacity would allow a different rule with more correct automatic labels.

AI-assisted engineering demonstration. Public UCI Dataset 283 aggregate counts, hypothetical forecasts and budgets. Group rates are held constant. This is a scenario comparison with no prediction interval, not a guarantee of workload, accuracy or clinical suitability. Control tests use DOM stand-ins and do not verify visual layout.

## 中文上手

打开网页，点右上角“中文”。先点“差 22 个名额”，把可复核段数改成 579，再改成 580。前者还差一个，后者刚好够。点“加人也不够”，拖动滑块从 603 到 604，看为什么补足全部名额仍不能解决误收。绿线是每种构成分别选规则的结果，班前必须固定规则时要看上方第一列。每个名额只代表一段动作，不能直接换算成人数。

## Reproduce a handoff across shifts

Select **22 short**, then select the current code and copy it with the system Copy command. The receiving reviewer can use the same HTML offline. In **Exact fit**, paste the following code into the lower input and choose **Restore**.

```text
MR1-100-200-558-66-30-133-09
```

The budget returns to 558, the inspected count to 133 and the shortfall to 22. Paste the same code again and change 558 to 559 without updating the check digits. The preview clears and Restore is disabled. The current forecast stays unchanged. A valid code may also represent a scenario with no eligible policy.

The fields after MR1 are minimum and maximum unfamiliar clips, review budget, familiar error cap, false accept cap, inspected count and two check digits. The code stores no result, timestamp, device ID or language. The calculator recomputes the result locally in the recipient's language. It sends nothing. Anyone with the code can read its six numbers. Use only shareable inputs. The two check digits catch common transcription mistakes and cannot establish who sent the code. Different mistakes can produce the same check digits.

For this AI-assisted demonstration, MR1 uses the 12 fixed aggregate rows. The generator rejects changes to the reference counts until the version is reviewed. A new policy, change in rounding or new dataset needs its own version. To reproduce with Node and Python, run

```sh
python3 -B -m unittest test_forecast_code test_forecast_ui
python3 -B forecast_demo.py --check
```

**中文交接**　点“差 22 个名额”，选中交接码，使用系统复制。再点“刚好够用”，粘贴刚才的码，点“恢复并重算”。预算应回到 558，滑块回到 133，结果显示还差 22 个名额。把码里的 558 改成 559 再试，页面会保留原来的结果。交接码是明文，不能用于传递隐私或证明身份。

## Check whether a shift can really cover the workload

1. Select **22 short**. Scroll to **Shift handoff** and choose **Preview example · allow 70 errors**. This loads `MR1-100-200-558-70-30-133-59` into the preview only.
2. The other shift allows 70 expected errors on familiar clips instead of 66. Its forecast range and 558 review slots are unchanged. Its least demanding eligible setting uses a distance check and a 0.15 margin. It needs 454 slots. With the original limits the minimum is still 580 and the gap is still 22. The team has gained no capacity.
3. Select **Exact fit** with the preview open. The current plan now has 580 slots, but the incoming plan still has 558. The third line keeps the incoming range and budget and applies both current error limits. It still reports a gap of 22. **Clear preview** keeps your local settings. **Restore** applies all six incoming fields.
4. Select **No eligible rule** and paste `MR1-603-604-839-66-19-604-04`. The incoming plan needs 786 slots. The original false accept limit of 18 rules out every fixed policy, even with 839 slots. This outcome has no numeric shortfall.

The third line appears only when at least one error limit differs. If local inputs are incomplete, only the incoming calculation is available. Moving the slider changes the inspected mix without changing the fixed-rule requirement. These comparisons apply to simulated expected counts on a fixed set of settings. They cannot authorize a policy change.

Run the independent Python reference and the offline regression checks from the project folder.

```sh
python3 -B range_demo.py --limits 100 200 558 66 30
python3 -B range_demo.py --limits 100 200 558 70 30
python3 -B -m unittest test_forecast_ui test_forecast_code test_forecast
```

**中文上手**　点“中文”→“差 22 个名额”，下拉到“离线交接”，点“预览示例 · 允许错判 70 段”。对方把错判上限从 66 放宽到 70，558 个名额看起来就够了。看第三行，按本班标准重算仍然需要 580 个，还差 22 个。点“清空预览”可保留本班方案，点“恢复并重算”才会替换参数。这里只模拟公开数据下的复核量，不能用来决定临床工作标准。

## Find the largest forecast range a shift can cover

Select **22 short**. Under **How many unfamiliar clips can this budget cover?**, keep the lower bound at 100 and the limits at 66 and 30. The calculator varies the upper bound up to 839, even beyond the entered forecast. It leaves the forecast, slider and handoff code intact. The displayed threshold is for the widest feasible interval and may differ from the one picked for the current forecast.

| Preset | Review slots | Largest covered range | First interval that fails | Why |
| --- | ---: | --- | --- | --- |
| 22 short | 558 | 100–134 | 100–135 | Needs 559 reviews |
| Exact fit | 580 | 100–203 | 100–204 | Needs 581 reviews |
| No eligible rule | 839 | 603 only | 603–604 | No rule satisfies both error limits |

Expand **What if the exact count were known?** in the first example. With exactly 135 unfamiliar clips, a margin of 0.15 needs only 414 reviews. With anywhere from 100 to 135, that rule violates the familiar error limit at the lower end. A margin of 0.25 covers both error limits but needs 559 reviews. One extra slot covers this first failing interval, while the original 100–200 forecast still needs 580.

The search uses the following property. Extending a range retains all previously tested counts, so a rule already excluded cannot become eligible again. Binary search finds the last passing upper bound. Searching the cost at individual counts instead would miss this property. If even the lower bound fails, the calculator shows no coverage. If the entire interval through 839 fits, there is no next failure. A missing eligible rule cannot be remedied with additional review slots.

Reproduce the boundary with Python and Node from the project directory. The middle comparison is expected to exit with status 1 and print a shortfall of 1.

```sh
python3 -B range_demo.py --limits 100 134 558 66 30
python3 -B range_demo.py --limits 100 135 558 66 30 || test "$?" -eq 1
python3 -B range_demo.py --limits 135 135 558 66 30
python3 -B -m unittest test_forecast test_forecast_ui test_forecast_code
python3 -B forecast_demo.py --check
```

The independent test sweeps integer counts and discards failed rules. It also tests synthetic cases where individual counts can be covered but no common rule exists. This AI-assisted simulation uses public aggregate counts and fixed group rates. The interval describes expected review demand under those assumptions. It does not predict the mix, guarantee realized performance or justify narrowing a real forecast.

**中文上手**　打开网页，点“中文”和“差 22 个名额”。看“固定预算能覆盖多少陌生动作？”这一栏。558 个复核名额只能覆盖 100 到 134 段陌生动作。把范围扩到 135 段需要 559 个名额。点“如果事先知道准确段数呢？”看为什么确定恰好 135 段时只需要 414 个名额。再点“刚好够用”，名额增至 580，能覆盖到 203 段。点“加人也不够”，第 604 段触及错误限制，增加名额无效。这些是公开数据下的模拟结果，不能为了让预算看起来够用而缩小真实预测范围。
