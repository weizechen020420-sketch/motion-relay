"""Generate the self-contained review planner and evaluate batch policies offline."""
import argparse
import json
from pathlib import Path
from string import Template

from capacity import plan

ROOT = Path(__file__).resolve().parent


def load():
    return json.loads((ROOT / "open_set.json").read_text(encoding="utf-8"))


def build(report):
    baseline = plan(report, 425, 66, 18)
    if (report["known"], report["unknown"]) != (705, 134) or baseline["choice"] != dict(
            rule="guarded", threshold=0.15, correct=330, wrong=66, false_accept=18, reviews=425):
        raise ValueError("Review the published demonstration before changing inputs")
    if (plan(report, 424, 66, 18)["shortfall"] != 1
            or plan(report, 839, 66, 3)["minimum"] is not None
            or plan(report, 425, 66, 21)["choice"]["correct"] != 339):
        raise ValueError("Unexpected policy boundary")
    template = Template((ROOT / "capacity.template").read_text(encoding="utf-8"))
    return template.substitute(rows=json.dumps(baseline["rows"], separators=(",", ":")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true")
    group.add_argument("--limits", type=int, nargs=3, metavar=("SLOTS", "WRONG", "FALSE"))
    args = parser.parse_args()
    try:
        report = load()
        if args.limits:
            result = plan(report, *args.limits)
            result.pop("rows")
            print(json.dumps(result, sort_keys=True))
            return int(result["choice"] is None)
        target = ROOT / "capacity.html"
        data = build(report).encode("utf-8")
        if args.check:
            if target.read_bytes() != data:
                raise ValueError("Stale capacity.html")
        else:
            target.write_bytes(data)
    except (ValueError, OSError) as exc:
        parser.exit(2, f"Cannot evaluate batch. {exc}\n")
    print("PASS | 424 slots falls short by one, 425 fits, false cap 3 remains infeasible")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
