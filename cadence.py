"""Compare one fixed autocorrelation feature block against the deployed design."""
import argparse
import json
import math
from collections import Counter
from pathlib import Path
from zipfile import BadZipFile

import train

LAGS = (8, 12, 16, 20, 24, 28, 32)
STAIRS, WALK = (train.CLASSES.index(name) for name in ("climb_stairs", "walk"))
REPORT = Path(__file__).with_name("cadence.json")


def rhythm(rows):
    """Compute seven normalized autocorrelations after train.extract validates rows."""
    magnitude = [math.sqrt(sum(((v - 31.5) / 21.0) ** 2 for v in row)) for row in rows]
    if len(magnitude) <= max(LAGS):
        raise ValueError("Too few samples for the largest lag")
    if max(magnitude) == min(magnitude):
        return [0.0] * len(LAGS)
    mean = train.avg(magnitude)
    x = [m - mean for m in magnitude]
    energy = math.fsum(v * v for v in x)
    return [math.fsum(x[t] * x[t-k] for t in range(k, len(x))) / energy for k in LAGS]


def augment(base, training):
    """Append the seven new coordinates without modifying the baseline fit."""
    points = [extra for _, _, _, extra in training]
    means = train.center(points)
    scales = []
    for col in zip(*points):
        mu = train.avg(col)
        sd = math.sqrt(train.avg([(v - mu) ** 2 for v in col]))
        scales.append(round(sd, 8) or 1.0)
    grouped = [[] for _ in train.CLASSES]
    for y, _, _, extra in training:
        grouped[y].append(train.standardize(extra, means, scales))
    centers = [[old[0] + train.center(group)] for old, group in zip(base["centers"], grouped)]
    return dict(base, mean=base["mean"] + means, scale=base["scale"] + scales, centers=centers)


def describe(results):
    scores = train.summary(results)
    matrix = scores["confusion"]
    hits, src, dst = max((n, i, j) for i, row in enumerate(matrix)
                         for j, n in enumerate(row) if i != j)
    largest = dict(actual=train.CLASSES[src], predicted=train.CLASSES[dst], count=hits)
    return dict(scores,
                stairs_as_walk=matrix[STAIRS][WALK], walk_as_stairs=matrix[WALK][STAIRS],
                pair_errors=matrix[STAIRS][WALK] + matrix[WALK][STAIRS],
                pair_correct=matrix[STAIRS][STAIRS] + matrix[WALK][WALK],
                largest_error=largest if hits else None)


def changes(pairs):
    counts = Counter()
    net = Counter()
    for y, person, a, b in pairs:
        net[person] += int(b == y) - int(a == y)
        if a == y:
            counts["both_correct" if b == y else "regressed"] += 1
        elif b == y:
            counts["corrected"] += 1
        else:
            counts["same_error" if a == b else "different_error"] += 1
    return dict(both_correct=counts["both_correct"], corrected=counts["corrected"],
                regressed=counts["regressed"], same_error=counts["same_error"],
                different_error=counts["different_error"],
                people_better=sum(n > 0 for n in net.values()),
                people_tied=sum(n == 0 for n in net.values()),
                people_worse=sum(n < 0 for n in net.values()))


def compare(data):
    a, b, pairs = [], [], []
    for training, held in train.folds(data):
        base = train.fit([(y, p, x) for y, p, x, _ in training])
        candidate = augment(base, training)
        for y, person, x, extra in held:
            a.append((y, person, *train.predict(base, x)))
            b.append((y, person, *train.predict(candidate, x + extra)))
            pairs.append((y, person, a[-1][2], b[-1][2]))
    return dict(classes=train.CLASSES, lags_samples=list(LAGS),
                recordings=len(data), participants=len({r[1] for r in data}),
                baseline=describe(a), augmented=describe(b), changes=changes(pairs),
                stairs_and_walk=changes([row for row in pairs if row[0] in (STAIRS, WALK)]))


def run(path):
    trials, source = train.raw_trials(path)
    data = [(y, person, train.extract(rows), rhythm(rows)) for y, person, rows in trials]
    return dict(compare(data), source=source)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", type=Path, required=True, help="Original UCI #283 ZIP")
    parser.add_argument("--check", action="store_true", help="Compare against cadence.json")
    args = parser.parse_args()
    try:
        encoded = json.dumps(run(args.zip), indent=2, allow_nan=False) + "\n"
        if args.check and REPORT.read_bytes() != encoded.encode():
            raise ValueError("cadence.json differs from the rebuilt result")
        print(encoded, end="")
    except (BadZipFile, OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
