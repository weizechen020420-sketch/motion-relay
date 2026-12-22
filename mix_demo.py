"""Generate an offline what-if chart from the published aggregate matrices."""
import argparse
from fractions import Fraction
import json
from pathlib import Path
from string import Template

from mix import evaluate

ROOT = Path(__file__).resolve().parent


def point(result):
    return [round(100 * float(result[key]), 8) for key in ("cadence", "fp32", "delta")]


def build():
    report = json.loads((ROOT / "neural.json").read_text(encoding="utf-8"))
    actual = evaluate(report)
    grid = [evaluate(report, w) for w in range(101)]
    # Keep the published narrative tied to this specific experiment.
    if (actual["cadence"] != Fraction(552, 705) or actual["fp32"] != Fraction(578, 705)
            or grid[100]["cadence"] != Fraction(79, 100)
            or grid[100]["fp32"] != Fraction(76, 100)
            or actual["crossing"] != Fraction(580, 943)
            or actual["weights"][report["classes"].index("walk")] != Fraction(100, 705)):
        raise ValueError("Review the experiment before changing the story")
    if not grid[61]["delta"] > 0 > grid[62]["delta"]:
        raise ValueError("Unexpected comparison at the crossing")
    template = Template((ROOT / "mix.template").read_text(encoding="utf-8"))
    points = [point(item) for item in grid]
    return template.substitute(
        grid=json.dumps(points, separators=(",", ":")),
        observed=json.dumps(point(actual)), tie=f'{float(actual["crossing"])*100:.2f}',
        cut=f'{48+500*float(actual["crossing"]):.3f}',
        first=f'{128-20*points[0][2]:.3f}', last=f'{128-20*points[-1][2]:.3f}',
        initial=f'{128-20*points[80][2]:.3f}',
        net=f'{points[80][1]:.2f}', base=f'{points[80][0]:.2f}', diff=f'{points[80][2]:+.2f}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--walk", type=int, choices=range(101), metavar="0..100")
    args = parser.parse_args()
    if args.walk is not None:
        report = json.loads((ROOT / "neural.json").read_text(encoding="utf-8"))
        base, net, delta = point(evaluate(report, args.walk))
        print(json.dumps(dict(walk_pct=args.walk, cadence_pct=base, fp32_pct=net, delta_pp=delta)))
        return
    path = ROOT / "mix.html"
    data = build().encode("utf-8")
    if args.check:
        if path.read_bytes() != data:
            raise SystemExit("Regenerate mix.html and review the differences")
    else:
        path.write_bytes(data)
    print("PASS | empirical +26 correct, estimated ranking reverses between 61% and 62% walking")


if __name__ == "__main__":
    main()
