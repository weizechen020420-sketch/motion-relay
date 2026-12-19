"""Probe unfamiliar actions with out-of-person predictions and a fixed distance gate."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
from zipfile import ZipFile, BadZipFile

import train

REPORT = Path(__file__).with_name("open_set.json")
MARGINS = (0, .05, .10, .15, .25, .40)
QUANTILE = .95


def dataset(path):
    # The existing loader validates the source fingerprint before any extraction.
    known, audit = train.raw_trials(path)
    other = []
    with ZipFile(path) as z:
        for name in sorted(z.namelist()):
            tag = train.identity(name)
            if not tag or tag[0] in train.CLASSES:
                continue
            rows = [list(map(int, l.split())) for l in z.read(name).splitlines() if l.strip()]
            other.append((*tag, rows))
    if len(other) + len(known) != audit["original_trials"]:
        raise ValueError("Incomplete or overlapping activity selection")
    kept, counts = train.clean(known + other)
    if len(kept) != len(known)+len(other) or any(counts.values()):
        raise ValueError("Shared or conflicting recordings across activity groups")
    def features(data):
        return [(y, p, train.extract(rows)) for y, p, rows in data]
    return features(known), features(other), audit["sha256"]


def distance(model, x, label):
    z = train.standardize(x, model["mean"], model["scale"])
    return min(math.fsum((a-b)**2 for a, b in zip(z, center))
               for center in model["centers"][label])


def radius(model, training):
    # Pool squared distances to the correct training center. No test scores.
    d = sorted(distance(model, x, y) for y, _, x in training)
    if not d:
        raise ValueError("Training fold is empty")
    return d[math.ceil(QUANTILE*len(d))-1]


def predictions(known, other):
    people = {person for _, person, _ in known}
    if any(person not in people or label in train.CLASSES for label, person, _ in other):
        raise ValueError("Unmatched participant or known activity in challenge set")
    results = []
    for training, test in train.folds(known):
        subject = test[0][1]
        model = train.fit(training)
        cutoff = radius(model, training)
        extra = [row for row in other if row[1] == subject]
        for y, _, x in test + extra:
            guess, margin = train.predict(model, x)
            results.append((y, guess, margin, distance(model, x, guess) <= cutoff))
    return results


def summarize(inputs, threshold, gated):
    known = Counter()
    other = Counter()
    for label, guess, margin, near in inputs:
        accept = margin >= threshold and (not gated or near)
        if isinstance(label, int):
            known["review" if not accept else "correct" if guess == label else "wrong"] += 1
        else:
            other["false_accept" if accept else "review"] += 1
    return dict(known={k:known[k] for k in ("correct","wrong","review")},
                unknown={k:other[k] for k in ("false_accept","review")})


def build(path):
    known, other, digest = dataset(path)
    results = predictions(known, other)
    points = [dict(threshold=t, margin=summarize(results,t,False),
                   guarded=summarize(results,t,True)) for t in MARGINS]
    activities = []
    for name in sorted({y for y, _, _ in other}):
        group = [row for row in results if row[0] == name]
        at_default = [r for r in group if r[2] >= train.THRESHOLD]
        votes = Counter(train.CLASSES[row[1]] for row in at_default)
        activities.append(dict(activity=name, count=len(group), false_accept=len(at_default),
                               guarded_false_accept=sum(r[3] for r in at_default),
                               labels=dict(sorted(votes.items()))))
    return dict(source_sha256=digest, known=len(known), unknown=len(other),
                participants=len({p for _,p,_ in known}),
                challenge_participants=len({p for _,p,_ in other}),
                train_quantile=QUANTILE, default_threshold=train.THRESHOLD,
                points=points, activities=activities)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--zip", type=Path, required=True)
    p.add_argument("--check", action="store_true")
    args=p.parse_args()
    try:
        report=build(args.zip)
        payload=(json.dumps(report, indent=2, allow_nan=False)+"\n").encode()
        if args.check:
            if REPORT.read_bytes() != payload:
                raise ValueError("Open-set results changed")
            print("PASS | held-out participants, unknown actions and distance gate")
        else:
            print(payload.decode(),end="")
    except (ValueError, OSError, BadZipFile) as error:
        p.error(str(error))


if __name__=="__main__":
    main()
