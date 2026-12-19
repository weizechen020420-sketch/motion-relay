# What if the wearer does something the model has never learned?

A large separation between the two nearest actions can still produce the wrong answer. Of **134 recordings from seven unfamiliar activities**, 21 received an automatic label at the original 0.15 margin. In eleven of those mistakes a person lying down was labeled as sitting down. [Inspect the thresholds](https://weizechen020420-sketch.github.io/motion-relay/shift.html).

## Preserve the original test

The seven training classes have at least 100 recordings each. This experiment retains the other seven activities as a separate challenge. Together the sets cover all 839 distinct recordings in the original non-model folders of [UCI dataset 283](MODEL.md#data-credit). The loader checks for exact duplicate signals and conflicting groups across both sets. These checks cannot detect similar but nonidentical trials.

The unfamiliar actions come from five of the same 16 participants. In each fold, remove all known recordings of one participant before fitting the feature scales and class centers. Then score both known and unfamiliar actions from the held-out person. The 134 challenge recordings never contribute to fitting. The model can only emit a known class or ask for review. Every automatic prediction on an unfamiliar action is therefore a false acceptance. A deferral carries no guarantee of successful later identification.

## Add a second check

The margin tests whether the nearest action is substantially closer than the runner-up. An alternative asks whether the sample is also close in absolute terms. In each training fold, take the squared distance of each training example to its own class center. Sort the pooled distances and take rank `ceil(0.95 × training size)`, counting from one. The guarded rule requires both an adequate margin and a nearest squared distance at or below this cutoff. It is an exploratory training heuristic. No new rule is active in the signal lab.

| Minimum margin | Correct known labels | Wrong known labels | Known reviews | Unfamiliar accepted / 134 | Unfamiliar accepted with guard | Correct known with guard |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 499 | 206 | 0 | 134 | 50 | 465 |
| 0.05 | 453 | 149 | 103 | 59 | 40 | 428 |
| 0.10 | 397 | 96 | 212 | 38 | 28 | 381 |
| 0.15 | 339 | 66 | 300 | 21 | 18 | 330 |
| 0.25 | 245 | 27 | 433 | 9 | 9 | 242 |
| 0.40 | 95 | 11 | 599 | 4 | 4 | 95 |

At 0.15 the added rule sends **three more unfamiliar actions and nine additional correct known decisions** for review. It removes none of the 66 incorrect known decisions. At 0.25 it removes no extra unfamiliar actions. Whether those tradeoffs are useful depends on the cost of a missed action and available review capacity.

## Where the false acceptances occur

| Unfamiliar action | Automatic / total at 0.15 | Assigned known label |
| --- | ---: | --- |
| Lie down | 14 / 28 | Sit down 11, get out of bed 3 |
| Use a telephone | 4 / 13 | Drink 4 |
| Comb hair | 1 / 31 | Get out of bed 1 |
| Descend stairs | 1 / 42 | Walk 1 |
| Eat soup | 1 / 3 | Drink 1 |
| Brush teeth | 0 / 12 | — |
| Eat meat | 0 / 5 | — |

These are pre-cut recordings from one dataset. The challenge is small and uneven. Its ratio of familiar to unfamiliar actions has no special meaning outside the archive. A field study would need an independent population, continuous acquisition and a workload estimate. In particular, a zero in a tiny row cannot establish reliability.

## Reproduce

Use the unchanged archive described in [MODEL.md](MODEL.md). The first command runs offline without the archive. The second checks the [aggregate report](open_set.json) byte for byte, including all six thresholds and both policies.

```sh
python3 -B -m unittest -v test_open_set
python3 -B open_set.py --zip /path/to/adl.zip --check
```
