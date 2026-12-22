"""Compare advance planning with a perfect-information benchmark, offline."""
import argparse
import json
from pathlib import Path

from novelty import project
from range_plan import plan_range


def comparison(report, low, high, slots, wrong, false):
    fixed = plan_range(report, low, high, slots, wrong, false)
    by_mix = [project(report, n, slots, wrong, false)["minimum"]
              for n in range(low, high + 1)]
    adaptive = None if None in by_mix else max(by_mix)
    row = fixed["leanest"]
    return dict(mixes=len(by_mix), informed_minimum=adaptive,
                fixed_minimum=fixed["minimum"], shortfall=fixed["shortfall"],
                extra=None if row is None else fixed["minimum"] - adaptive,
                lightest_fixed=None if row is None else [row["rule"], row["threshold"]],
                fits=fixed["choice"] is not None)


def example(report):
    case = comparison(report, 100, 200, 558, 66, 30)
    if case != dict(mixes=101, informed_minimum=558, fixed_minimum=580,
                    shortfall=22, extra=22, lightest_fixed=["margin", .25], fits=False):
        raise ValueError("Review the advance planning example")
    return case


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--check", action="store_true")
    options.add_argument("--limits", nargs=5, type=int,
                         metavar=("LOW", "HIGH", "SLOTS", "WRONG", "FALSE"))
    args = parser.parse_args()
    data = json.loads(Path(__file__).with_name("open_set.json").read_text("utf-8"))
    if args.limits is None:
        example(data)
        print("PASS | 101 simulated mixes, 558 with foresight, 580 with a fixed rule")
        return 0
    try:
        result = comparison(data, *args.limits)
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
    return 0 if result["fits"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
