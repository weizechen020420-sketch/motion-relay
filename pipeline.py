"""Replay held-out activity predictions under synthetic link conditions."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

import relay
import train


ARTIFACT = Path(__file__).with_name("pipeline.json")
BATCH_SIZE = 72
ORDER = "motion-relay-v1"


def decision(y, guess, margin):
    """The wire carries a label only. The evaluator retains the outcome locally."""
    if margin < train.THRESHOLD:
        return "review", "review_on_time"
    return train.CLASSES[guess], "correct_on_time" if guess == y else "wrong_on_time"


def held_out(data):
    """Fit on other participants and mix results independently of label and score."""
    results = []
    for training, test in train.folds(data):
        model = train.fit(training, limit=1)
        for y, _, x in test:
            results.append(decision(y, *train.predict(model, x)))
    if not results or len(results) != len(data):
        raise ValueError("Expected one held-out decision for every recording")

    def key(i):
        return sha256(f"{ORDER}:{i}".encode("ascii")).digest()

    return [results[i] for i in sorted(range(len(results)), key=key)]


def replay(results, scenario, policy):
    """Reset the link and the virtual clock at each batch boundary."""
    counts = dict(correct_on_time=0, wrong_on_time=0, review_on_time=0,
                  late=0, missing=0, duplicates=0)
    for start in range(0, len(results), BATCH_SIZE):
        batch = results[start:start + BATCH_SIZE]
        run = relay.simulate([label for label, _ in batch], scenario, policy,
                             session=f"batch_{start // BATCH_SIZE}")
        counts["duplicates"] += run["duplicates"]
        counts["late"] += run["late"]
        counts["missing"] += run["missing"]
        for event in run["events"]:
            if event["status"] == "on_time":
                _, category = batch[event["seq"] - 1]
                counts[category] += 1
    if sum(counts.values()) - counts["duplicates"] != len(results):
        raise ValueError("Delivery outcomes do not cover every recording exactly once")
    return counts


def build(path):
    data, audit = train.dataset(path)
    results = held_out(data)
    cases = [dict(id=name, title=link.title,
                  fifo=replay(results, name, "fifo"),
                  priority=replay(results, name, "priority"))
             for name, link in relay.LINKS.items()]
    return dict(schema=1, source_sha256=audit["sha256"], synthetic_link=True,
                order=ORDER, total=len(results), participants=len({p for _, p, _ in data}),
                batch_size=BATCH_SIZE, batches=(len(results) - 1) // BATCH_SIZE + 1,
                last_batch=(len(results) - 1) % BATCH_SIZE + 1,
                threshold=train.THRESHOLD, deadline_s=relay.DEADLINE,
                review_total=sum(label == "review" for label, _ in results), cases=cases)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", required=True, type=Path, help="Original UCI #283 ZIP")
    parser.add_argument("--check", action="store_true", help="Compare with pipeline.json")
    args = parser.parse_args(argv)
    try:
        report = build(args.zip)
        payload = (json.dumps(report, indent=2, allow_nan=False) + "\n").encode("utf8")
        if args.check:
            if ARTIFACT.read_bytes() != payload:
                raise ValueError("pipeline.json differs from the rebuilt result")
            print(f"PASS | {report['total']} held-out predictions across "
                  f"{report['batches']} batches and {len(report['cases'])} simulated links")
        else:
            sys.stdout.buffer.write(payload)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
