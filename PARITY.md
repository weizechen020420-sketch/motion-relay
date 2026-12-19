# Do all three implementations make the same decision?

The same [model](model.json) processed all 705 retained recordings from UCI #283 through Python, C99 and JavaScript. On each trial we compared the winning class **before** the review rule, the review flag and the separation between the two nearest classes.

| Per-recording check | Passed |
| --- | ---: |
| All three winners agree, including reviewed trials | 705 / 705 |
| All three review flags agree | 705 / 705 |
| Largest margin minus smallest margin is at most `1e-10` | 705 / 705 |

All three paths accepted 492 trials and flagged 213 for review. For squared distances to the nearest and second-nearest distinct classes, the margin is `1 - first / second`, or zero when both distances are zero. A margin strictly below 0.15 triggers review. The numerical tolerance applies only to the spread in margins. Even a tiny difference that changes the decision fails the check. The browser's separate sensor-quality warnings are outside this test.

## Reproduce

Run from this directory with Python 3.9+, Node.js 18+ on `PATH` and a C99 compiler named `cc` supporting `-ffp-contract=off`. Supply the original [UCI #283 archive](MODEL.md) from outside the repository, replacing the example path as needed.

```sh
python3 -B parity.py --zip ../../study/adl.zip --check
```

[parity.py](parity.py) verifies the archive through [train.py](train.py), exports the model and compiles [edge.c](edge.c) in a temporary directory. Python reads the original rows. The C executable receives one trial per invocation, sequentially. A single Node process runs [edge.js](edge.js) on the same whitespace-separated trials from standard input. The test also checks sample counts, candidate names and threshold handling. No participant identifiers or labels are passed into the C or JavaScript implementation.

The default command without `--check` prints the aggregate and still fails on disagreements. With `--check`, it additionally compares the output with [parity.json](parity.json) byte for byte. The summary records the archive and model hashes, counts and tolerance. It omits raw trials, individual outputs and platform-dependent rounding noise.

## Scope

The shared model was fitted on these recordings. This check measures implementation agreement. For performance on participants excluded from training, see the [held-out evaluation](metrics.json). The check runs on a host computer and does not measure device resource use, browser rendering or clinical performance.
