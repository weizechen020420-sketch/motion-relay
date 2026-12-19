# A small neural network for the same seven activities

## Design fixed before training

Take the same 67 inputs from [the cadence experiment](CADENCE.md). Hold out one participant at a time. Assess all seven actions on the same 705 trials, with every trial receiving a prediction. The questions are whether a nonlinear classifier improves on the 67-feature centroid and how often compressing its weights changes a decision.

* Fit the mean and population standard deviation of each feature on the training portion only, using one for a zero scale. Standardize the held-out data using those parameters.
* Use 67 inputs, one hidden layer with 16 rectified linear units (ReLU) and seven output scores. For each fold, restart the NumPy generator at seed 20261220. Initialize weights from a zero-mean normal distribution with variance 2 / fan-in. Initialize biases at zero.
* Train with single-precision arrays, full-batch cross-entropy gradients and Adam for exactly 100 updates. Use a learning rate of 0.01, moment decay factors of 0.9 and 0.999 and epsilon of 1e-8. All trials have equal loss weight. No early stopping, hyperparameter search or adaptation to held-out results.
* After training each fold, quantize the two weight matrices once using symmetric signed 8-bit values per output channel. Retain float32 biases, activation values and normalization parameters. Reconstruct weights in float32 for the forward pass. Record every change of predicted class, including changes from one wrong answer to another.

The design follows earlier experiments on these participants. Its performance is exploratory. The deployed classifier is unchanged.

## Results

The network correctly classified **578 of 705 held-out trials**, 26 more than the centroid with the same inputs. Giving each participant equal weight lowered neural accuracy to 78.01%. We observed **zero label changes** after quantizing the weights. This checks the winning class on these trials only. Scores may change, and future decisions can still flip.

| Model | Correct | Accuracy | Equal-person accuracy | Macro F1 |
| --- | ---: | ---: | ---: | ---: |
| 67-feature centroid | 552 | 78.30% | 70.28% | 0.7825 |
| Float32 network | 578 | 81.99% | 78.01% | 0.8204 |
| INT8 weights, float32 computation | 578 | 81.99% | 78.01% | 0.8204 |

**The overall gain conceals a tradeoff.** Pouring water classified as drinking fell from 34 to 13 errors. Direct confusions between climbing stairs and walking went from 46 to 51. Walking mistaken for stairs rose from 15 to 21 cases, while stairs mistaken for walking fell from 31 to 30. The full [report](neural.json) includes all three confusion matrices with true actions in rows and predicted actions in columns. The centroid results come from [cadence.json](cadence.json).

## Weight compression

For every output column, divide its largest absolute weight by 127 to get a float32 scale. Use one for an all-zero column. Divide weights by their scale, round to the nearest integer with ties to even and clip to the symmetric range from −127 to 127. The experiment packs these values into signed 8-bit arrays. Multiplying each column by its scale reconstructs the float32 matrix used for inference.

| Static array payload for one fit | Float32 bytes | Weight-only INT8 bytes |
| --- | ---: | ---: |
| 1,184 weights | 4,736 | 1,184 |
| 23 biases | 92 | 92 |
| 67 feature means and 67 scales | 536 | 536 |
| 23 output-channel scales | 0 | 92 |
| **Total** | **5,364** | **1,904** |

The packed representation saves **3,460 bytes (64.50%)**. The script checks array byte counts during every fold. These totals cover static numeric payloads only. Runtime memory includes activations, reconstruction buffers and object overhead. There are no measurements of on-device speed, power or peak memory. No weights from this experiment are shipped.

## Reproduce and review

The offline tests use only the Python standard library. They verify the published counts, pooled metrics, parameter budget and decision-change accounting. Reconstructing participant-weighted accuracy and individual prediction changes requires the original trials. See [MODEL.md](MODEL.md) for the UCI source, attribution, checksum and participant grouping.

```sh
python3 -B -m unittest -v test_neural
```

For optional training, the reference run used Python 3.12.16 and NumPy 2.3.5 on Apple silicon. In an environment with this NumPy version, run the following from this directory. The script sets common BLAS thread limits to one before importing NumPy. It reads the original archive locally and writes aggregate JSON to standard output.

```sh
python3 -B cadence.py --zip /path/to/adl.zip --check
python3 -B neural.py --zip /path/to/adl.zip --check
```

The first command independently verifies the centroid reference. The second trains 16 networks and checks [neural.json](neural.json) byte for byte. Omit `--check` to print a fresh report without the comparison. Floating-point libraries can differ across machines. A mismatch merits checking the environment and class counts.

Only one seed and one architecture were evaluated here. Before a deployment decision, test generalization to new participants, repeat across seeds and evaluate the costs on a target device. The centroid's review margin has no direct interpretation for these neural scores.
