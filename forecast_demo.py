"""Build the standalone forecast calculator from public aggregate counts."""
import argparse
import hashlib
import json
from pathlib import Path

from capacity import _rows
from range_demo import example

ROOT = Path(__file__).resolve().parent


def build():
    report = json.loads((ROOT / "open_set.json").read_text(encoding="utf-8"))
    canonical = json.dumps(list(_rows(report)), sort_keys=True, separators=(",", ":"))
    if hashlib.sha256(canonical.encode()).hexdigest() != "08791e4b4b3e365bb6b081561333a8a308fa42fce24e4411499ec311c9081ed4":
        raise ValueError("Changed MR1 counts require a new handoff version")
    if (report["known"], report["unknown"]) != (705, 134):
        raise ValueError("Review reference group sizes")
    example(report)
    rows = json.dumps(list(_rows(report)), separators=(",", ":"))
    engine = (ROOT / "forecast.js").read_text(encoding="utf-8")
    codec = (ROOT / "forecast_code.js").read_text(encoding="utf-8")
    template = (ROOT / "forecast.template").read_text(encoding="utf-8")
    if any("</script" in text.lower() for text in (engine, rows, codec)):
        raise ValueError("Unexpected script boundary")
    return template.replace("@@ENGINE@@", engine).replace("@@ROWS@@", rows).replace("@@CODEC@@", codec)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output = ROOT / "forecast.html"
    data = build().encode()
    if args.check:
        if output.read_bytes() != data:
            raise SystemExit("Stale forecast.html")
    else:
        output.write_bytes(data)
    print("PASS | offline forecast, 12 policies and 2 reference groups")
