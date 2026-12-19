# Can the model recognize someone it has never seen?

On a benchmark of seven wrist actions, a nearest-centroid model classified **499 of 705 complete recordings** correctly. Giving each participant equal weight lowers accuracy from **70.78% to 65.09%**. One participant contributed 245 trials and another just six. Both views matter when the next user is unknown.

## Reproduce the result

Use Python 3.9+ from this directory. The tests need only the standard library and the checked-in JSON. For the full run, download the original ZIP from [UCI dataset 283](https://archive.ics.uci.edu/dataset/283/dataset+for+adl+recognition+with+wrist+worn+accelerometer) and keep it outside the repository. Replace the example path below.

```sh
python3 -B -m unittest -v test_train
python3 -B train.py --zip /path/to/adl.zip --check
python3 -B train.py --zip /path/to/adl.zip --out ../new-run
```

The second command fits every fold, then refits on all 705 trials. It compares both JSON files byte for byte. The third writes a fresh pair to a new directory and refuses to overwrite an existing one. Without either option, the script prints only aggregate metrics.

Source SHA-256 `5d020e0d1e1011d634f3b79db81e095915c9aee18f8fe116fe3ae203bb46dceb`. If UCI repackages the data, inspect the changes before updating the digest.

## What counts as a trial

1. Read the original accelerometer text recordings directly from the ZIP. Exclude the `_MODEL` directories, verify the activity label against its parent folder and ignore auxiliary scripts. This yields 839 recordings across 14 actions.
2. Keep all actions with at least 100 recordings. This design choice gives seven fairly balanced classes. Each pre-segmented action gets one vote regardless of length.
3. Strip trailing numeric session suffixes from the participant key. Hash each sequence of unsigned XYZ triples after parsing the numbers. Keep one copy per exact match and discard every copy if labels or people disagree. Both removal counts were zero among the 705 selected recordings. This check cannot detect near-duplicates.
4. Hold out one participant at a time across 16 folds. Fit the scaler, centroids and majority baseline on each training portion. Class and participant identifiers stay outside the feature vector. Each recording appears in a test portion exactly once.

## From sensor codes to a decision

[features.py](features.py) takes one action at 32 Hz. It accepts 64–16,384 three-axis samples and converts each 6-bit code to g using `(code - 31.5) / 21`. For each of X, Y, Z and vector magnitude, compute mean, population standard deviation and mean absolute change between adjacent samples. Repeat over the full action and each of four consecutive quarters for 60 numbers. Quarter boundaries use the floor of `i * length / 4`. No difference straddles a quarter boundary within those quarter statistics.

For each feature, subtract the training mean and divide by its population standard deviation. Round both parameters to eight decimal places before transforming points. A scale that rounds to zero becomes one. Average the transformed vectors within each class and round each coordinate to eight decimal places. [model.json](model.json) stores the full-data fit for deployment. Each class has a list containing one center. The classifier evaluates 420 squared differences per action.

Take the minimum squared Euclidean distance for each class, then the two closest **distinct classes**. Ties favor the earlier class in the JSON. The margin is `1 - best / second`, or zero when the second distance is zero. Send decisions with a margin below 0.15 for review. The margin measures relative separation and has no probability calibration.

## Why ship one center per action?

| Method | Trial accuracy | Equal-person accuracy | Macro F1 |
| --- | ---: | ---: | ---: |
| Training-fold majority | 4.40% | 2.35% | 0.0272 |
| Up to three centers per action | 67.94% | 60.41% | 0.6773 |
| One center per action | 70.78% | 65.09% | 0.7014 |

The multi-center experiment used deterministic seeds, up to six nearest-center updates and a minimum cluster size of five. The simpler model scored higher on all three measures. We selected it after comparing these same folds, so the estimates are exploratory. A separate cohort would give a stronger check.

The majority baseline gets only 31 trials right. With near-equal totals, withholding a person can leave the training majority concentrated in activities that person rarely performed. Uniform random guessing has an expected accuracy of 14.29%. The majority comparison alone would exaggerate the apparent gain.

[metrics.json](metrics.json) contains all confusion matrices with true actions in rows and predictions in columns. Trial accuracy pools the diagonal. Equal-person accuracy averages the 16 individual accuracies. Macro F1 averages the seven class F1 scores computed from the pooled matrix.

| True action | Correct / total | Most frequent error | Count |
| --- | ---: | --- | ---: |
| Climb stairs | 31 / 102 | Walk | 68 |
| Drink from glass | 86 / 100 | Pour water | 14 |
| Get up from bed | 76 / 101 | Stand from chair | 22 |
| Pour water | 62 / 100 | Drink from glass | 38 |
| Sit down | 91 / 100 | Drink from glass | 4 |
| Stand from chair | 80 / 102 | Get up from bed | 15 |
| Walk | 73 / 100 | Climb stairs | 18 |

**Stairs are the main failure.** Walking and climbing stairs account for 86 of 206 errors between them. A [cadence experiment](CADENCE.md) tests a candidate on these same participants. An independent cohort remains necessary.

## What review costs

| Minimum margin | Accepted / 705 | Coverage | Accuracy among accepted |
| ---: | ---: | ---: | ---: |
| 0 | 705 | 100.00% | 70.78% |
| 0.10 | 493 | 69.93% | 80.53% |
| 0.15 | 405 | 57.45% | 83.70% |
| 0.25 | 272 | 38.58% | 90.07% |

At 0.15, **300 actions need review and 66 accepted predictions are wrong**. Raising the threshold to 0.40 still leaves errors and cuts coverage to 15.04%. These are illustrative operating points. The seven known classes, pre-cut action boundaries and fixed sensor setup limit generalization. Unrelated actions can still receive a large margin. Continuous recognition, device changes and real-world review capacity remain untested.

## Data credit

Barbara Bruno, Fulvio Mastrogiovanni and Antonio Sgorbissa, *Dataset for ADL Recognition with Wrist-worn Accelerometer*, UCI Machine Learning Repository, dataset 283. The UCI listing identifies [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The archive's older README requests separate arrangements for redistribution or commercial applications. Consult both sources before reusing the recordings. This experiment publishes aggregate parameters and evaluation counts only. It omits raw recordings, individual features, recording names and participant identifiers.
