"""Independent checks for the AI-assisted sensor orientation simulation."""
from contextlib import closing
from copy import deepcopy
from fractions import Fraction
import json
import math
import sqlite3
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import mount
from mount import (alerts, analyze, breakdown, decision, limits, merge_alerts,
                   merge_persistent, overload, read_changes)


def diagonal(case, model):
    return sum(row[i] for i, row in enumerate(case[model]["confusion"]))


class MountTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(Path(__file__).with_name("rotation.json").read_text("utf-8"))

    def test_every_integer_share_against_confusion_matrices(self):
        report = deepcopy(self.report)
        scenes = report["scenarios"]
        original = diagonal(scenes["identity"], "full")
        stable = diagonal(scenes["identity"], "norm")
        turns = {k: diagonal(scene, "full") for k, scene in scenes.items() if k != "identity"}
        self.assertEqual((original, stable, len(turns)), (499, 473, 6))
        # Derive the exact share at which each direction ties the stable model.
        ties = [Fraction(original - stable, original - hits) for hits in turns.values()]
        self.assertEqual((min(ties), max(ties)), (Fraction(1, 11), Fraction(13, 80)))
        for percent in range(101):
            with self.subTest(percent=percent):
                share = Fraction(percent, 100)
                prediction = analyze(report, percent)
                expected = {axis: (hits * share + original * (1 - share)) * 100
                            for axis, hits in turns.items()}
                verdict = "full" if share < min(ties) else "norm" if share > max(ties) else "mixed"
                self.assertEqual(prediction, dict(full=expected, norm=stable * 100, verdict=verdict))
                for count in [prediction["norm"], *prediction["full"].values()]:
                    self.assertIs(type(count), int)
        self.assertEqual(report, self.report)

    def test_same_share_opposite_rankings(self):
        result = analyze(self.report, 10)
        self.assertEqual(result["verdict"], "mixed")
        self.assertEqual((result["full"]["y180"], result["norm"], result["full"]["z90"]),
                         (47040, 47300, 48300))

    def test_synthetic_tie_does_not_select_a_winner(self):
        report = deepcopy(self.report)
        for pair in report["scenarios"].values():
            pair["full"] = deepcopy(pair["norm"])
        self.assertEqual(analyze(report, 10)["verdict"], "mixed")

    def test_invalid_share(self):
        for value in (-1, 101, True, False, 0.0, 10.5, "10", None, []):
            with self.subTest(value=value), self.assertRaises((ValueError, TypeError)):
                analyze(self.report, value)

    def test_reject_changed_report_even_at_zero_share(self):
        edits = [
            (("recordings",), 704),
            (("participants",), 15),
            (("source", "sha256"), "0" * 64),
            (("classes",), list(reversed(self.report["classes"]))),
            (("scenarios", "x45"), self.report["scenarios"]["x90"]),
            (("scenarios", "identity", "norm", "correct"), 474),
            (("scenarios", "y90", "full", "correct"), 282),
            (("scenarios", "x180", "full", "flips"), 0),
            (("scenarios", "x90", "full", "accuracy"), 0.0),
            (("scenarios", "z90", "full", "confusion", 1), [0] * 6),
            (("scenarios", "y180", "norm", "confusion", 0, 1), False),
            (("scenarios", "z180", "norm", "confusion", 0, 2), -1),
        ]
        for path, value in edits:
            report = deepcopy(self.report)
            target = report
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises((TypeError, ValueError)):
                analyze(report, 0)

    def test_missing_direction(self):
        report = deepcopy(self.report)
        del report["scenarios"]["z90"]
        with self.assertRaises((TypeError, ValueError)):
            analyze(report, 100)

    def test_stability_requires_more_than_equal_correct_counts(self):
        report = deepcopy(self.report)
        # A different wrong label keeps sample count, row totals and accuracy.
        row = report["scenarios"]["x90"]["norm"]["confusion"][0]
        row[2] -= 1
        row[1] += 1
        with self.assertRaises((TypeError, ValueError)):
            analyze(report, 10)

    def test_every_cell_at_every_share(self):
        report = deepcopy(self.report)
        cases = self.report["scenarios"]
        for frame in sorted(set(cases) - {"identity"}):
            # Integrate the one-percentage-point change from the baseline.
            # No projections from analyze() are used as the reference.
            previous = None
            for percent in range(101):
                with self.subTest(frame=frame, percent=percent):
                    result = breakdown(report, percent, frame)
                    self.assertEqual(set(result), {"full", "norm"})
                    for model, matrix in result.items():
                        baseline = cases["identity"][model]["confusion"]
                        rotated = cases[frame][model]["confusion"]
                        self.assertIs(type(matrix), list)
                        self.assertEqual(len(matrix), 7)
                        for i, row in enumerate(matrix):
                            self.assertIs(type(row), list)
                            self.assertTrue(all(type(n) is int for n in row))
                            self.assertEqual(sum(row), 100 * sum(baseline[i]))
                            if previous is None:
                                expected = [n * 100 for n in baseline[i]]
                            else:
                                expected = [previous[model][i][j] + rotated[i][j] - baseline[i][j]
                                            for j in range(7)]
                            self.assertEqual(row, expected)
                    previous = deepcopy(result)
        self.assertEqual(report, self.report)

    def test_overall_lead_masks_stairs_as_walking(self):
        result = breakdown(self.report, 10, "z90")
        labels = self.report["classes"]
        stairs, walk = labels.index("climb_stairs"), labels.index("walk")
        for model, total, correct, confused in (("full", 48300, 3330, 6310),
                                                ("norm", 47300, 7000, 1900)):
            matrix = result[model]
            self.assertEqual(sum(row[i] for i, row in enumerate(matrix)), total)
            self.assertEqual(matrix[stairs][stairs], correct)
            self.assertEqual(matrix[stairs][walk], confused)

    def test_invalid_breakdown(self):
        for frame in ("identity", "x45", "Z90", "z90 ", "", None, [], 0, False):
            with self.subTest(frame=frame), self.assertRaises((ValueError, TypeError)):
                breakdown(self.report, 0, frame)
        for percent in (-1, 101, True, False, 10.5, 0.0, "10", None, []):
            with self.subTest(percent=percent), self.assertRaises((ValueError, TypeError)):
                breakdown(self.report, percent, "x90")
        report = deepcopy(self.report)
        report["scenarios"]["z90"]["full"]["confusion"][0][6] += 1
        with self.assertRaises((ValueError, TypeError)):
            breakdown(report, 0, "z90")

    def test_breakdown_cli_is_opt_in(self):
        cmd = [sys.executable, "-B", str(Path(__file__).with_name("mount.py")), "--percent", "10"]
        for flags, expected in [([], analyze(self.report, 10)),
                                (["--frame", "z90"], breakdown(self.report, 10, "z90"))]:
            output = subprocess.check_output(cmd + flags, text=True, timeout=10)
            self.assertEqual(json.loads(output), expected)
        rejected = subprocess.run(cmd + ["--frame", "identity"], capture_output=True, timeout=10)
        self.assertEqual(rejected.returncode, 2)
        self.assertEqual(rejected.stdout, b"")

    def test_alerts_reweight_each_raw_trial_before_mixing(self):
        report = deepcopy(self.report)
        scenes = self.report["scenarios"]
        # Allocate each hypothetical cohort to original recordings, then count
        # predictions of the target in each orientation using exact arithmetic.
        for frame in sorted(set(scenes) - {"identity"}):
            for i, label in enumerate(self.report["classes"]):
                for turn, prevalence in [(0, 1), (17, 37), (100, 0), (100, 1), (100, 100)]:
                    with self.subTest(frame=frame, label=label, turn=turn, prevalence=prevalence):
                        result = alerts(report, turn, frame, label, prevalence)
                        self.assertEqual(set(result), {"full", "norm"})
                        for model, values in result.items():
                            self.assertEqual(set(values), {"true", "false", "precision"})
                            true = false = Fraction(0)
                            for case, share in [("identity", 100 - turn), (frame, turn)]:
                                rows = scenes[case][model]["confusion"]
                                target = sum(rows[i])
                                others = sum(map(sum, rows)) - target
                                for j, row in enumerate(rows):
                                    weight = Fraction(row[i] * share, 100)
                                    if j == i:
                                        true += weight * Fraction(10 * prevalence, target)
                                    else:
                                        false += weight * Fraction(10 * (100 - prevalence), others)
                            self.assertAlmostEqual(values["true"], float(true), places=10)
                            self.assertAlmostEqual(values["false"], float(false), places=10)
                            if true + false:
                                self.assertAlmostEqual(values["precision"], float(true / (true + false)),
                                                       places=12)
                            else:
                                self.assertIsNone(values["precision"])
        self.assertEqual(report, self.report)

    def test_no_alerts_differ_from_all_false_alerts(self):
        silent = alerts(self.report, 100, "x180", "pour_water", 1)
        self.assertEqual(silent["full"], {"true": 0, "false": 0, "precision": None})
        self.assertGreater(silent["norm"]["true"], 0)
        absent = alerts(self.report, 10, "z90", "climb_stairs", 0)
        for values in absent.values():
            self.assertGreater(values["false"], 0)
            self.assertEqual(values["precision"], 0)

    def test_invalid_alerts(self):
        for field, bad in [
            ("activity", ("stairs", "walk ", None, 0, True, [])),
            ("prevalence", (-1, 101, False, True, 1.0, "1", None, [])),
            ("frame", ("identity", "x45", None)),
            ("percent", (True, -1, 101, 1.1)),
        ]:
            for value in bad:
                args = dict(activity="walk", prevalence=1, frame="x90", percent=10)
                args[field] = value
                with self.subTest(field=field, value=value), self.assertRaises((TypeError, ValueError)):
                    alerts(self.report, **args)
        report = deepcopy(self.report)
        report["scenarios"]["y90"]["full"]["confusion"][0][0] += 1
        with self.assertRaises((TypeError, ValueError)):
            alerts(report, 0, "x90", "walk", 0)

    def test_rare_stairs_cli_and_missing_options(self):
        cmd = [sys.executable, "-B", str(Path(__file__).with_name("mount.py")), "--percent", "10"]
        frame, activity, share = ["--frame", "z90"], ["--activity", "climb_stairs"], ["--prevalence", "1"]
        data = json.loads(subprocess.check_output(cmd + frame + activity + share, timeout=10))
        # Only ten true stair trials out of a thousand. The other 990 preserve
        # their relative frequencies among the 603 non-stair recordings.
        for model, hits, errors in [("full", 111/34, 2629/67), ("norm", 350/51, 3960/67)]:
            self.assertAlmostEqual(data[model]["true"], hits)
            self.assertAlmostEqual(data[model]["false"], errors)
            self.assertAlmostEqual(data[model]["precision"], hits / (hits + errors))
        for flags in [frame + activity, frame + share, activity + share, activity, share,
                      frame + activity + ["--prevalence", "101"]]:
            with self.subTest(flags=flags):
                run = subprocess.run(cmd + flags, capture_output=True, timeout=10)
                self.assertEqual(run.returncode, 2)
                self.assertEqual(run.stdout, b"")

    def test_decision_against_raw_misses_and_false_alerts(self):
        scenes = self.report["scenarios"]
        report = deepcopy(self.report)
        for frame in sorted(set(scenes) - {"identity"}):
            for i, label in enumerate(self.report["classes"]):
                for turn, share, cost in [(0, 0, 100), (0, 100, 1), (13, 4, 7),
                                          (80, 80, 1), (100, 1, 10), (100, 17, 100)]:
                    # Count all off-diagonal errors involving the target in
                    # each source matrix before combining orientation risks.
                    target = 10 * share
                    other = 1000 - target
                    expected = {}
                    for model in ("full", "norm"):
                        missed = false = Fraction(0)
                        for scene, weight in [("identity", 100 - turn), (frame, turn)]:
                            rows = scenes[scene][model]["confusion"]
                            negatives = rows[:i] + rows[i+1:]
                            fn = sum(n for j, n in enumerate(rows[i]) if j != i)
                            fp = sum(row[i] for row in negatives)
                            missed += Fraction(weight * target * fn, 100 * sum(rows[i]))
                            false += Fraction(weight * other * fp, 100 * sum(map(sum, negatives)))
                        expected[model] = (missed, false)
                    expected.update(never=(target, 0), always=(0, other))
                    losses = {k: miss * cost + fp for k, (miss, fp) in expected.items()}
                    with self.subTest(frame=frame, label=label, turn=turn, share=share, cost=cost):
                        result = decision(report, turn, frame, label, share, cost)
                        self.assertEqual(set(result), {"best", "policies"})
                        self.assertEqual(set(result["policies"]), set(expected))
                        self.assertEqual(result["best"], [k for k in losses if losses[k] == min(losses.values())])
                        for key, (miss, fp) in expected.items():
                            values = result["policies"][key]
                            self.assertEqual(set(values), {"missed", "false", "loss"})
                            for field, ref in [("missed", miss), ("false", fp), ("loss", losses[key])]:
                                self.assertAlmostEqual(values[field], float(ref), places=9)
        self.assertEqual(report, self.report)

    def test_decision_cost_changes_choice_without_changing_alerts(self):
        args = (self.report, 10, "z90", "climb_stairs", 1)
        low, high = decision(*args, 1), decision(*args, 10)
        self.assertEqual(low["best"], ["never"])
        self.assertEqual(high["best"], ["norm"])
        for key in low["policies"]:
            for field in ("missed", "false"):
                self.assertEqual(low["policies"][key][field], high["policies"][key][field])
        self.assertEqual(decision(*args[:-1], 80, 1)["best"], ["always"])

    def test_decision_exact_tie_and_rounding_trap(self):
        tied = decision(self.report, 100, "x180", "drink_glass", 1, 10)
        self.assertEqual(tied["best"], ["full", "norm"])
        for model in tied["best"]:
            self.assertEqual(tied["policies"][model]["loss"], 87)
        silent = decision(self.report, 100, "x180", "pour_water", 1, 1)
        self.assertEqual(silent["best"], ["full", "never"])
        close = decision(self.report, 3, "z90", "drink_glass", 17, 6)
        self.assertEqual(close["best"], ["full"])
        for model in ("full", "norm"):
            self.assertEqual(round(close["policies"][model]["loss"], 2), 213.36)

    def test_invalid_decision(self):
        for cost in (True, False, 0, -1, 101, 1.0, 3.5, None, [], "10"):
            with self.subTest(cost=cost), self.assertRaises((ValueError, TypeError)):
                decision(self.report, 10, "z90", "climb_stairs", 1, cost)
        for args in [(-1, "z90", "walk", 1), (10, "identity", "walk", 1),
                     (10, "z90", "stairs", 1), (10, "z90", "walk", True)]:
            with self.subTest(args=args), self.assertRaises((ValueError, TypeError)):
                decision(self.report, *args, 1)
        damaged = deepcopy(self.report)
        del damaged["scenarios"]["x90"]
        with self.assertRaises((ValueError, TypeError)):
            decision(damaged, 0, "z90", "walk", 0, 1)

    def test_decision_cli_requires_complete_scenario(self):
        cmd = [sys.executable, "-B", str(Path(__file__).with_name("mount.py")), "--percent", "100"]
        frame, target, rate = ["--frame", "x180"], ["--activity", "drink_glass"], ["--prevalence", "1"]
        scenario = frame + target + rate
        cost = ["--miss-cost", "10"]
        output = json.loads(subprocess.check_output(cmd + scenario + cost, timeout=10))
        self.assertEqual(output["best"], ["full", "norm"])
        self.assertEqual(output["policies"]["never"]["loss"], 100)
        for flags in [cost, frame + cost, target + rate + cost, frame + target + cost,
                      frame + rate + cost, scenario + ["--miss-cost", "0"],
                      scenario + ["--miss-cost", "1.5"], scenario + ["--miss-cost", "101"]]:
            with self.subTest(flags=flags):
                run = subprocess.run(cmd + flags, capture_output=True, timeout=10)
                self.assertEqual(run.returncode, 2)
                self.assertEqual(run.stdout, b"")

    def test_limits_from_raw_columns(self):
        report = deepcopy(self.report)
        cases = report["scenarios"]
        samples = [(0, 0, 1, 0, 0), (10, 1, 7, 60, 42), (19, 5, 3, 80, 100),
                   (75, 40, 10, 30, 600), (100, 100, 100, 100, 1000)]
        for frame in sorted(set(cases) - {"identity"}):
            for i, label in enumerate(report["classes"]):
                for p, q, cost, minimum, budget in samples:
                    # Reweight each true class separately before summing the
                    # target prediction column. Do not call the alert helpers.
                    target = 10 * q
                    expected = {}
                    for model in ("full", "norm"):
                        hits = volume = Fraction(0)
                        for scene, weight in [("identity", 100-p), (frame, p)]:
                            rows = cases[scene][model]["confusion"]
                            for j, row in enumerate(rows):
                                share = (Fraction(target, sum(row)) if j == i else
                                         Fraction(1000-target, 705-sum(rows[i])))
                                count = weight * row[i] * share / 100
                                volume += count
                                if j == i:
                                    hits += count
                        expected[model] = (hits, volume)
                    expected.update(never=(0, 0), always=(target, 1000))
                    with self.subTest(frame=frame, label=label, share=q, cost=cost):
                        result = limits(report, p, frame, label, q, cost, minimum, budget)
                        self.assertEqual(set(result), {"policies", "best", "required_budget"})
                        self.assertEqual(set(result["policies"]), set(expected))
                        eligible = {}
                        budgets = []
                        for key, (hits, volume) in expected.items():
                            passes = minimum == 0 or (target > 0 and 100*hits >= minimum*target)
                            loss = (target - hits)*cost + volume - hits
                            values = result["policies"][key]
                            self.assertIs(values["passes_recall"], passes)
                            self.assertIs(values["passes_budget"], volume <= budget)
                            self.assertEqual(values["recall"], float(hits / target) if target else None)
                            self.assertAlmostEqual(values["alerts"], float(volume), places=9)
                            self.assertAlmostEqual(values["loss"], float(loss), places=9)
                            if passes:
                                budgets.append(math.ceil(volume))
                                if volume <= budget:
                                    eligible[key] = loss
                        self.assertEqual(result["required_budget"], min(budgets, default=None))
                        self.assertEqual(result["best"], [k for k, v in eligible.items()
                                                         if v == min(eligible.values())])
        self.assertEqual(report, self.report)

    def test_limits_recall_and_volume_boundaries(self):
        args = (self.report, 10, "z90", "pour_water", 1, 5)
        self.assertEqual(limits(*args, 62, 41)["best"], ["full"])
        short = limits(*args, 63, 42)
        self.assertEqual(short["best"], [])
        self.assertEqual(short["required_budget"], 43)
        self.assertEqual(limits(*args, 65, 43)["best"], ["norm"])
        self.assertEqual(limits(*args, 66, 999)["required_budget"], 1000)
        self.assertEqual(limits(*args, 66, 1000)["best"], ["always"])
        # Rounding to two decimals would accept a budget of 404 too early.
        edge = (self.report, 0, "x180", "getup_bed", 52, 1, 70)
        blocked = limits(*edge, 404)
        self.assertEqual(round(blocked["policies"]["full"]["alerts"], 2), 404)
        self.assertEqual(blocked["best"], [])
        self.assertEqual(blocked["required_budget"], 405)
        self.assertEqual(limits(*edge, 405)["best"], ["full"])

    def test_limits_undefined_recall_and_unrestricted_ties(self):
        empty = limits(self.report, 10, "z90", "pour_water", 0, 1, 1, 1000)
        self.assertIsNone(empty["required_budget"])
        self.assertEqual(empty["best"], [])
        for row in empty["policies"].values():
            self.assertIsNone(row["recall"])
            self.assertIs(row["passes_recall"], False)
        args = (self.report, 100, "x180", "drink_glass", 1, 10)
        self.assertEqual(limits(*args, 0, 1000)["best"], ["full", "norm"])
        self.assertEqual(limits(*args, 13, 1000)["best"], ["full", "norm"])
        self.assertEqual(limits(*args, 14, 1000)["best"], ["norm"])

    def test_limits_invalid_values(self):
        args = (self.report, 10, "z90", "climb_stairs", 1)
        for value in (-1, True, False, 1.0, "10", [], None, 1001):
            with self.subTest(value=value):
                with self.assertRaises((ValueError, TypeError)):
                    limits(*args, 5, value, 1000)
                with self.assertRaises((ValueError, TypeError)):
                    limits(*args, 5, 0, value)
        for cost, minimum in [(0, 0), (True, 0), (101, 0), (1, 101)]:
            with self.assertRaises((ValueError, TypeError)):
                limits(*args, cost, minimum, 1000)

    def test_limits_cli_requires_both_constraints_and_cost(self):
        cmd = [sys.executable, "-B", str(Path(__file__).with_name("mount.py")),
               "--percent", "10", "--frame", "z90", "--activity", "pour_water", "--prevalence", "1"]
        cost, minimum, budget = ["--miss-cost", "5"], ["--min-recall", "63"], ["--max-alerts", "42"]
        data = json.loads(subprocess.check_output(cmd + cost + minimum + budget, timeout=10))
        self.assertEqual(data["best"], [])
        self.assertEqual(data["required_budget"], 43)
        for flags in [minimum + budget, cost + minimum, cost + budget,
                      cost + minimum + ["--max-alerts", "1001"],
                      cost + budget + ["--min-recall", "62.5"]]:
            with self.subTest(flags=flags):
                run = subprocess.run(cmd + flags, capture_output=True, timeout=10)
                self.assertEqual(run.returncode, 2)
                self.assertEqual(run.stdout, b"")

    def test_overload_against_integer_binomial_sums(self):
        # Read the public matrix directly. Each clip independently draws
        # activity and orientation. Do not fix ten pours in every batch.
        cases = self.report["scenarios"]
        i = self.report["classes"].index("pour_water")
        args = (self.report, 10, "z90", "pour_water", 1, 5, 63)
        for name in ("full", "norm"):
            p = Fraction(0)
            for frame, weight in [("identity", 9), ("z90", 1)]:
                rows = cases[frame][name]["confusion"]
                other = [row for j, row in enumerate(rows) if j != i]
                recall = Fraction(rows[i][i], sum(rows[i]))
                fpr = Fraction(sum(row[i] for row in other), sum(map(sum, other)))
                p += weight * (recall + 99*fpr) / 1000
            # Exact integer mass at k alerts, with a common denominator.
            a, b = p.numerator, p.denominator
            total = b**1000
            mass = [math.comb(1000, k) * a**k * (b-a)**(1000-k) for k in range(1001)]
            self.assertEqual(sum(mass), total)
            for coverage in (90, 95, 99):
                cumulative = 0
                for budget, value in enumerate(mass):
                    cumulative += value
                    if 100*cumulative >= coverage*total:
                        break
                # At 110 the tail is too small for naive 1 - CDF subtraction.
                for cap in (43, budget-1, budget, 110):
                    with self.subTest(model=name, coverage=coverage, cap=cap):
                        result = overload(*args, cap, coverage)
                        self.assertEqual(set(result["policies"]), {"full", "norm", "never", "always"})
                        row = result["policies"][name]
                        expected = sum(mass[cap+1:]) / total
                        self.assertTrue(math.isclose(row["risk"], expected, rel_tol=1e-11))
                        self.assertIs(type(row["budget"]), int)
                        self.assertEqual(row["budget"], budget)
                        self.assertIs(row["passes_recall"], name == "norm")
                        self.assertEqual(result["required_budget"], {90: 51, 95: 53, 99: 58}[coverage])

    def test_mean_budget_does_not_bound_batch_volume(self):
        args = (self.report, 10, "z90", "pour_water", 1, 5)
        self.assertEqual(limits(*args, 63, 43)["best"], ["norm"])
        for cap, risk in [(43, 0.4285567737206949), (52, 0.0621412246083333),
                          (53, 0.04618605153299584)]:
            row = overload(*args, 63, cap, 95)["policies"]["norm"]
            self.assertAlmostEqual(row["risk"], risk, places=12)
        self.assertEqual(overload(*args, 62, 43, 95)["required_budget"], 51)
        self.assertEqual(overload(*args, 66, 43, 95)["required_budget"], 1000)

    def test_overload_endpoints_and_high_probability(self):
        args = (self.report, 0, "x90", "drink_glass")
        # 85 of 100 positive clips are recognized. A recurrence seeded
        # with P(X=0) underflows here even though the central mass is large.
        result = overload(*args, 100, 5, 80, 850, 95)
        tail = sum(math.comb(1000, k) * 17**k * 3**(1000-k) for k in range(851, 1001))
        self.assertAlmostEqual(result["policies"]["norm"]["risk"], tail/20**1000, places=12)
        for cap in (0, 999, 1000):
            empty = overload(*args, 0, 1, 1, cap, 95)
            self.assertIsNone(empty["required_budget"])
            for row in empty["policies"].values():
                self.assertIs(row["passes_recall"], False)
            off = overload(*args, 0, 1, 0, cap, 95)
            self.assertEqual(off["required_budget"], 0)
            for name, volume in [("never", 0), ("always", 1000)]:
                row = off["policies"][name]
                self.assertEqual(row["budget"], volume)
                self.assertEqual(row["risk"], float(volume > cap))

    def test_invalid_overload(self):
        args = (self.report, 10, "z90", "pour_water", 1, 5)
        for coverage in (0, 89, 91, 100, 95.0, "95", True, False, None, []):
            with self.subTest(coverage=coverage), self.assertRaises((ValueError, TypeError)):
                overload(*args, 63, 43, coverage)
        for floor, cap in [(True, 43), (63, 1001), (101, 43), (0, -1)]:
            with self.assertRaises((ValueError, TypeError)):
                overload(*args, floor, cap, 95)

    def test_overload_cli_requires_limits(self):
        cmd = [sys.executable, "-B", str(Path(__file__).with_name("mount.py")), "--percent", "10"]
        options = [["--frame", "z90"], ["--activity", "pour_water"], ["--prevalence", "1"],
                   ["--miss-cost", "5"], ["--min-recall", "63"], ["--max-alerts", "43"]]
        flags = sum(options, [])
        data = json.loads(subprocess.check_output(cmd + flags + ["--coverage", "95"], timeout=10))
        self.assertEqual(data["required_budget"], 53)
        self.assertAlmostEqual(data["policies"]["norm"]["risk"], 0.4285567737206949)
        invalid = [flags + ["--coverage", "97"]]
        for i in range(len(options)):
            invalid.append(sum(options[:i] + options[i+1:], []) + ["--coverage", "95"])
        for bad in invalid:
            with self.subTest(flags=bad):
                run = subprocess.run(cmd + bad, capture_output=True, timeout=10)
                self.assertEqual(run.returncode, 2)
                self.assertEqual(run.stdout, b"")

    def test_burst_workload_against_exact_counts(self):
        args = (self.report, 10, "z90", "pour_water", 1, 5, 63)
        self.assertEqual(overload(*args, 53, 95), overload(*args, 53, 95, block_size=1))
        # For the magnitude model, 65/100 pours and 22/605 other clips
        # trigger an alert in both orientations. At 1% prevalence this
        # yields p=17/400. Count outcomes by *alerts*, not by blocks.
        for size in (2, 5, 10, 20):
            n = 1000 // size
            counts = {size*k: math.comb(n, k) * 17**k * 383**(n-k)
                      for k in range(n+1)}
            total = 400**n
            self.assertEqual(sum(counts.values()), total)
            self.assertEqual(2*sum(k*v for k, v in counts.items()), 85*total)
            for coverage in (90, 95, 99):
                cumulative = 0
                for budget, value in counts.items():
                    cumulative += value
                    if 100*cumulative >= coverage*total:
                        break
                for cap in (0, 53, budget-1, budget, 1000):
                    with self.subTest(size=size, cap=cap, coverage=coverage):
                        data = overload(*args, cap, coverage, block_size=size)
                        self.assertEqual(data["required_budget"], budget)
                        self.assertFalse(data["policies"]["full"]["passes_recall"])
                        row = data["policies"]["norm"]
                        self.assertTrue(row["passes_recall"])
                        self.assertEqual(row["budget"], budget)
                        tail = sum(v for k, v in counts.items() if k > cap)
                        self.assertTrue(math.isclose(row["risk"], tail/total, rel_tol=1e-11))
                        for name, alerts_count in (("never", 0), ("always", 1000)):
                            fixed = data["policies"][name]
                            self.assertEqual(fixed["budget"], alerts_count)
                            self.assertEqual(fixed["risk"], float(alerts_count > cap))

    def test_burst_capacity_steps(self):
        args = (self.report, 10, "z90", "pour_water", 1, 5, 63)
        for cap, risk in [(53, 0.23299097590070433), (54, 0.23299097590070433),
                          (55, 0.1466722863125307), (64, 0.0863280849098323),
                          (65, 0.047593385636278566)]:
            result = overload(*args, cap, 95, block_size=5)
            self.assertEqual(result["required_budget"], 65)
            self.assertAlmostEqual(result["policies"]["norm"]["risk"], risk, places=12)
        absent = overload(self.report, 10, "z90", "pour_water", 0, 5, 63, 53, 95, 5)
        self.assertIsNone(absent["required_budget"])

    def test_reject_invalid_block_sizes(self):
        for value in (True, False, "5", 5.0, 0, -1, 3, 4, 25, 1000, None, []):
            with self.subTest(size=value), self.assertRaises((ValueError, TypeError)):
                overload(self.report, 10, "z90", "pour_water", 1, 5, 63, 53, 95,
                         block_size=value)

    def test_burst_cli_requires_coverage(self):
        cmd = [sys.executable, "-B", str(Path(__file__).with_name("mount.py")),
               "--percent", "10", "--frame", "z90", "--activity", "pour_water",
               "--prevalence", "1", "--miss-cost", "5", "--min-recall", "63",
               "--max-alerts", "53"]
        coverage = ["--coverage", "95"]
        data = json.loads(subprocess.check_output(cmd + coverage + ["--block-size", "5"],
                                                  timeout=10))
        self.assertEqual(data["required_budget"], 65)
        self.assertAlmostEqual(data["policies"]["norm"]["risk"], 0.23299097590070433)
        for flags in [["--block-size", "5"], ["--block-size", "1"],
                      coverage + ["--block-size", "4"], coverage + ["--block-size", "5.0"]]:
            with self.subTest(flags=flags):
                run = subprocess.run(cmd + flags, capture_output=True, timeout=10)
                self.assertEqual(run.returncode, 2)
                self.assertEqual(run.stdout, b"")


class MergeAlertTests(unittest.TestCase):
    @staticmethod
    def event(seq, second, activity="pour_water", device="A", session="day"):
        return dict(device=device, session=session, activity=activity, seq=seq, second=second)

    def test_window_is_half_open_and_does_not_slide(self):
        events = [self.event(i, t) for i, t in enumerate((3, 7, 8, 8, 12, 13), 1)]
        events.append(dict(events[0]))  # Late replay after two new groups.
        before = deepcopy(events)
        key = dict(device="A", session="day", activity="pour_water")
        self.assertEqual(merge_alerts(events, 5), dict(
            received=7, unique=6, retries=1, notifications=3, groups=[
                dict(key, start=3, end=7, seqs=[1, 2]),
                dict(key, start=8, end=12, seqs=[3, 4, 5]),
                dict(key, start=13, end=13, seqs=[6]),
            ]))
        self.assertEqual(events, before)

    def test_interleaved_streams_keep_their_own_groups_and_first_seen_order(self):
        events = [self.event(1, 8), self.event(1, 7, device="B"),
                  self.event(1, 6, session="night"), self.event(3, 8, "walk"),
                  self.event(4, 9), self.event(4, 7, device="B")]
        result = merge_alerts(events, 60)
        self.assertEqual(result["notifications"], 4)
        self.assertEqual(result["groups"], [
            dict(device="A", session="day", activity="pour_water", start=8, end=9, seqs=[1, 4]),
            dict(device="B", session="day", activity="pour_water", start=7, end=7, seqs=[1, 4]),
            dict(device="A", session="night", activity="pour_water", start=6, end=6, seqs=[1]),
            dict(device="A", session="day", activity="walk", start=8, end=8, seqs=[3]),
        ])

    def test_zero_window_keeps_simultaneous_alerts_but_filters_retries(self):
        events = [self.event(i, 0) for i in (1, 2, 1, 2)]
        self.assertEqual(merge_alerts([], 0),
                         dict(received=0, unique=0, retries=0, notifications=0, groups=[]))
        result = merge_alerts(events, 0)
        self.assertEqual((result["notifications"], result["retries"]), (2, 2))
        self.assertEqual([g["seqs"] for g in result["groups"]], [[1], [2]])
        self.assertEqual(merge_alerts(events, 1)["groups"][0]["seqs"], [1, 2])

    def test_bad_sequences_and_conflicting_replays_fail_even_across_activities(self):
        first = self.event(2, 1)
        for other in [self.event(2, 2), self.event(2, 1, "walk"),
                      self.event(1, 2, "walk"), self.event(3, 0, "walk"),
                      self.event(2, True), self.event(2.0, 1)]:
            with self.subTest(other=other), self.assertRaises((ValueError, TypeError)):
                merge_alerts([first, other], 0)

    def test_strict_input_and_safe_integer_limits(self):
        maximum = 2**53 - 1
        edge = self.event(maximum, maximum, device="A_9-" * 8)
        self.assertEqual(merge_alerts([edge], 60)["groups"][0]["end"], maximum)
        event = self.event(1, 0)
        for window in (-1, 61, 5.0, "5", True, None):
            with self.subTest(window=window), self.assertRaises((ValueError, TypeError)):
                merge_alerts([], window)
        invalid = [None, {}, "[]", (event,), [None], [dict(event, extra=1)]]
        invalid.extend([{k: v for k, v in event.items() if k != field}] for field in event)
        for field in ("device", "session"):
            invalid.extend([dict(event, **{field: v})] for v in
                           ("", "A\n", "B 2", "设备", "C" * 33, 7, "foo/bar"))
        for field in ("seq", "second"):
            invalid.extend([dict(event, **{field: v})] for v in
                           (-1, False, True, 1.0, "1", maximum + 1))
        invalid.extend([[dict(event, seq=0)], [dict(event, activity="unknown")]])
        for events in invalid:
            with self.subTest(events=events), self.assertRaises((ValueError, TypeError)):
                merge_alerts(events, 5)

    def test_standalone_merge_cli_and_failures(self):
        cmd = [sys.executable, "-B", str(Path(__file__).with_name("mount.py"))]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "alerts.json"
            data = [self.event(1, 0), self.event(2, 4), self.event(3, 5)]
            path.write_text(json.dumps(data), encoding="utf-8")
            source, window = ["--events", str(path)], ["--merge-window", "5"]
            flags = source + window
            output = subprocess.check_output(cmd + flags, timeout=10)
            self.assertEqual(json.loads(output), merge_alerts(data, 5))

            def rejected(args):
                run = subprocess.run(cmd + args, capture_output=True, timeout=10)
                self.assertEqual((run.returncode, run.stdout), (2, b""), run.stderr)

            for bad in [[], source, window, flags + ["--percent", "0"],
                        flags + ["--frame", "z90"], source + ["--merge-window", "61"]]:
                with self.subTest(flags=bad):
                    rejected(bad)
            duplicate_key = json.dumps(data).replace('"seq": 1', '"seq": 2, "seq": 1')
            for malformed in ("[", duplicate_key, json.dumps(data + [self.event(1, 5)])):
                path.write_text(malformed, encoding="utf-8")
                rejected(flags)
            path.unlink()
            rejected(flags)


class PersistentMergeTests(unittest.TestCase):
    event = staticmethod(MergeAlertTests.event)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "review.db"
        self.source = self.db.with_suffix(".json")
        self.cli = [sys.executable, "-B", str(Path(__file__).with_name("mount.py"))]

    def command(self, events):
        self.source.write_text(json.dumps(events), encoding="utf-8")
        return self.cli + ["--events", str(self.source), "--merge-window", "5",
                           "--state", str(self.db)]

    def test_cli_restart_extends_existing_group_until_exact_boundary(self):
        def submit(rows):
            return json.loads(subprocess.check_output(self.command(rows), timeout=10))

        first = self.event(1, 0)
        self.assertEqual(submit([first])["notifications"], 1)
        extended = submit([self.event(2, 4), first])
        self.assertEqual((extended["notifications"], extended["total_notifications"]), (0, 1))
        result = submit([self.event(3, 5), self.event(4, 8), first])
        key = dict(device="A", session="day", activity="pour_water")
        self.assertEqual(result, dict(
            received=3, unique=2, retries=1, notifications=1,
            total_unique=4, total_notifications=2, groups=[
                dict(key, start=0, end=4, seqs=[1, 2]),
                dict(key, start=5, end=8, seqs=[3, 4])]))
        self.assertEqual(submit([]), dict(result, received=0, unique=0, retries=0,
                                           notifications=0))

    def test_exit_after_commit_before_result_is_delivered(self):
        events = [self.event(1, 0), self.event(2, 2), self.event(3, 9)]
        retry = self.command(events)
        worker = """
import json, os, sys
from pathlib import Path
from mount import merge_persistent
merge_persistent(json.loads(Path(sys.argv[1]).read_text('utf-8')), 5, sys.argv[2])
os._exit(73)
"""
        lost = subprocess.run([sys.executable, "-B", "-c", worker, str(self.source),
                               str(self.db)], cwd=Path(__file__).parent,
                              capture_output=True, timeout=10)
        self.assertEqual((lost.returncode, lost.stdout), (73, b""), lost.stderr)
        result = json.loads(subprocess.check_output(retry, timeout=10))
        self.assertEqual(result, dict(received=3, unique=0, retries=3, notifications=0,
                                      total_unique=3, total_notifications=2,
                                      groups=merge_alerts(events, 5)["groups"]))

    def test_bad_tail_rolls_back_both_new_and_extended_groups(self):
        first = self.event(3, 2)
        merge_persistent([first], 5, self.db)
        previous = merge_persistent([], 5, self.db)
        prefix = [self.event(4, 3), self.event(5, 10)]
        for bad in (self.event(3, 2, "walk"), self.event(3, 3), self.event(2, 12),
                    self.event(6, 9, "walk"), self.event(6, True)):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    merge_persistent(prefix + [bad], 5, self.db)
                self.assertEqual(merge_persistent([], 5, self.db), previous)
        accepted = merge_persistent(prefix, 5, self.db)
        self.assertEqual((accepted["unique"], accepted["notifications"]), (2, 1))

    def test_batch_splits_preserve_stream_isolation_and_global_order(self):
        rows = [self.event(1, 1), self.event(1, 1, device="B"),
                self.event(4, 1, "walk"), self.event(1, 0, session="night"),
                self.event(2, 2, device="B"), self.event(5, 2), self.event(1, 1)]
        for width in (0, 5, 60):
            with self.subTest(width=width):
                path = self.db.with_name(f"split-{width}.db")
                reports = [merge_persistent([row], width, path) for row in rows]
                reference = merge_alerts(rows, width)
                self.assertEqual(reports[-1]["groups"], reference["groups"])
                for key in ("received", "unique", "retries", "notifications"):
                    self.assertEqual(sum(row[key] for row in reports), reference[key])

    def test_refuses_changed_window_memory_and_unrelated_database(self):
        merge_persistent([self.event(1, 0)], 5, self.db)
        previous = merge_persistent([], 5, self.db)
        for width in (0, 4, 6, 5.0, True):
            with self.subTest(width=width), self.assertRaises(ValueError):
                merge_persistent([], width, self.db)
        self.assertEqual(merge_persistent([], 5, self.db), previous)
        with self.assertRaises(ValueError):
            merge_persistent([], 5, ":memory:")
        other = self.db.with_name("other.db")
        con = sqlite3.connect(other)
        try:
            con.execute("CREATE TABLE unrelated (n INTEGER)")
            con.commit()
        finally:
            con.close()
        before = other.read_bytes()
        with self.assertRaises(ValueError):
            merge_persistent([], 5, other)
        self.assertEqual(other.read_bytes(), before)

    def test_same_batch_in_two_cli_processes_opens_notifications_once(self):
        events = [self.event(i + 1, i) for i in range(11)]
        command = self.command(events)
        def start():
            return subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        with start() as a, start() as b:
            reports = []
            for proc in (a, b):
                output, errors = proc.communicate(timeout=15)
                self.assertEqual(proc.returncode, 0, errors)
                reports.append(json.loads(output))
        self.assertCountEqual([(r["unique"], r["notifications"], r["retries"])
                               for r in reports], [(11, 3, 0), (0, 0, 11)])
        for r in reports:
            self.assertEqual(r["groups"], merge_alerts(events, 5)["groups"])

    def test_cli_state_requires_merge_and_refuses_conflicting_input(self):
        self.assertFalse(self.db.exists())
        for flags in ([], ["--percent", "10"]):
            invalid = subprocess.run(self.cli + ["--state", str(self.db)] + flags,
                                     capture_output=True, timeout=10)
            self.assertEqual((invalid.returncode, invalid.stdout), (2, b""))
        self.assertFalse(self.db.exists())
        merge_persistent([self.event(1, 0)], 5, self.db)
        bad = subprocess.run(self.command([self.event(1, 1)]), capture_output=True, timeout=10)
        self.assertEqual((bad.returncode, bad.stdout), (2, b""))
        self.assertNotIn(b"Traceback", bad.stderr)

    def test_process_exit_during_uncommitted_batch(self):
        # Interrupt after a real insert, with the write transaction still open.
        first = self.event(1, 0)
        before = merge_persistent([first], 5, self.db)
        next_batch = [self.event(2, 4), self.event(3, 5)]
        worker = """
import json, mount, os, sys
append = mount._append_alert
def interrupt(*args):
    append(*args)
    os._exit(74)
mount._append_alert = interrupt
mount.merge_persistent(json.load(sys.stdin), 5, sys.argv[1])
"""
        stopped = subprocess.run([sys.executable, "-B", "-c", worker, str(self.db)],
                                 input=json.dumps(next_batch).encode(), cwd=Path(__file__).parent,
                                 capture_output=True, timeout=10)
        self.assertEqual(stopped.returncode, 74, stopped.stderr)
        recovered = merge_persistent([], 5, self.db)
        self.assertEqual(recovered["groups"], before["groups"])
        result = merge_persistent(next_batch, 5, self.db)
        self.assertEqual((result["unique"], result["notifications"]), (2, 1))
        self.assertEqual(result["groups"], merge_alerts([first] + next_batch, 5)["groups"])

    def test_receipts_and_pages_keep_the_original_group_ids(self):
        a, b = self.event(9, 0), self.event(9, 0, device="B")
        c, d = self.event(10, 4), self.event(11, 5)
        with patch("mount._snapshot", side_effect=AssertionError("unexpected full read")):
            self.assertEqual(merge_persistent([a, b, a], 5, self.db, receipt=True),
                             dict(received=3, unique=2, retries=1, notifications=2, cursor=2))
            first = read_changes(self.db, 0, 1)
            self.assertEqual(first, dict(changes=[dict(a, id=1, group_id=1)],
                                         next_cursor=1, has_more=True))
            # New data may arrive while the consumer is offline. A late retry
            # must not advance the cursor or appear in any subsequent page.
            self.assertEqual(merge_persistent([c, d, a], 5, self.db, receipt=True),
                             dict(received=3, unique=2, retries=1, notifications=1, cursor=4))
            self.assertEqual(merge_persistent([a, b, c, d], 5, self.db, receipt=True),
                             dict(received=4, unique=0, retries=4, notifications=0, cursor=4))
            page = read_changes(self.db, first["next_cursor"], 3)
            self.assertEqual(page, dict(changes=[dict(b, id=2, group_id=2),
                                                 dict(c, id=3, group_id=1),
                                                 dict(d, id=4, group_id=4)],
                                        next_cursor=4, has_more=False))
            self.assertEqual(read_changes(self.db, 4, 500),
                             dict(changes=[], next_cursor=4, has_more=False))
        self.assertEqual(merge_persistent([], 5, self.db)["groups"],
                         merge_alerts([a, b, c, d], 5)["groups"])

    def test_failed_batch_does_not_publish_a_partial_page(self):
        first = self.event(1, 0)
        merge_persistent([first], 5, self.db)
        before = read_changes(self.db, 0)
        with self.assertRaises(ValueError):
            merge_persistent([self.event(2, 4), self.event(1, 3)], 5, self.db, receipt=True)
        self.assertEqual(read_changes(self.db, 0), before)
        self.assertEqual(merge_persistent([self.event(2, 4)], 5, self.db, receipt=True)["cursor"], 2)
        self.assertEqual(read_changes(self.db, 1)["changes"][0]["group_id"], 1)

    def test_change_feed_rejects_invalid_bounds_and_unknown_stores(self):
        with self.assertRaises((ValueError, OSError, sqlite3.Error)):
            read_changes(self.db, 0)
        self.assertFalse(self.db.exists())
        self.db.touch()
        with self.assertRaises((ValueError, OSError, sqlite3.Error)):
            read_changes(self.db, 0)
        self.assertEqual(self.db.read_bytes(), b"")
        self.assertEqual(merge_persistent([], 5, self.db, receipt=True)["cursor"], 0)
        self.assertEqual(read_changes(self.db, 0), dict(changes=[], next_cursor=0, has_more=False))
        for value in (-1, 1, 2**64, 0.0, False, "0", None):
            with self.subTest(after=value), self.assertRaises(ValueError):
                read_changes(self.db, value)
        for value in (-1, 0, 501, 2**64, 1.0, True, "1", None):
            with self.subTest(limit=value), self.assertRaises(ValueError):
                read_changes(self.db, 0, value)

    def test_cli_resume_after_writer_exit_and_consumer_restart(self):
        rows = [self.event(i, i - 1) for i in range(1, 102)]
        write = self.command(rows) + ["--receipt"]
        feed = self.cli + ["--state", str(self.db), "--after"]
        def run(cmd):
            return json.loads(subprocess.check_output(cmd, timeout=10))

        self.assertEqual(run(write), dict(received=101, unique=101, retries=0,
                                          notifications=21, cursor=101))
        first = run(feed + ["0"])
        self.assertEqual((len(first["changes"]), first["next_cursor"], first["has_more"]),
                         (100, 100, True))
        self.assertEqual(run(write)["unique"], 0)
        last = run(feed + [str(first["next_cursor"]), "--limit", "1"])
        self.assertEqual(last, dict(changes=[dict(rows[-1], id=101, group_id=101)],
                                    next_cursor=101, has_more=False))
        self.assertEqual([r["id"] for r in first["changes"] + last["changes"]],
                         list(range(1, 102)))

    def test_cli_rejects_mixed_feed_modes_without_writing(self):
        args = self.command([self.event(1, 1)])[len(self.cli):]
        state = ["--state", str(self.db)]
        for options in (["--after", "0"], state + ["--after", "0"],
                        ["--percent", "5", "--receipt"], args[:-2] + ["--receipt"],
                        args + ["--after", "0"], args + ["--limit", "1"],
                        state + ["--after", "0", "--receipt"]):
            with self.subTest(options=options):
                result = subprocess.run(self.cli + options, capture_output=True, timeout=10)
                self.assertEqual((result.returncode, result.stdout), (2, b""))
                self.assertNotIn(b"Traceback", result.stderr)
                self.assertFalse(self.db.exists())

    def test_short_tail_and_receipt_avoid_linear_scans(self):
        # Count SQLite VM instructions, independent of wall time or cache warmth.
        # OFFSET or scanning the entire history would visit at least 8,000 rows.
        n = 8000
        merge_persistent([self.event(i, i) for i in range(1, n + 1)], 5, self.db, receipt=True)
        replica = self.db.with_name("replica.db")
        for _ in range(n // 500):
            mount.sync_page(self.db, replica, 500)
        connect = sqlite3.connect
        ticks = []
        def instrument(*args, **kwargs):
            conn = connect(*args, **kwargs)
            conn.set_progress_handler(lambda: ticks.append(1) or 0, 100)
            return conn

        with patch("mount.sqlite3.connect", side_effect=instrument):
            result = merge_persistent([self.event(n+1, n+1)], 5, self.db, receipt=True)
            self.assertEqual(result["cursor"], n+1)
            self.assertLess(len(ticks), 50)
            ticks.clear()
            self.assertEqual(read_changes(self.db, n-1, 1)["next_cursor"], n)
            self.assertLess(len(ticks), 50)
            ticks.clear()
            self.assertEqual(mount.sync_page(self.db, replica, 1),
                             dict(before=n, after=n+1, applied=1, has_more=False))
            self.assertLess(len(ticks), 50)
            ticks.clear()
            merge_persistent([], 5, self.db)
            self.assertGreater(len(ticks), 50)


class ReplicaTests(unittest.TestCase):
    event = staticmethod(MergeAlertTests.event)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "source #1.db"
        self.replica = Path(tmp.name) / "local copy.db"
        self.cli = [sys.executable, "-B", str(Path(__file__).with_name("mount.py"))]
        self.command = self.cli + ["--state", str(self.db), "--replica", str(self.replica)]
        # The third event extends the first group across another stream.
        self.rows = [self.event(9, 0), self.event(9, 0, device="B"),
                     self.event(10, 4), self.event(11, 5)]
        self.expected = [dict(row, id=i, group_id=group)
                         for i, (row, group) in enumerate(zip(self.rows, [1, 2, 1, 4]), 1)]

    def assertReplica(self, cursor):
        # Inspect persisted data from a new connection, before any recovery sync.
        self.assertTrue(self.replica.is_file())
        with closing(sqlite3.connect(self.replica)) as conn:
            self.assertEqual(conn.execute("SELECT source,cursor FROM checkpoint").fetchall(),
                             [(str(self.db.resolve()), cursor)])
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT id,group_id,device,session,activity,seq,second FROM events ORDER BY id")
            self.assertEqual([dict(row) for row in rows], self.expected[:cursor])

    def sync_cli(self, *args):
        return json.loads(subprocess.check_output(self.command + list(args), timeout=10))

    def test_empty_feed_then_interleaved_groups_retries_and_idle_poll(self):
        merge_persistent([], 5, self.db)
        self.assertEqual(mount.sync_page(self.db, self.replica),
                         dict(before=0, after=0, applied=0, has_more=False))
        self.assertReplica(0)
        merge_persistent(self.rows[:2], 5, self.db)
        self.assertEqual(self.sync_cli("--limit", "1"),
                         dict(before=0, after=1, applied=1, has_more=True))
        self.assertReplica(1)
        merge_persistent(self.rows, 5, self.db)
        source = self.db.read_bytes()
        with patch("mount.read_changes", wraps=read_changes) as feed:
            self.assertEqual(mount.sync_page(self.db, self.replica, 2),
                             dict(before=1, after=3, applied=2, has_more=True))
            feed.assert_called_once()
        self.assertReplica(3)
        self.assertEqual(self.sync_cli(), dict(before=3, after=4, applied=1, has_more=False))
        self.assertEqual(self.sync_cli(), dict(before=4, after=4, applied=0, has_more=False))
        self.assertReplica(4)
        self.assertEqual(self.db.read_bytes(), source)

    def run_worker(self, script, code):
        stopped = subprocess.run([sys.executable, "-B", "-c", script, str(self.db),
                                  str(self.replica)], cwd=Path(__file__).parent,
                                 capture_output=True, timeout=10)
        self.assertEqual((stopped.returncode, stopped.stdout), (code, b""), stopped.stderr)

    def test_exit_after_first_insert_rolls_back_the_entire_page(self):
        merge_persistent(self.rows, 5, self.db)
        self.sync_cli("--limit", "1")
        self.run_worker("""
import mount, os, sys
apply = mount._apply_change
def interrupt(conn, change):
    apply(conn, change)
    assert conn.execute("SELECT id FROM events ORDER BY id").fetchall() == [(1,), (2,)]
    os._exit(74)
mount._apply_change = interrupt
mount.sync_page(sys.argv[1], sys.argv[2], 3)
""", 74)
        self.assertReplica(1)
        self.assertEqual(self.sync_cli(), dict(before=1, after=4, applied=3, has_more=False))
        self.assertReplica(4)

    def test_lost_reply_after_commit_resumes_at_next_event(self):
        merge_persistent(self.rows, 5, self.db)
        self.run_worker("""
import mount, os, sys
mount.sync_page(sys.argv[1], sys.argv[2], 2)
os._exit(73)
""", 73)
        self.assertReplica(2)
        self.assertEqual(self.sync_cli(), dict(before=2, after=4, applied=2, has_more=False))
        self.assertReplica(4)

    def test_two_cli_processes_share_one_checkpoint(self):
        merge_persistent(self.rows, 5, self.db)
        def start():
            return subprocess.Popen(self.command + ["--limit", "2"],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        with start() as a, start() as b:
            reports = []
            for proc in (a, b):
                output, errors = proc.communicate(timeout=15)
                self.assertEqual(proc.returncode, 0, errors)
                reports.append(json.loads(output))
        self.assertCountEqual(reports, [dict(before=0, after=2, applied=2, has_more=True),
                                        dict(before=2, after=4, applied=2, has_more=False)])
        self.assertReplica(4)

    def test_default_limit_and_bounds(self):
        merge_persistent([self.event(i, i) for i in range(1, 601)], 5, self.db, receipt=True)
        self.assertEqual(self.sync_cli(), dict(before=0, after=100, applied=100, has_more=True))
        for limit in (-1, 0, 501, True, 1.0, "1", None):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                mount.sync_page(self.db, self.replica, limit)
        self.assertEqual(mount.sync_page(self.db, self.replica, 500),
                         dict(before=100, after=600, applied=500, has_more=False))

    def test_rejects_switched_source_and_restore_behind_checkpoint(self):
        merge_persistent(self.rows[:1], 5, self.db)
        earlier = self.db.read_bytes()
        merge_persistent(self.rows[1:], 5, self.db)
        mount.sync_page(self.db, self.replica, 2)
        other = self.db.with_name("other.db")
        other.write_bytes(self.db.read_bytes())
        with self.assertRaises(ValueError):
            mount.sync_page(other, self.replica)
        self.assertReplica(2)
        self.db.write_bytes(earlier)
        with self.assertRaises(ValueError):
            mount.sync_page(self.db, self.replica)
        self.assertReplica(2)
        # The new history is now long enough but conflicts at the checkpoint.
        merge_persistent([self.event(9, 0, device="C"), *self.rows[2:]], 5, self.db)
        with self.assertRaises(ValueError):
            mount.sync_page(self.db, self.replica)
        self.assertReplica(2)
        self.db.write_bytes(other.read_bytes())
        self.assertEqual(mount.sync_page(self.db, self.replica),
                         dict(before=2, after=4, applied=2, has_more=False))
        self.assertReplica(4)

    def test_rejects_missing_source_unsafe_paths_and_foreign_target(self):
        with self.assertRaises((ValueError, OSError, sqlite3.Error)):
            mount.sync_page(self.db, self.replica)
        self.assertFalse(self.db.exists())
        merge_persistent(self.rows, 5, self.db)
        source = self.db.read_bytes()
        for target in (self.db, ":memory:", "file:temp?mode=memory", "", None):
            with self.subTest(target=target), self.assertRaises(ValueError):
                mount.sync_page(self.db, target)
        self.assertEqual(self.db.read_bytes(), source)
        with closing(sqlite3.connect(self.replica)) as conn:
            conn.execute("CREATE TABLE events(id INTEGER PRIMARY KEY)")
            conn.execute("INSERT INTO events VALUES (55)")
            conn.commit()
        before = self.replica.read_bytes()
        with self.assertRaises(ValueError):
            mount.sync_page(self.db, self.replica)
        self.assertEqual(self.replica.read_bytes(), before)

    def test_rejects_sqlite_sidecar_collisions_in_both_directions(self):
        for suffix in ("-journal", "-wal", "-shm", "-WaL"):
            for reverse in (False, True):
                with self.subTest(suffix=suffix, reverse=reverse):
                    base = self.db.with_name(f"ledger{suffix}-{reverse}.db")
                    sidecar = Path(str(base) + suffix)
                    source, target = (sidecar, base) if reverse else (base, sidecar)
                    merge_persistent(self.rows, 5, source)
                    before = source.read_bytes()
                    with self.assertRaises(ValueError):
                        mount.sync_page(source, target)
                    self.assertEqual(source.read_bytes(), before)
                    self.assertFalse(target.exists())

    def test_inconsistent_or_missing_checkpoint_never_restarts_silently(self):
        merge_persistent(self.rows, 5, self.db)
        mount.sync_page(self.db, self.replica, 2)
        for sql in ("UPDATE checkpoint SET cursor=1", "UPDATE checkpoint SET cursor=3",
                    "DELETE FROM checkpoint"):
            with self.subTest(sql=sql):
                with closing(sqlite3.connect(self.replica)) as conn:
                    conn.execute(sql)
                    conn.commit()
                before = self.replica.read_bytes()
                with self.assertRaises(ValueError):
                    mount.sync_page(self.db, self.replica)
                self.assertEqual(self.replica.read_bytes(), before)

    def test_cli_requires_state_and_rejects_mixed_modes_without_writing(self):
        merge_persistent(self.rows, 5, self.db)
        before = self.db.read_bytes()
        state = ["--state", str(self.db)]
        for flags in ([], state + ["--after", "0"], state + ["--percent", "20"],
                      state + ["--events", str(self.db), "--merge-window", "5"],
                      state + ["--receipt"], state + ["--limit", "0"],
                      state + ["--limit", "501"]):
            with self.subTest(flags=flags):
                result = subprocess.run(self.cli + ["--replica", str(self.replica)] + flags,
                                        capture_output=True, timeout=10)
                self.assertEqual((result.returncode, result.stdout), (2, b""), result.stderr)
                self.assertNotIn(b"Traceback", result.stderr)
                self.assertFalse(self.replica.exists())
        self.assertEqual(self.db.read_bytes(), before)


class _AuditFixture(unittest.TestCase):
    event = staticmethod(MergeAlertTests.event)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "source #1.db"
        self.replica = self.root / "copy %1.db"
        self.cli = [sys.executable, "-B", str(Path(__file__).with_name("mount.py"))]
        self.flags = ["--state", str(self.db), "--audit-replica", str(self.replica)]
        self.rows = [self.event(10 * i, t, device="private_device", session="private_session")
                     for i, t in enumerate((0, 2, 4, 5), 1)]
        merge_persistent(self.rows, 5, self.db)
        mount.sync_page(self.db, self.replica)

    @staticmethod
    def edit(path, sql, params=()):
        with closing(sqlite3.connect(path)) as conn:
            conn.execute(sql, params)
            conn.commit()

    def files(self):
        return {p.name: p.read_bytes() for p in self.root.iterdir()}

    def assertRejected(self, flags):
        before = self.files()
        result = subprocess.run(self.cli + flags, capture_output=True, timeout=10)
        self.assertEqual((result.returncode, result.stdout), (2, b""), result.stderr)
        for value in (b"Traceback", b"private_device", b"private_session", str(self.root).encode()):
            self.assertNotIn(value, result.stderr)
        self.assertEqual(self.files(), before)


class ReplicaAuditTests(_AuditFixture):
    def assertReport(self, status, cursor, head, checked, first_bad_id=None, reason=None):
        before = self.files()
        expected = dict(status=status, cursor=cursor, head=head, checked=checked,
                        first_bad_id=first_bad_id, reason=reason)
        self.assertEqual(mount.audit_replica(self.db, self.replica), expected)
        result = subprocess.run(self.cli + self.flags, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 3 if status == "DIVERGED" else 0, result.stderr)
        self.assertEqual(result.stderr, b"")
        self.assertEqual(json.loads(result.stdout), expected)
        self.assertEqual(self.files(), before)

    def test_empty_then_partial_and_complete_without_advancing_progress(self):
        self.db.unlink()
        self.replica.unlink()
        merge_persistent([], 5, self.db)
        mount.sync_page(self.db, self.replica)
        self.assertReport("MATCH", 0, 0, 0)
        merge_persistent(self.rows, 5, self.db)
        self.assertReport("BEHIND", 0, 4, 0)
        mount.sync_page(self.db, self.replica, 2)
        self.assertReport("BEHIND", 2, 4, 2)
        self.assertEqual(mount.sync_page(self.db, self.replica)["applied"], 2)
        self.assertReport("MATCH", 4, 4, 4)

    def test_rebuilt_source_same_path_head_and_last_event(self):
        self.db.unlink()
        changed = [self.rows[0], dict(self.rows[1], second=3), *self.rows[2:]]
        merge_persistent(changed, 5, self.db)
        # The normal page reader checks only the boundary and accepts this history.
        self.assertEqual(mount.sync_page(self.db, self.replica)["applied"], 0)
        self.assertReport("DIVERGED", 4, 4, 1, 2, "CHANGED")

    def test_each_payload_column_and_group_id_can_diverge_independently(self):
        original = self.replica.read_bytes()
        for name, value in (("device", "other_device"), ("session", "other_session"),
                            ("activity", "walk"), ("seq", 21), ("second", 3), ("group_id", 2)):
            with self.subTest(column=name):
                self.replica.write_bytes(original)
                self.edit(self.replica, f"UPDATE events SET {name}=? WHERE id=2", (value,))
                self.assertReport("DIVERGED", 4, 4, 1, 2, "CHANGED")

    def test_first_gap_wins_over_later_changes_and_unsynced_tail(self):
        merge_persistent([self.event(50, 7)], 5, self.db)
        self.edit(self.replica, "UPDATE events SET second=6 WHERE id=4")
        self.assertReport("DIVERGED", 4, 5, 3, 4, "CHANGED")
        self.edit(self.replica, "DELETE FROM events WHERE id=2")
        self.assertReport("DIVERGED", 4, 5, 1, 2, "MISSING")
        # Equal row counts and equal tail IDs do not imply matching ID sets.
        self.edit(self.db, "DELETE FROM alerts WHERE id=3")
        self.assertReport("DIVERGED", 4, 5, 1, 2, "MISSING")

    def test_extra_inside_history_and_sparse_matching_ids(self):
        self.edit(self.db, "DELETE FROM alerts WHERE id=2")
        self.assertReport("DIVERGED", 4, 4, 1, 2, "EXTRA")
        self.edit(self.replica, "DELETE FROM events WHERE id=2")
        self.assertReport("MATCH", 4, 4, 3)
        self.edit(self.replica, "UPDATE events SET second=6 WHERE id=4")
        self.assertReport("DIVERGED", 4, 4, 2, 4, "CHANGED")

    def test_restore_to_an_earlier_head_reports_first_extra_row(self):
        self.edit(self.db, "DELETE FROM alerts WHERE id>2")
        self.assertReport("DIVERGED", 4, 2, 2, 3, "EXTRA")
        self.edit(self.db, "DELETE FROM alerts")
        self.assertReport("DIVERGED", 4, 0, 0, 1, "EXTRA")

    def test_invalid_checkpoint_is_an_error_and_is_never_repaired(self):
        original = self.replica.read_bytes()
        for sql in ("DELETE FROM checkpoint", "INSERT INTO checkpoint SELECT * FROM checkpoint",
                    "UPDATE checkpoint SET cursor=3", "UPDATE checkpoint SET cursor=5",
                    "UPDATE checkpoint SET cursor='bad'", "UPDATE checkpoint SET cursor=-1",
                    "DELETE FROM events WHERE id=4"):
            with self.subTest(sql=sql):
                self.replica.write_bytes(original)
                self.edit(self.replica, sql)
                before = self.files()
                with self.assertRaises(ValueError):
                    mount.audit_replica(self.db, self.replica)
                self.assertEqual(self.files(), before)
                self.assertRejected(self.flags)

    def test_missing_wrong_or_uninitialized_files_never_created_or_changed(self):
        missing = self.root / "missing.db"
        other = self.root / "other.db"
        other.write_bytes(self.db.read_bytes())
        empty = self.root / "empty.db"
        empty.touch()
        for source, target in ((other, self.replica), (missing, self.replica),
                               (self.db, missing), (self.db, empty), (self.db, self.db),
                               (self.db, other), (self.replica, self.db)):
            with self.subTest(source=source, target=target):
                before = self.files()
                with self.assertRaises((ValueError, sqlite3.Error, OSError)):
                    mount.audit_replica(source, target)
                self.assertEqual(self.files(), before)
                self.assertRejected(["--state", str(source), "--audit-replica", str(target)])
        for path in (None, "", ":memory:", "file:temp?mode=memory"):
            with self.subTest(path=path):
                with self.assertRaises(ValueError):
                    mount.audit_replica(self.db, path)
                with self.assertRaises(ValueError):
                    mount.audit_replica(path, self.replica)

    def test_cli_requires_state_and_forbids_other_modes_or_options(self):
        self.assertRejected(self.flags[2:])
        for extra in (["--limit", "100"], ["--receipt"], ["--after", "0"],
                      ["--percent", "0"], ["--merge-window", "0"], ["--frame", "x90"],
                      ["--replica", str(self.root / "new.db")], ["--events", str(self.db)]):
            with self.subTest(extra=extra):
                self.assertRejected(self.flags + extra)

    def test_streaming_stops_at_first_difference_and_both_files_open_read_only(self):
        merge_persistent([self.event(i, i) for i in range(1, 1001)], 5, self.db, receipt=True)
        for _ in range(2):
            mount.sync_page(self.db, self.replica, 500)
        self.edit(self.replica, "UPDATE events SET second=1000 WHERE id=1003")
        self.assertReport("DIVERGED", 1004, 1004, 1002, 1003, "CHANGED")
        self.edit(self.replica, "UPDATE events SET second=1 WHERE id=1")
        connect = sqlite3.connect
        opened = []
        fetched = []

        def count_row(cursor, row):
            if len(row) == 7:
                fetched.append(row[0])
            return row

        def instrument(path, **kwargs):
            self.assertTrue(kwargs.get("uri"))
            self.assertIn("mode=ro", path)
            opened.append(path)
            conn = connect(path, **kwargs)
            conn.row_factory = count_row
            return conn

        with patch("mount.sqlite3.connect", side_effect=instrument):
            self.assertEqual(mount.audit_replica(self.db, self.replica),
                             dict(status="DIVERGED", cursor=1004, head=1004, checked=0,
                                  first_bad_id=1, reason="CHANGED"))
        self.assertEqual(len(opened), 2)
        self.assertLess(len(fetched), 10)  # Allows the checkpoint's own last-row lookup.

    def test_wal_writers_between_snapshots_and_during_source_scan(self):
        # WAL lets independent writes commit while the audit holds read transactions.
        for path in (self.db, self.replica):
            with closing(sqlite3.connect(path)) as conn:
                self.assertEqual(conn.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
        check_store = mount._check_store

        def interleave(conn):
            # Target position is already pinned. Advance both files before the first
            # source read, then change an older row after the source snapshot is pinned.
            with patch("mount._check_store", check_store):
                merge_persistent([self.event(50, 6)], 5, self.db)
                mount.sync_page(self.db, self.replica)
            check_store(conn)
            self.edit(self.db, "UPDATE alerts SET second=3 WHERE id=2")

        with patch("mount._check_store", side_effect=interleave):
            self.assertEqual(mount.audit_replica(self.db, self.replica),
                             dict(status="BEHIND", cursor=4, head=5, checked=4,
                                  first_bad_id=None, reason=None))
        self.assertEqual(mount.audit_replica(self.db, self.replica),
                         dict(status="DIVERGED", cursor=5, head=5, checked=1,
                              first_bad_id=2, reason="CHANGED"))


class CutoverTests(_AuditFixture):
    def assertDecision(self, plan, blockers, status, cursor, head, checked,
                       first_bad_id=None, reason=None):
        before = self.files()
        expected = dict(status=status, cursor=cursor, head=head, checked=checked,
                        first_bad_id=first_bad_id, reason=reason, expected_head=plan,
                        decision="HOLD" if blockers else "PASS", blockers=blockers)
        self.assertEqual(mount.check_cutover(self.db, self.replica, plan), expected)
        result = subprocess.run(self.cli + self.flags + ["--expect-head", str(plan)],
                                capture_output=True, timeout=10)
        code = 3 if status == "DIVERGED" else (4 if blockers else 0)
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertEqual(result.stderr, b"")
        self.assertEqual(json.loads(result.stdout), expected)
        self.assertEqual(self.files(), before)

    def test_append_then_catch_up_requires_a_new_plan(self):
        self.assertDecision(4, [], "MATCH", 4, 4, 4)
        merge_persistent([self.event(50, 6)], 5, self.db)
        # An ordinary audit accepts an intact prefix. Cutover requires the whole ledger.
        ordinary = subprocess.run(self.cli + self.flags, capture_output=True, timeout=10)
        self.assertEqual(ordinary.returncode, 0, ordinary.stderr)
        self.assertEqual(json.loads(ordinary.stdout),
                         dict(status="BEHIND", cursor=4, head=5, checked=4,
                              first_bad_id=None, reason=None))
        self.assertDecision(4, ["HEAD_CHANGED", "BEHIND"], "BEHIND", 4, 5, 4)
        self.assertDecision(5, ["BEHIND"], "BEHIND", 4, 5, 4)
        self.assertEqual(mount.sync_page(self.db, self.replica)["applied"], 1)
        self.assertDecision(4, ["HEAD_CHANGED"], "MATCH", 5, 5, 5)
        self.assertDecision(5, [], "MATCH", 5, 5, 5)

    def test_head_is_the_last_id_even_when_fewer_rows_were_checked(self):
        self.edit(self.db, "DELETE FROM alerts WHERE id=2")
        self.edit(self.replica, "DELETE FROM events WHERE id=2")
        self.assertDecision(4, [], "MATCH", 4, 4, 3)
        self.assertDecision(3, ["HEAD_CHANGED"], "MATCH", 4, 4, 3)
        self.assertDecision(2**63 - 1, ["HEAD_CHANGED"], "MATCH", 4, 4, 3)

    def test_divergence_keeps_the_first_difference_and_exit_code(self):
        self.edit(self.replica, "UPDATE events SET second=3 WHERE id=2")
        self.assertDecision(4, ["DIVERGED"], "DIVERGED", 4, 4, 1, 2, "CHANGED")
        merge_persistent([self.event(50, 6)], 5, self.db)
        self.assertDecision(4, ["DIVERGED", "HEAD_CHANGED"], "DIVERGED", 4, 5,
                            1, 2, "CHANGED")

    def test_empty_match_and_zero_progress_are_distinct(self):
        self.db.unlink()
        self.replica.unlink()
        merge_persistent([], 5, self.db)
        mount.sync_page(self.db, self.replica)
        self.assertDecision(0, ["EMPTY"], "MATCH", 0, 0, 0)
        self.assertDecision(4, ["HEAD_CHANGED", "EMPTY"], "MATCH", 0, 0, 0)
        merge_persistent(self.rows, 5, self.db)
        self.assertDecision(4, ["BEHIND"], "BEHIND", 0, 4, 0)

    def test_wal_append_during_audit_uses_one_snapshot_for_the_decision(self):
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
        check = mount._check_store

        def append_after_snapshot(conn):
            check(conn)
            with patch("mount._check_store", check):
                merge_persistent([self.event(50, 6)], 5, self.db)

        with patch("mount._check_store", side_effect=append_after_snapshot), \
                patch("mount.audit_replica", wraps=mount.audit_replica) as audit:
            result = mount.check_cutover(self.db, self.replica, 4)
            audit.assert_called_once_with(self.db, self.replica)
        self.assertEqual(result, dict(status="MATCH", cursor=4, head=4, checked=4,
                                      first_bad_id=None, reason=None, expected_head=4,
                                      decision="PASS", blockers=[]))
        # WAL readers can change shared-memory read marks. Check the new snapshot.
        self.assertEqual(mount.check_cutover(self.db, self.replica, 4),
                         dict(status="BEHIND", cursor=4, head=5, checked=4,
                              first_bad_id=None, reason=None, expected_head=4,
                              decision="HOLD", blockers=["HEAD_CHANGED", "BEHIND"]))

    def test_invalid_plans_rejected_before_audit(self):
        with patch("mount.audit_replica") as audit:
            for plan in (True, False, "4", 4.0, None, -1, 2**63):
                with self.subTest(plan=plan), self.assertRaises(ValueError):
                    mount.check_cutover(self.db, self.replica, plan)
            audit.assert_not_called()
        for value in ("", " 4", "4 ", "-1", "+4", "4.0", "4_0", "４", str(2**63),
                      "private_device", "9" * 5000):
            with self.subTest(value=value):
                self.assertRejected(self.flags + ["--expect-head", value])
        for repeated in (["--expect-head=4"], self.flags[:2], self.flags[2:]):
            with self.subTest(repeated=repeated):
                self.assertRejected(self.flags + ["--expect-head", "4"] + repeated)

    def test_ordinary_audit_retains_last_path_behavior(self):
        missing = str(self.root / "missing.db")
        before = self.files()
        args = ["--state", missing, "--audit-replica", missing] + self.flags
        result = subprocess.run(self.cli + args, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout),
                         dict(status="MATCH", cursor=4, head=4, checked=4,
                              first_bad_id=None, reason=None))
        self.assertEqual(self.files(), before)

    def test_mixed_modes_cannot_write_or_create_files(self):
        events = self.root / "events.json"
        events.write_text(json.dumps([self.event(50, 6)]), encoding="utf-8")
        state = self.flags[:2]
        for flags in (self.flags[2:], self.flags + ["--limit", "1"],
                      self.flags + ["--receipt"], ["--percent", "0"],
                      state + ["--after", "0"], state + ["--replica", str(self.root / "new.db")],
                      state + ["--events", str(events), "--merge-window", "5"]):
            with self.subTest(flags=flags):
                self.assertRejected(flags + ["--expect-head", "0"])

    def test_bad_checkpoint_and_missing_replica_never_repaired_or_disclosed(self):
        flags = self.flags + ["--expect-head", "4"]
        self.edit(self.replica, "DELETE FROM checkpoint")
        self.assertRejected(flags)
        self.replica.unlink()
        self.assertRejected(flags)
