"""Check three inference paths on every retained UCI #283 recording."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import tempfile

import export_c
from features import extract
from train import CLASSES, predict, raw_trials

HERE = Path(__file__).resolve().parent
TOLERANCE = 1e-10

# One Node process, one batch of canonical ASCII trials. No metadata goes to JS.
JS = """
const fs = require('node:fs');
const edge = require('./edge.js');
const {model, trials} = JSON.parse(fs.readFileSync(0, 'utf8'));
const results = trials.map(text => {
  const rows = edge.parse(text);
  const {index, label, margin, review} = edge.predict(model, rows);
  return {samples: rows.length, winner: index, candidate: label, margin, review};
});
process.stdout.write(JSON.stringify(results));
"""


def compile_edge(folder, model):
    (folder / "model.h").write_text(export_c.header(model), encoding="ascii")
    binary = folder / "edge"
    subprocess.run(["cc", "-std=c99", "-O2", "-ffp-contract=off", "-Wall", "-Wextra",
                    "-pedantic", "-I", folder, HERE / "edge.c", "-lm", "-o", binary],
                   check=True, timeout=60)
    return binary


def run(command, data, timeout):
    output = subprocess.run(command, cwd=HERE, input=data.encode("ascii"),
                            stdout=subprocess.PIPE, check=True, timeout=timeout)
    return json.loads(output.stdout)


def validate(result, n, threshold):
    idx, margin = result["winner"], result["margin"]
    if (result["samples"] != n or type(idx) is not int or not 0 <= idx < len(CLASSES)
            or result["candidate"] != CLASSES[idx]
            or type(margin) not in (float, int) or not 0 <= margin <= 1
            or result["review"] is not (margin < threshold)):
        raise ValueError("Invalid inference output")


def compare(archive):
    raw = (HERE / "model.json").read_bytes()
    model = json.loads(raw, object_pairs_hook=export_c.unique)
    kept, audit = raw_trials(archive)
    if len(kept) != 705 or model["classes"] != CLASSES:
        raise ValueError("Unexpected trial count or class order")
    trials = ["".join("%d %d %d\n" % tuple(row) for row in rows) for _, _, rows in kept]
    threshold = model["threshold"]
    reviews = winners_ok = decisions_ok = margins_ok = 0
    with tempfile.TemporaryDirectory() as tmp:
        binary = compile_edge(Path(tmp), model)
        js = run(["node", "-e", JS], json.dumps({"model": model, "trials": trials}), 60)
        if len(js) != len(kept):
            raise ValueError("Missing or extra JS predictions")
        for (_, _, rows), text, browser in zip(kept, trials, js):
            winner, margin = predict(model, extract(rows))
            if not 0 <= margin <= 1:
                raise ValueError("Invalid Python margin")
            review = margin < threshold
            c = run([binary], text, 10)
            for result in (c, browser):
                validate(result, len(rows), threshold)
            if c["label"] != ("review" if c["review"] else c["candidate"]):
                raise ValueError("Inconsistent C output label")
            reviews += review
            winners_ok += c["winner"] == browser["winner"] == winner
            decisions_ok += c["review"] == browser["review"] == review
            margins = [margin, c["margin"], browser["margin"]]
            margins_ok += max(margins) - min(margins) <= TOLERANCE

    return dict(archive_sha256=audit["sha256"], model_sha256=sha256(raw).hexdigest(),
                runtimes=["Python", "C99", "JavaScript"], recordings=len(kept),
                threshold=threshold, python_review=reviews, python_accept=len(kept) - reviews,
                margin_absolute_tolerance=TOLERANCE, winner_matches=winners_ok,
                review_matches=decisions_ok, margins_within_tolerance=margins_ok)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", type=Path, required=True, help="Original UCI #283 ZIP")
    parser.add_argument("--check", action="store_true", help="Also check parity.json byte for byte")
    args = parser.parse_args()
    try:
        report = compare(args.zip)
        summary = json.dumps(report, indent=2, allow_nan=False)
        print(summary)
        for field in ("winner_matches", "review_matches", "margins_within_tolerance"):
            if report[field] != report["recordings"]:
                raise ValueError("Inference disagreement in " + field)
        if args.check and (HERE / "parity.json").read_bytes() != (summary + "\n").encode("ascii"):
            raise ValueError("Summary differs from parity.json")
    except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
