"""Replay the same held-out decisions in 64 fixed orders on two simulated links."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import sys

import pipeline
import relay
import train


ARTIFACT = Path(__file__).with_name("sensitivity.json")
RUNS = 64
ORDER = "motion-relay-sensitivity-v1"
SCENARIOS = ("outage", "limited")


def permutation(size, run):
    """Run 1 preserves pipeline.held_out order. Other runs mix positions only."""
    if not 1 <= run <= RUNS:
        raise ValueError("Unknown run")
    if run == 1:
        return list(range(size))
    return sorted(range(size), key=lambda i: sha256(
        f"{ORDER}:{run}:{i}".encode("ascii")).digest())


def summarize(trials):
    """Paired count differences, always priority minus FIFO within each run."""
    summary = {}
    for key in trials[0]["fifo"]:
        values = [row["priority"][key] - row["fifo"][key] for row in trials]
        summary[key] = dict(min=min(values), median=median(values), max=max(values),
                            higher=sum(x > 0 for x in values), equal=values.count(0),
                            lower=sum(x < 0 for x in values))
    return summary


def experiment(results):
    cases = [dict(id=key, title=relay.LINKS[key].title, trials=[]) for key in SCENARIOS]
    for run in range(1, RUNS + 1):
        ordered = [results[i] for i in permutation(len(results), run)]
        for case in cases:
            case["trials"].append({policy: pipeline.replay(ordered, case["id"], policy)
                                   for policy in ("fifo", "priority")})
    for case in cases:
        case["delta"] = summarize(case["trials"])
    return cases


def build(path):
    data, audit = train.dataset(path)
    results = pipeline.held_out(data)
    return dict(schema=1, runs=RUNS, total=len(results), synthetic_link=True,
                source_sha256=audit["sha256"], first_order=pipeline.ORDER,
                order=ORDER, batch_size=pipeline.BATCH_SIZE,
                threshold=train.THRESHOLD, deadline_s=relay.DEADLINE,
                review_total=sum(label == "review" for label, _ in results),
                cases=experiment(results))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", required=True, type=Path, help="Original UCI #283 ZIP")
    parser.add_argument("--check", action="store_true", help="Compare with sensitivity.json")
    args = parser.parse_args(argv)
    try:
        report = build(args.zip)
        payload = (json.dumps(report, separators=(",", ":"), allow_nan=False) + "\n").encode()
        if args.check:
            if ARTIFACT.read_bytes() != payload:
                raise ValueError("sensitivity.json differs from the rebuilt result")
            print(f"PASS | {RUNS} orders of {report['total']} held-out decisions, "
                  f"{len(SCENARIOS)} synthetic links and 2 policies")
        else:
            sys.stdout.buffer.write(payload)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
