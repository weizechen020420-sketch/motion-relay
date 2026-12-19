"""Test two fixed activity representations under exact test-only axis rotations."""
import argparse
import json
import math
from pathlib import Path
from zipfile import BadZipFile

import features
import train

REPORT = Path(__file__).with_name("rotation.json")
# Signed, one-based source indices encode rows of a right-handed rotation matrix.
ROTATIONS = {
    "identity": (1, 2, 3),
    "x90": (1, -3, 2),
    "x180": (1, -2, -3),
    "y90": (3, 2, -1),
    "y180": (-1, 2, -3),
    "z90": (-2, 1, 3),
    "z180": (-1, -2, 3),
}


def rotate(rows, scenario):
    """Operate about the sensor midpoint of 31.5 with no rounding or clipping."""
    mapping = ROTATIONS[scenario]
    return [[r[k-1] if k > 0 else 63 - r[-k-1] for k in mapping] for r in rows]


def norm_features(rows):
    """Extract all five spans from validated codes. Sum integer squares first."""
    n = len(rows)
    values = [math.sqrt((2*x-63)**2 + (2*y-63)**2 + (2*z-63)**2) / 42
              for x, y, z in rows]
    spans = [(0, n)] + [(i*n // 4, (i+1)*n // 4) for i in range(4)]
    return [v for a, b in spans for v in features.stats(values, a, b)]


def fit_norm(training):
    """Fit one standardized centroid per class on the 15 magnitude statistics."""
    points = [v for _, _, _, v, _ in training]
    means = train.center(points)
    scales = []
    for column in zip(*points):
        mu = train.avg(column)
        sd = math.sqrt(train.avg([(v - mu)**2 for v in column]))
        scales.append(round(sd, 8) or 1.0)
    groups = [[] for _ in train.CLASSES]
    for y, _, _, x, _ in training:
        groups[y].append(train.standardize(x, means, scales))
    return dict(mean=means, scale=scales, centers=[train.prototypes(g, 1) for g in groups])


def describe(pairs):
    # Each row contains truth, participant, unrotated guess and current guess.
    result = train.summary([(y, p, new, 0) for y, p, _, new in pairs])
    correct = sum(y == new for y, _, _, new in pairs)
    changed = [(y, old, new) for y, _, old, new in pairs if old != new]
    corrected = sum(y == new for y, _, new in changed)
    regressed = sum(y == old for y, old, _ in changed)
    return dict(result, correct=correct, flips=len(changed), corrected=corrected,
                regressed=regressed, different_error=len(changed) - corrected - regressed)


def compare(trials):
    data = [(y, p, features.extract(rows), norm_features(rows), rows) for y, p, rows in trials]
    scenarios = {key: {"full": [], "norm": []} for key in ROTATIONS}
    for training, held in train.folds(data):
        full = train.fit([(y, p, x) for y, p, x, _, _ in training])
        norm = fit_norm(training)
        for y, p, x, v, rows in held:
            a = train.predict(full, x)[0]
            b = train.predict(norm, v)[0]
            for key, predictions in scenarios.items():
                if key == "identity":
                    new_a, new_b = a, b
                else:
                    changed = rotate(rows, key)
                    new_a = train.predict(full, features.extract(changed))[0]
                    vector = norm_features(changed)
                    if vector != v:
                        raise ValueError("Rotation altered the magnitude features")
                    new_b = train.predict(norm, vector)[0]
                predictions["full"].append((y, p, a, new_a))
                predictions["norm"].append((y, p, b, new_b))
    return {key: {name: describe(pairs) for name, pairs in groups.items()}
            for key, groups in scenarios.items()}


def run(path):
    trials, source = train.raw_trials(path)
    return dict(classes=train.CLASSES, recordings=len(trials), participants=len({p for _, p, _ in trials}),
                source=source, scenarios=compare(trials))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", required=True, type=Path, help="Original UCI #283 ZIP")
    parser.add_argument("--check", action="store_true", help="Compare with rotation.json")
    args = parser.parse_args()
    try:
        output = json.dumps(run(args.zip), indent=2, allow_nan=False) + "\n"
        if args.check and REPORT.read_bytes() != output.encode():
            raise ValueError("rotation.json differs from the rebuilt result")
        print(output, end="")
    except (BadZipFile, OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
