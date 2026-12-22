# Does the better wrist classifier depend on the activity mix?

[Open the offline chart](mix.html) · [Published matrices](neural.json) · [Experiment design](NEURAL.md) · [Source and license notes](MODEL.md)

A device team is comparing two models with the same 67 features. A network makes 26 more correct predictions across 705 held-out recordings. Would that advantage survive in a product where most clips are walking?

| True activity group | Clips | Cadence centroid correct | FP32 neural correct |
| --- | ---: | ---: | ---: |
| Walking | 100 | 79 | 76 |
| Six other actions | 605 | 473 | 502 |
| All observed clips | 705 | 552 | 578 |

The 705 clips come from the UCI wrist activity dataset (Bruno et al., 2012), with each of 16 participants held out in turn. The comparison is against the cadence centroid, not the smaller 60-feature model. Each clip receives one prediction. Accuracy weights clips equally.

## Reproduce

Use Python 3.9+ and Node 20+ in the repository directory. The page works offline without a server. No raw trials, weights or network access are required.

```sh
python3 -B -m unittest -v test_mix
python3 -B mix_demo.py --check
python3 -B mix_demo.py --walk 80
node --test test_mix.cjs
```

The check rebuilds the page in memory from mix.template and compares bytes. Omit the flag to regenerate. The Node tests exercise the shipped script with DOM stand-ins. To try a failure, run `python3 -B mix_demo.py --walk 101`. Expect exit 2 and no estimate. The Python tests also reject negative counts, inconsistent supports and missing classes.

## Reweighting

Let w be the fraction of clips **actually** showing walking. Keep the relative frequencies of all other actions and each class's conditional error rates fixed. Read the row totals and diagonal from both confusion matrices. The difference in expected accuracy, network minus centroid, equals

`(1 − w) × 29/605 − w × 3/100`

The exact tie is w = 580/943 (about 61.51%). The calculation uses rational arithmetic before display rounding. The observed button uses 100/705, distinct from the slider's 14% setting.

| Walking share | Estimated centroid | Estimated network | Difference in percentage points |
| --- | ---: | ---: | ---: |
| 61% | 78.68% | 78.72% | +0.04 |
| 62% | 78.69% | 78.65% | −0.04 |
| 80% | 78.84% | 77.40% | −1.44 |

The failure case is selecting the overall winner for an 80% walking scenario. The projected ranking reverses. Before a rollout, collect labeled clips from the intended setting and measure class-specific errors, hardware cost and uncertainty on independent users. Estimating the walking share from predicted labels alone would confound prevalence with classification errors.

AI-assisted analysis using existing public aggregates and hypothetical activity mixes. These are sensitivity calculations. No new model training, continuous-stream validation, significance test, clinical claim or device benchmark. The crossover depends on a sample with just 100 walking clips. It cannot justify automatic switching.

## 中文上手

打开页面，先点“原始测试”，看 705 段里两个模型各自的准确率。再点 80%，假设每 10 段里有 8 段走路，神经网络就从领先变成落后约 1.44 个百分点。61% 和 62% 两档差距非常小。要决定产品用哪个模型，还得在目标用户身上重新验证，不能照着交点切换。
