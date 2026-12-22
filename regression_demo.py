"""Build a portable activity-level release review from public aggregate counts."""
import argparse
import json
from pathlib import Path

from regression import evaluate

ROOT = Path(__file__).resolve().parent


def build():
    data = json.loads((ROOT / "neural.json").read_text(encoding="utf-8"))
    report = evaluate(data)
    if (report["total"], report["base"], report["new"], report["lo"], report["hi"]) != (
            705, 552, 578, 4, 127):
        raise ValueError("Recheck the example and its narrative against the new data")
    report["rows"].sort(key=lambda r: (r["new"] - r["base"]) / r["n"])
    template = (ROOT / "regression.template").read_text(encoding="utf-8")
    payload = json.dumps(report, separators=(",", ":"), sort_keys=True).replace("<", r"\u003c")
    return template.replace("@@DATA@@", payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output = ROOT / "regression.html"
    page = build().encode()
    if args.check:
        if output.read_bytes() != page:
            raise SystemExit("Stale page. Run python3 -B regression_demo.py")
        print("PASS | activity regression review")
    else:
        output.write_bytes(page)


if __name__ == "__main__":
    main()
