# What if the sensor axes change?

The original 60-feature classifier identified **499 of 705 actions** in the recorded frame. Changing the axes on held-out trials reduced that to **213–339** across six rotations. A separate classifier using only acceleration magnitude stayed at **473 correct** in all seven frames. It gave up 26 correct predictions in the original frame in exchange for exact stability under these transformations.

## What was measured

The UCI archive's manual describes a device attached to the right wrist. These are real recordings with **synthetic coordinate changes**. The same 705 trials appear in each scenario. We did not collect left-wrist data, remount a device or simulate loose straps, movement of the sensor relative to the wrist, drift or new measurement noise.

For each of 16 folds, train both nearest-centroid classifiers on the unmodified recordings from the other participants. Fit means, scales and class centers separately for each model. Hold these parameters fixed and score the held-out participant first in the original frame and then in six rotated frames. Every trial gets a label before the review filter. The original-frame 60-feature result matches [the baseline evaluation](metrics.json) in all pooled and per-person summary measures.

* **Full** uses the [60 original features](MODEL.md), including direction-sensitive XYZ statistics.
* **Magnitude** uses the same three statistics for acceleration magnitude over the full recording and each of its four quarters. These 15 values retain timing and intensity while discarding direction.

## Results by frame

Changes below compare each full-model prediction with its own original-frame prediction. A flip can correct an error, introduce an error or change one wrong prediction to another.

| Frame | Full correct / 705 | Full accuracy | All flips | Corrected | Introduced | Wrong to other wrong | Magnitude correct / 705 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Original | 499 | 70.78% | 0 | 0 | 0 | 0 | 473 |
| X +90° | 234 | 33.19% | 399 | 38 | 303 | 58 | 473 |
| X +180° | 229 | 32.48% | 389 | 27 | 297 | 65 | 473 |
| Y +90° | 281 | 39.86% | 341 | 24 | 242 | 75 | 473 |
| Y +180° | 213 | 30.21% | 447 | 37 | 323 | 87 | 473 |
| Z +90° | 339 | 48.09% | 349 | 69 | 229 | 51 | 473 |
| Z +180° | 300 | 42.55% | 375 | 66 | 265 | 44 | 473 |

The magnitude model had **zero label flips**, including on the 232 trials it got wrong. Its accuracy was 67.09% across trials and 56.54% with equal weight for each person. The full model's original-frame equal-person accuracy was 65.09%. For a device with a known mounting orientation, a useful next step is to check axis alignment at setup and compare it with a magnitude-only fallback on physically remounted devices. Neither model has been validated for changing wrists.

## Exact coordinate changes

Apply right-handed rotations to column vectors in a centered frame. Each output tuple gives the three rows of a signed permutation matrix in shorthand. For example, `(x, −z, y)` maps the positive Y axis to positive Z. Each matrix is orthogonal with determinant +1, preserving handedness.

| Axis | +90° | +180° |
| --- | --- | --- |
| X | (x, −z, y) | (x, −y, −z) |
| Y | (z, y, −x) | (−x, y, −z) |
| Z | (−y, x, z) | (−x, −y, z) |

For a sensor code `c` in 0–63, the centered acceleration is `(2c − 63) / 42` g. Negating that value maps the original integer code exactly to `63 − c`. Each rotation uses only permutations and these exact sign changes. The magnitude branch sums three squared integer numerators, takes one square root and divides by 42. This avoids floating-point differences due to reordering the additions. The experiment recomputes every transformed vector and checks equality with its unrotated counterpart before classification.

## Reproduce

Use Python 3.9+ and the unmodified UCI dataset 283 ZIP described in [MODEL.md](MODEL.md). The unit tests need only synthetic inputs and aggregate files. Run from this directory.

```sh
python3 -B -m unittest -v test_rotation
python3 -B rotation.py --zip /path/to/adl.zip --check
```

The second command checks [rotation.json](rotation.json) byte for byte and prints the report. Omit `--check` to print a fresh report directly. Each entry in `scenarios` contains `full` and `norm` with flip counts, pooled and equal-person accuracies, macro F1 and confusion matrices. Rows represent true actions and columns represent predictions in the listed class order. The deployed model remains unchanged.
