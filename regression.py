"""AI-assisted comparison of cadence and FP32 on the same recordings."""
import argparse
import json
from pathlib import Path

from train import CLASSES


def _counts(model):
    """Yield (actual count, correct count) for each activity."""
    matrix = model.get("confusion") if type(model) is dict else None
    if type(matrix) is not list or len(matrix) != len(CLASSES):
        raise ValueError("Expected one confusion row per activity")
    for i, row in enumerate(matrix):
        if (type(row) is not list or len(row) != len(CLASSES)
                or any(type(x) is not int or x < 0 for x in row)):
            raise ValueError("Expected one nonnegative integer per predicted activity")
        yield sum(row), row[i]


def evaluate(report, limit=2):
    """Require no overall loss and at most limit percentage points lost per class.

    The matrices do not identify individual trials. Bounds on formerly correct
    trials now missed are diagnostic only, assuming matching trial populations.
    """
    if type(limit) is not int or not 0 <= limit <= 100:
        raise ValueError("Use a whole percentage point limit from 0 through 100")
    if type(report) is not dict:
        raise ValueError("Expected a neural report")
    labels = report.get("classes")
    if (type(labels) is not list or len(labels) != len(CLASSES)
            or any(type(label) is not str for label in labels)
            or set(labels) != set(CLASSES)):
        raise ValueError("Expected the seven known activities exactly once")

    rows = []
    cadence = _counts(report.get("cadence"))
    fp32 = _counts(report.get("fp32"))
    for label, (n, base), (other, new) in zip(labels, cadence, fp32):
        if n == 0 or n != other:
            raise ValueError(f"Expected equal positive support for {label}")
        # The lost hits are the overlap of baseline hits and candidate misses.
        rows.append(dict(label=label, n=n, base=base, new=new,
                         lo=max(0, base - new), hi=min(base, n - new),
                         blocked=100 * (base - new) > limit * n))

    total = report.get("recordings")
    if type(total) is not int or total != sum(row["n"] for row in rows):
        raise ValueError("Recordings must match the matrix total")
    sums = {key: sum(row[key] for row in rows) for key in ("base", "new", "lo", "hi")}
    passed = sums["new"] >= sums["base"] and not any(row["blocked"] for row in rows)
    return dict(passed=passed, limit=limit, total=total, rows=rows, **sums)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("report", type=Path, nargs="?",
                        default=Path(__file__).with_name("neural.json"))
    parser.add_argument("--limit", type=int, default=2,
                        help="maximum per-activity recall drop in percentage points (default 2)")
    args = parser.parse_args(argv)
    try:
        result = evaluate(json.loads(args.report.read_text(encoding="utf-8")), args.limit)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
