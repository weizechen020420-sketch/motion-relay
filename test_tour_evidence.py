"""AI-assisted independent tour checks on disposable copies of four reports."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tour_evidence import evidence


ROOT = Path(__file__).resolve().parent
REPORTS = ("neural", "open_set", "wire_results", "incident_results")


class TourEvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        for name in REPORTS:
            filename = name + ".json"
            (self.folder / filename).write_bytes((ROOT / filename).read_bytes())

    def reject(self, name, path, value):
        file = self.folder / (name + ".json")
        original = file.read_bytes()
        target = report = json.loads(original)
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
        try:
            file.write_text(json.dumps(report), encoding="utf-8")
            with self.assertRaises(ValueError):
                evidence(self.folder)
        finally:
            file.write_bytes(original)

    def test_standalone_evidence_matches_public_counts(self):
        def score(base, net):
            return [round(100 * x, 2) for x in (base, net, net-base)]

        before = {f: f.read_bytes() for f in self.folder.iterdir()}
        self.assertEqual(evidence(self.folder), dict(
            mix=[score(552/705, 578/705),
                 score(.8*79/100 + .2*473/605, .8*76/100 + .2*502/605)],
            capacity=[[n, 309+116, 425-n] for n in (424, 425)],
            wire=[[0, 2, 15], [1, 3, 10]],
            incidents=[[13, 1, 1], [20, 0, 2]]))
        self.assertEqual(before, {f: f.read_bytes() for f in self.folder.iterdir()})

    def test_balanced_reclassification_changes_the_story(self):
        # Preserve support and totals while changing one walk into a wrong answer.
        self.reject("neural", ["fp32", "confusion", -1], [22, 1, 0, 1, 0, 1, 75])

    def test_inconsistent_trial_count(self):
        self.reject("neural", ["recordings"], 706)

    def test_shifted_review_boundary(self):
        self.reject("open_set", ["points", 3, "guarded", "unknown"],
                    dict(false_accept=17, review=117))

    def test_wrong_known_group_total(self):
        self.reject("open_set", ["points", 3, "margin", "known", "review"], 299)

    def test_simulations_cannot_be_relabelled(self):
        for name in ("wire_results", "incident_results"):
            with self.subTest(name=name):
                self.reject(name, ["synthetic"], False)

    def test_stale_receipt_and_duplicate_row(self):
        self.reject("wire_results", ["lost", "first_seen", 0], 15)
        self.reject("wire_results", ["lost", "trace", -1, "received"], [1, 1, 2])

    def test_extra_post_after_restart(self):
        self.reject("wire_results", ["refused", "trace", -1, "posts"], 3)

    def test_recovered_upload_still_missing_an_event(self):
        self.reject("incident_results", ["samples", 3, "missing"], 0)
        self.reject("incident_results", ["samples", 5, "missing"], 1)

    def test_repeated_incident_must_keep_its_number(self):
        self.reject("incident_results", ["samples", 5, "changes", 0, "episode"], 1)

    def test_replayed_observation_cannot_create_another_transition(self):
        self.reject("incident_results", ["changes_after_restart"], 1)
        self.reject("incident_results", ["parallel_writes"], [1, 1])

    def test_rejects_different_source_archives(self):
        self.reject("open_set", ["source_sha256"], "0" * 64)

    def test_duplicate_report_field_is_ambiguous(self):
        file = self.folder / "wire_results.json"
        text = file.read_text(encoding="utf-8")
        file.write_text(text.replace("{", '{"synthetic":false,', 1), encoding="utf-8")
        with self.assertRaises(ValueError):
            evidence(self.folder)

    def test_missing_report_cannot_fall_back_to_cached_results(self):
        (self.folder / "open_set.json").unlink()
        with self.assertRaises(ValueError):
            evidence(self.folder)
