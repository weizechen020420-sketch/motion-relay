"""Train a small wrist-activity classifier and audit it on unseen participants."""
import argparse
import json
import math
import re
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from features import extract, NAMES

HERE = Path(__file__).resolve().parent
CLASSES = ["climb_stairs", "drink_glass", "getup_bed", "pour_water",
           "sitdown_chair", "standup_chair", "walk"]
THRESHOLD = 0.15
ARCHIVE = "5d020e0d1e1011d634f3b79db81e095915c9aee18f8fe116fe3ae203bb46dceb"
TRIAL = re.compile(
    r"HMP_Dataset/([A-Za-z_]+)/Accelerometer-(?:\d+-){6}([a-z_]+)-([fm]\d+)(?:_\d+)?\.txt"
)


def identity(path):
    """Read only the label and a grouping key. Ignore duplicate MODEL folders."""
    if not path.startswith("HMP_Dataset/") or "/Accelerometer-" not in path:
        return None
    if path.split("/")[1].endswith("_MODEL"):
        return None
    match = TRIAL.fullmatch(path)
    if not match or match[1].lower() != match[2]:
        raise ValueError("Inconsistent archive path or action label")
    return match[2], match[3]


def clean(rows):
    """Keep one copy of exact duplicates, discarding all ambiguous groups."""
    unique = {}
    counts = Counter()
    for label, person, samples in rows:
        packed = bytes(n for row in samples for n in row)
        key = sha256(packed).digest()
        if key not in unique:
            unique[key] = (label, person, samples)
        elif unique[key] and unique[key][:2] != (label, person):
            unique[key] = None
        counts[key] += 1
    kept = [row for row in unique.values() if row is not None]
    ambiguous = sum(counts[k] for k, row in unique.items() if row is None)
    return kept, {"ambiguous_removed": ambiguous,
                  "duplicates_removed": sum(counts.values()) - len(kept) - ambiguous}


def raw_trials(path):
    # Pin the public source before opening it. Do not extract or run ZIP contents.
    if path.stat().st_size > 4_000_000 or sha256(path.read_bytes()).hexdigest() != ARCHIVE:
        raise ValueError("Expected the UCI #283 archive identified in MODEL.md")
    with ZipFile(path) as bundle:
        names = sorted(bundle.namelist())
        files = [(n, tag) for n in names if (tag := identity(n))]
        support = Counter(label for _, (label, _) in files)
        if sorted(k for k, v in support.items() if v >= 100) != CLASSES:
            raise ValueError("Activity selection changed")
        samples = []
        for name, (label, person) in files:
            if label not in CLASSES:
                continue
            rows = [list(map(int, line.split())) for line in bundle.read(name).splitlines()
                    if line.strip()]
            if not rows or any(len(row) != 3 or min(row) < 0 or max(row) > 63 for row in rows):
                raise ValueError("Invalid accelerometer sample")
            samples.append((CLASSES.index(label), person, rows))
    kept, audit = clean(samples)
    audit.update(original_trials=sum(support.values()), selected=len(samples),
                 excluded_labels=len(support) - len(CLASSES), sha256=ARCHIVE)
    return kept, audit


def dataset(path):
    kept, audit = raw_trials(path)
    return [(y, p, extract(rows)) for y, p, rows in kept], audit


def avg(numbers):
    return math.fsum(numbers) / len(numbers)


def center(points):
    return [round(avg(col), 8) for col in zip(*points)]


def standardize(x, means, scales):
    if len(x) != len(means) or len(x) != len(scales) or not all(map(math.isfinite, x)):
        raise ValueError("Expected a finite vector with the fitted dimension")
    return [(a - m) / s for a, m, s in zip(x, means, scales)]


def prototypes(points, limit):
    """Seed near the mean, then use separated examples and six Lloyd updates."""
    if len(points) < 5:
        raise ValueError("A prototype needs at least five recordings")
    mean = center(points)
    if limit == 1:
        return [mean]
    seeds = [min(points, key=lambda x: math.dist(mean, x))]
    while len(seeds) < limit:
        far = sorted(points, key=lambda x: min(math.dist(x, s) for s in seeds))
        seeds.append(far[int(0.9 * (len(far) - 1))])
    for _ in range(6):
        buckets = [[] for _ in seeds]
        for x in points:
            k = min(range(len(seeds)), key=lambda j: math.dist(x, seeds[j]))
            buckets[k].append(x)
        # Fold small clusters back into the remaining groups before taking means.
        while min(map(len, buckets)) < 5:
            smallest = min(range(len(buckets)), key=lambda j: len(buckets[j]))
            small = buckets.pop(smallest)
            seeds.pop(smallest)
            for x in small:
                k = min(range(len(seeds)), key=lambda j: math.dist(x, seeds[j]))
                buckets[k].append(x)
        updated = list(map(center, buckets))
        if seeds == updated:
            break
        seeds = updated
    return seeds


def fit(data, limit=1):
    values = [v for _, _, v in data]
    if not values or any(len(v) != len(NAMES) or not all(map(math.isfinite, v)) for v in values):
        raise ValueError("Bad training features")
    mean = center(values)
    scales = []
    for col in zip(*values):
        mu = avg(col)
        sigma = math.sqrt(avg([(v - mu) ** 2 for v in col]))
        scales.append(round(sigma, 8) or 1.0)
    grouped = [[] for _ in CLASSES]
    for y, _, x in data:
        grouped[y].append(standardize(x, mean, scales))
    return dict(classes=CLASSES, mean=mean, scale=scales,
                centers=[prototypes(group, limit) for group in grouped], threshold=THRESHOLD)


def predict(model, x):
    z = standardize(x, model["mean"], model["scale"])
    scores = [min(math.fsum((a-b)**2 for a, b in zip(z, v)) for v in group)
              for group in model["centers"]]
    best, runner = sorted(range(len(scores)), key=scores.__getitem__)[:2]
    return best, 1 - scores[best] / scores[runner] if scores[runner] else 0.0


def folds(data):
    for person in sorted({r[1] for r in data}):
        train, test = [], []
        for row in data:
            (test if row[1] == person else train).append(row)
        if not train:
            raise ValueError("At least two people required")
        yield train, test


def summary(results):
    matrix = [[0] * len(CLASSES) for _ in CLASSES]
    by_person = defaultdict(list)
    for y, person, guess, _ in results:
        matrix[y][guess] += 1
        by_person[person].append(int(guess == y))
    f1 = []
    for k, row in enumerate(matrix):
        denominator = sum(row) + sum(r[k] for r in matrix)
        f1.append(2 * row[k] / denominator if denominator else 0)
    return dict(accuracy=round(sum(row[k] for k, row in enumerate(matrix)) / len(results), 6),
                subject_accuracy=round(avg([avg(scores) for scores in by_person.values()]), 6),
                macro_f1=round(avg(f1), 6), confusion=matrix)


def selective(results, threshold):
    accepted = [int(y == label) for y, _, label, margin in results if margin >= threshold]
    return dict(threshold=threshold, accepted=len(accepted),
                coverage=round(len(accepted) / len(results), 6),
                accuracy=round(avg(accepted), 6) if accepted else None)


def evaluate(data):
    base, single, multi = [], [], []
    for train, test in folds(data):
        counts = Counter(r[0] for r in train)
        majority = max(range(len(CLASSES)), key=counts.__getitem__)
        simple = fit(train, 1)
        model = fit(train, 3)
        for label, person, x in test:
            base.append((label, person, majority, 0))
            single.append((label, person, *predict(simple, x)))
            multi.append((label, person, *predict(model, x)))
    return dict(classes=CLASSES, recordings=len(data), participants=len({p for _, p, _ in data}),
                baseline=summary(base), multi=summary(multi), model=summary(single),
                selective=selective(single, THRESHOLD),
                margins=[selective(single, t) for t in (0, 0.05, 0.1, 0.15, 0.25, 0.4)])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--zip", required=True, type=Path, help="Original unchanged UCI #283 ZIP")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--out", type=Path, help="Create a new directory for both JSON files")
    args = p.parse_args()
    try:
        data, audit = dataset(args.zip)
        report = dict(evaluate(data), source=audit)
        files = {"metrics.json": report, "model.json": fit(data)}
        if args.out:
            args.out.mkdir(parents=True, exist_ok=False)
        for name, obj in files.items():
            encoded = (json.dumps(obj, indent=2, allow_nan=False) + "\n").encode()
            if args.out:
                (args.out / name).write_bytes(encoded)
            if args.check and (HERE / name).read_bytes() != encoded:
                raise ValueError(name + " differs from the rebuilt result")
        print(json.dumps(report, indent=2))
    except (BadZipFile, OSError, ValueError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
