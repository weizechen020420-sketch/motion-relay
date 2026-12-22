"""Check release decisions against synthetic GitHub-style source ZIPs."""
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import warnings
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from release_check import check


ROOT = "example-main/"
COMMIT = "0123456789abcdef" * 2 + "01234567"
WORKFLOW = ".github/workflows/test.yml"
UNKNOWN = "unplanned-private-name.txt"
PAYLOAD = b"private-content-marker"
BASE = {WORKFLOW: b"name: test\n", "app.py": b"v1\n", "data.bin": b"\xff\x00"}
MIDDLE = {**BASE, "app.py": b"v2\n"}
FINAL = {**MIDDLE, "README.md": b"v2\r\n"}


def manifest(files):
    return {name: sha256(data).hexdigest() for name, data in files.items()}


class ReleaseCheckTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.archive = Path(temp.name) / "source.zip"
        self.plan = Path(temp.name) / "plan.json"
        self.stages = [manifest(files) for files in (BASE, MIDDLE, FINAL)]
        self.plan.write_text(json.dumps(self.stages), encoding="utf-8")

    def write_zip(self, files=BASE, *, extra=(), comment=COMMIT.encode()):
        with ZipFile(self.archive, "w", compression=ZIP_DEFLATED) as source:
            source.comment = comment
            for folder in ("", ".github/", ".github/workflows/"):
                source.writestr(ROOT + folder, b"")
            for name, data in reversed(list(files.items())):
                source.writestr(ROOT + name, data)
            for name, data in extra:
                source.writestr(name, data)

    def assert_private(self, output):
        for marker in (UNKNOWN, PAYLOAD.decode(), sha256(PAYLOAD).hexdigest(), "Traceback"):
            self.assertNotIn(marker, output)

    def reject(self, observed=COMMIT):
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(output), self.assertRaises(ValueError) as error:
            check(self.archive, observed, self.stages)
        self.assert_private(output.getvalue() + str(error.exception))

    def test_exact_stages_with_explicit_workflow_directories(self):
        for index, files in enumerate((BASE, MIDDLE, FINAL)):
            with self.subTest(index=index):
                self.write_zip(files)
                actual = check(self.archive, COMMIT, self.stages)
                self.assertIs(type(actual), int)
                self.assertEqual(actual, index)

    def test_missing_changed_extra_and_out_of_order(self):
        cases = {
            "missing workflow": {k: v for k, v in BASE.items() if k != WORKFLOW},
            "changed workflow": {**FINAL, WORKFLOW: PAYLOAD},
            "changed binary": {**MIDDLE, "data.bin": b"\xff\x01"},
            "extra": {**BASE, UNKNOWN: PAYLOAD},
            "mixed stages": {**BASE, "README.md": FINAL["README.md"]},
            "empty": {},
        }
        for label, files in cases.items():
            with self.subTest(case=label):
                self.write_zip(files)
                self.reject()

    def test_concurrent_commit_with_identical_files(self):
        self.write_zip(FINAL)
        self.reject(COMMIT[:-1] + "8")

    def test_malformed_observed_revision_and_zip_comment(self):
        self.write_zip()
        for observed in (None, COMMIT.encode(), "", COMMIT[:7], COMMIT.upper(), "g" * 40, COMMIT + "\n"):
            with self.subTest(observed=observed):
                self.reject(observed)
        for comment in (b"", b"\xff" * 40, COMMIT.encode() + b"\n", COMMIT.upper().encode()):
            with self.subTest(comment=comment):
                self.write_zip(comment=comment)
                self.reject()
        # Even an exact string match cannot make a malformed revision valid.
        self.reject(COMMIT.upper())

    def test_whole_plan_must_be_valid_and_unambiguous(self):
        self.write_zip()
        valid = manifest(BASE)
        for plan in (None, [], valid, [valid, None], [valid, valid.copy()],
                     [valid, {**valid, "../a": "0" * 64}]):
            with self.subTest(plan=plan):
                self.stages = plan
                self.reject()
        for digest in ("A" * 64, "1" * 63, "g" * 64, None):
            with self.subTest(digest=digest):
                self.stages = [valid, {**valid, "a": digest}]
                self.reject()

    def test_noncanonical_paths_even_if_listed(self):
        for name in ("../a", "sub/../../a", "/a", "sub//a", "./a", "sub/../a", "sub\\a"):
            with self.subTest(name=name):
                files = {**BASE, name: PAYLOAD}
                self.write_zip(files)
                self.stages = [manifest(files)]
                self.reject()

    def test_mixed_archive_roots_and_unsafe_directories(self):
        files = {k: v for k, v in BASE.items() if k != "app.py"}
        for name in ("other/app.py", "app.py"):
            with self.subTest(name=name):
                self.write_zip(files, extra=[(name, BASE["app.py"])])
                self.reject()
        self.write_zip(extra=[(ROOT + "../", b"")])
        self.reject()

    def test_duplicate_file_even_with_identical_bytes(self):
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="Duplicate name:", category=UserWarning)
            self.write_zip(extra=[(ROOT + WORKFLOW, BASE[WORKFLOW])])
        self.reject()

    def test_link_with_matching_digest(self):
        link = ZipInfo(ROOT + "alias")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        self.write_zip(extra=[(link, b"app.py")])
        self.stages = [manifest({**BASE, "alias": b"app.py"})]
        self.reject()

    def test_missing_and_corrupt_archive(self):
        self.reject()
        self.archive.write_bytes(PAYLOAD)
        self.reject()
        self.write_zip()
        self.archive.write_bytes(self.archive.read_bytes()[:-64])
        self.reject()

    def test_damaged_member_even_when_plan_matches_changed_bytes(self):
        # Use a stored entry so the byte edit leaves the ZIP structure intact.
        self.write_zip(extra=[(ZipInfo(ROOT + UNKNOWN), PAYLOAD)])
        before = self.archive.read_bytes()
        self.assertEqual(before.count(PAYLOAD), 1)
        changed = PAYLOAD.upper()
        self.archive.write_bytes(before.replace(PAYLOAD, changed))
        self.stages = [manifest({**BASE, UNKNOWN: changed})]
        self.reject()

    def cli(self, observed=COMMIT):
        return subprocess.run(
            [sys.executable, "-B", "release_check.py", self.archive, observed, self.plan],
            cwd=Path(__file__).resolve().parent, capture_output=True, text=True, timeout=10,
        )

    def test_cli_returns_only_stage_index(self):
        self.write_zip(FINAL)
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "2")

    def test_cli_failure_is_private(self):
        self.write_zip({**MIDDLE, UNKNOWN: PAYLOAD})
        extra = self.cli()
        self.write_zip(MIDDLE)
        stale = self.cli("a" * 40)
        self.plan.write_bytes(b"[" + PAYLOAD)
        malformed = self.cli()
        # A permissive parser would keep the second app.py value and match.
        duplicate = '{"app.py":"' + "0" * 64 + '",' + json.dumps(manifest(MIDDLE))[1:]
        self.plan.write_text("[" + duplicate + "]", encoding="utf-8")
        repeated_key = self.cli()
        for result in (extra, stale, malformed, repeated_key):
            with self.subTest(args=result.args):
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assert_private(result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
