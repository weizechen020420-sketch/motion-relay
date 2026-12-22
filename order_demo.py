"""Rebuild the relabelled stimulus and the offline paired review."""
import json
from pathlib import Path
import sys

from order_eval import compare
from triage_eval import load_batch

ROOT = Path(__file__).resolve().parent
ORDER = (8, 12, 1, 11, 4, 13, 9, 2, 14, 3, 6, 5, 7, 10)


def stimulus():
    lines = (ROOT / "triage_prompt.md").read_text(encoding="utf-8").splitlines()
    cases = dict(row.split(" ", 1) for row in lines[3:-1])
    mapping = {f"T{41 + i * 5 % 14}": f"T{n:02}" for i, n in enumerate(ORDER)}
    if set(cases) != set(mapping.values()) or len(lines) != len(mapping) + 4:
        raise ValueError("Review the triage cases before changing the prompt")
    rows = [alias + " " + cases[key] for alias, key in mapping.items()]
    return "\n".join(lines[:3] + rows + lines[-1:]) + "\n", mapping


def scenarios(mapping):
    gold, original, variant = [load_batch(ROOT / p) for p in
                               ("triage_gold.json", "triage_run.json", "order_run.json")]

    def paired(left, right):
        report = compare(gold, left, right, mapping)
        for row in report["rows"]:
            for label, batch, key in (("a", left, "id"), ("b", right, "alias"),
                                      ("reference", gold, "id")):
                answer = next(x for x in batch if x["id"] == row[key])
                row[label] = [answer["action"], *sorted(answer["evidence"])]
        return report

    def close_case(row):
        return dict(row, action="MATCH", evidence=["matched"]) if row["id"] == "T05" else row

    # Construct both negative controls from the reference, never edit either recording.
    wrong = [close_case(row) for row in gold]
    by_id = {row["id"]: row for row in wrong}
    relabelled = [dict(by_id[key], id=alias) for alias, key in mapping.items()]
    return {"observed": paired(original, variant),
            "flip": paired(gold, relabelled), "stable": paired(wrong, relabelled)}


def build():
    prompt, mapping = stimulus()
    template = (ROOT / "order.template").read_text(encoding="utf-8")
    data = json.dumps(scenarios(mapping), separators=(",", ":")).replace("<", r"\u003c")
    return {"order_prompt.md": prompt, "order_map.json": json.dumps(mapping, indent=2) + "\n",
            "order.html": template.replace("@@DATA@@", data)}


def main(argv):
    if argv not in ([], ["--check"]):
        raise SystemExit("Usage: order_demo.py [--check]")
    for name, content in build().items():
        path = ROOT / name
        if argv:
            if not path.is_file() or path.read_bytes() != content.encode():
                raise SystemExit("Stale file " + name)
        else:
            path.write_bytes(content.encode())
    print("PASS | paired triage replay and two injected controls")


if __name__ == "__main__":
    main(sys.argv[1:])
