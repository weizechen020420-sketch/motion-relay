# Does wrist rhythm help separate walking from climbing stairs?

## Design fixed before running the comparison

The 60-feature model confused these two actions 86 times. Two recordings may have similar means, variability and average movement between consecutive samples while differing in the timing of repeated movements. Test whether a small set of delayed correlations captures useful information.

* **A** uses the original 60 features and one center per action.
* **B** adds seven autocorrelations of the acceleration magnitude on the complete trial. At 32 Hz, lags of 8, 12, 16, 20, 24, 28 and 32 samples cover 0.25 to 1 second in equal steps of 0.125 seconds. No lag search, weighting or threshold tuning.
* **Primary comparison** counts direct mistakes in either direction between walking and climbing stairs. Check both directions separately and count correct predictions across these two actions as well. A mistake that moves to a third class is still a mistake.
* **Secondary comparisons** include pooled accuracy, equal-person accuracy, macro F1, corrections and regressions on exactly the same recordings. Evaluate all seven classes on all trials before any review filter. Keep both results regardless of direction.

For each sample, convert the three codes to g using the original sensor mapping. Let `x` be the vector magnitude minus the mean magnitude of that trial. At lag `k`, compute `sum(x[t] * x[t-k], t=k..n-1) / sum(x[t]^2, t=0..n-1)`. Use zero throughout for a flat signal. The full energy denominator keeps values bounded and reduces the influence of lags with little overlap. These values describe repetition without estimating steps per minute.

Both arms use precisely the same leave-one-person-out folds from [train.py](train.py). Within each fold, fit means, population standard deviations and action centers using training data alone. These parameters are independent by coordinate, so B appends a separately fitted block to A. Every standardized coordinate contributes equally to squared distance. The experiment leaves the shipped model unchanged.

## What changed

**The two target actions were confused 46 times, down from 86.** They accounted for 39 of the 53 extra correct predictions. The remaining 14 came from other classes.

| Held-out result | A · 60 features | B · 67 features |
| --- | ---: | ---: |
| Stairs classified as walking | 68 / 102 | 31 / 102 |
| Walking classified as stairs | 18 / 100 | 15 / 100 |
| Correct among both actions | 104 / 202 | 143 / 202 |
| Correct across all actions | 499 / 705 | 552 / 705 |
| Pooled accuracy | 70.78% | 78.30% |
| Accuracy with equal weight per person | 65.09% | 70.28% |
| Macro F1 | 0.7014 | 0.7825 |

The 40 fewer direct confusions translate to 39 extra correct results because the two target classes together gained one additional error to other classes. The biggest remaining error across all classes was pouring water classified as drinking, with 34 mistakes in 100 trials. That error also decreased from 38, but the larger improvement on stairs changed the ranking.

| Paired outcomes | All trials | Only stairs and walking |
| --- | ---: | ---: |
| Both correct | 479 | 88 |
| B corrected A | 73 | 55 |
| B introduced an error | 20 | 16 |
| Same wrong label | 124 | 39 |
| Different wrong labels | 9 | 4 |

Across the 16 people, nine improved, six tied and one lost accuracy. Just ten people contributed stairs or walking trials. On those actions, eight improved, one tied and one lost accuracy. The 705 recordings include repeated measurements of the same people, so interpreting them as 705 independent participants would overstate the evidence.

**Decision.** Keep B as a candidate. The original confusion matrix motivated the experiment, so even a fixed comparison on these folds is exploratory. Validate on new participants, test the review threshold again and measure the cost of seven additional passes before changing the device implementation. The [deployed model](model.json) and its [original evaluation](metrics.json) still use 60 features.

## Reproduce

Use Python 3.9+ and the original UCI dataset 283 ZIP described in [MODEL.md](MODEL.md). The test suite runs offline with synthetic examples and aggregate files. The second command recomputes both arms, checks [cadence.json](cadence.json) byte for byte and prints the report. Omitting `--check` prints the report without comparing it. Neither mode writes model parameters or trial-level outputs.

```sh
python3 -B -m unittest -v test_cadence
python3 -B cadence.py --zip /path/to/adl.zip --check
```

In the JSON, `baseline` represents the deployed design and `augmented` represents the candidate. Confusion matrices use actual actions in rows and predictions in columns in the listed class order.
