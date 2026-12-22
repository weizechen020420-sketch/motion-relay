"""AI-assisted offline rehearsal of a release interrupted during a shift change."""
import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

from release_check import check

ROOT = Path(__file__).resolve().parent
SHA = "a" * 40  # Synthetic ZIP comment only.


def manifest(files):
    return {name: hashlib.sha256(blob).hexdigest() for name, blob in files.items()}


def replay():
    # Three tiny snapshots of the same public review, independent of checkout size.
    data = {"neural.json": (ROOT / "neural.json").read_bytes()}
    code = {**data, **{name: (ROOT / name).read_bytes() for name in
                       ("train.py", "features.py", "regression.py")}}
    page = {**code, "regression.html": (ROOT / "regression.html").read_bytes()}
    plan = [manifest(stage) for stage in (data, code, page)]
    examples = [
        (data, SHA, 0), (code, SHA, 1), (page, SHA, 2),
        ({k: v for k, v in page.items() if k != "features.py"}, SHA, None),
        ({**page, "regression.py": page["regression.py"] + b"\n"}, SHA, None),
        ({**page, "notes.md": b"synthetic addition"}, SHA, None),
        (page, "b" * 40, None),
    ]
    results = []
    with TemporaryDirectory() as folder:
        archive = Path(folder) / "source.zip"
        for files, observed, expected in examples:
            with ZipFile(archive, "w", ZIP_DEFLATED) as z:
                z.comment = SHA.encode()
                for name, payload in files.items():
                    z.writestr("demo-main/" + name, payload)
            try:
                stage = check(archive, observed, plan)
            except ValueError:
                stage = None
            if stage != expected:
                raise RuntimeError("Unexpected release decision")
            results.append([len(files), stage])
    return results


def build():
    return (ROOT / "release.template").read_text(encoding="utf-8").replace(
        "@@CASES@@", json.dumps(replay()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    html = build().encode()
    output = ROOT / "release.html"
    if args.check:
        if html != output.read_bytes():
            raise SystemExit("Stale release.html")
        print("PASS | three release stages and four blocked snapshots")
    else:
        output.write_bytes(html)


if __name__ == "__main__":
    main()
