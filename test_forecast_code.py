"""AI-assisted offline checks of MR1 transcription and simulated handoff comparisons."""
import json
from pathlib import Path
import subprocess
import unittest


def checked(body):
    # Evaluate the polynomial directly to avoid sharing the JS recurrence.
    value = sum(ord(ch) * 31**i for i, ch in enumerate(reversed(body))) % 97
    return f"{body}-{value:02}"


DRIVER = """
const input = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const results = input.items.map(item => {
    try {
        const out = input.decode ? decodeCase(item) : encodeCase(item);
        return {value:out};
    } catch (error) {
        return {rejected:true};
    }
});
process.stdout.write(JSON.stringify(results));
"""


class HandoffCodeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.program = Path(__file__).with_name("forecast_code.js").read_text("utf-8")

    def check_cases(self, items, expected=None, *, decode=True):
        run = subprocess.run(["node", "-e", self.program + "\n" + DRIVER],
                             input=json.dumps(dict(items=items, decode=decode)),
                             text=True, capture_output=True, timeout=10)
        self.assertEqual(run.returncode, 0, run.stderr[:500])
        results = json.loads(run.stdout)
        self.assertEqual(len(results), len(items))
        for i, result in enumerate(results):
            target = {"rejected": True} if expected is None else {"value": expected[i]}
            self.assertEqual(result, target, repr(items[i])[:80])

    def test_known_code_preserves_leading_checksum_zero(self):
        values = [[100, 200, 558, 66, 30, 133]]
        codes = ["MR1-100-200-558-66-30-133-09"]
        self.check_cases(values, codes, decode=False)
        self.check_cases(codes, values)

    def test_group_extremes_and_every_slider_position(self):
        values = [[0] * 6, [839] * 6, [134, 134, 425, 66, 18, 134],
                  [603, 604, 839, 66, 18, 604], [100, 200, 580, 66, 30, 200]]
        values.extend([0, 839, 839-n, n, 18, n] for n in range(840))
        codes = [checked("MR1-" + "-".join(map(str, row))) for row in values]
        self.check_cases(values, codes, decode=False)
        self.check_cases(codes, values)

    def test_each_single_digit_substitution_fails(self):
        original = "MR1-100-200-558-66-30-133-09"
        edits = [original[:i] + digit + original[i+1:]
                 for i, ch in enumerate(original) if ch.isdigit()
                 for digit in "0123456789" if digit != ch]
        self.check_cases(edits)

    def test_valid_check_digits_cannot_override_invalid_fields(self):
        invalid = ["MR2-0-839-0-0-0-0", "MR1-0-839-0-0-0", "MR1-0-839-0-0-0-0-0",
                   "MR1-200-100-0-0-0-150", "MR1-10-20-0-0-0-9", "MR1-10-20-0-0-0-21"]
        for idx in range(6):
            for word in ("00", "01", "840", "-1", "+0", "0.0", "1e0", " 0", "", "０"):
                row = ["0", "839", "0", "0", "0", "0"]
                row[idx] = word
                invalid.append("MR1-" + "-".join(row))
        self.check_cases([checked(body) for body in invalid])

    def test_reject_noncanonical_text_and_types(self):
        code = "MR1-100-200-558-66-30-133-09"
        bad = [None, True, 0, {}, [code], "", code[:-2]+"9", code+"0", code[:-2]+"97",
               code.lower(), code.replace("-", "–"), code + code]
        for suffix in (" ", "\t", "\r", "\n", "\r\n", "\0", "\u200b", "\u2028"):
            bad.extend([code+suffix, suffix+code])
        self.check_cases(bad)

    def test_encoder_rejects_malformed_inputs(self):
        bad = [None, {}, "123456", [], [0]*5, [0]*7, [5, 1, 0, 0, 0, 2],
               [1, 4, 0, 0, 0, 0], [1, 4, 0, 0, 0, 5]]
        for i in range(6):
            for value in (True, False, None, "0", 1.5, -1, 840):
                row = [0, 839, 0, 0, 0, 5]
                row[i] = value
                bad.append(row)
        self.check_cases(bad, decode=False)


class HandoffComparisonTests(unittest.TestCase):
    base = [100, 200, 558, 66, 30, 133]

    @classmethod
    def setUpClass(cls):
        from capacity import _rows
        folder = Path(__file__).resolve().parent
        report = json.loads((folder / "open_set.json").read_text("utf-8"))
        cls.rows = list(_rows(report))
        cls.program = "\n".join((folder / name).read_text("utf-8")
                                for name in ("forecast.js", "forecast_code.js")) + """
const {rows, pairs} = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
rows.forEach(Object.freeze);
Object.freeze(rows);
const output = pairs.map(([local, incoming]) => {
    try { return compareCase(rows, local, incoming); }
    catch (e) {
        if (e instanceof RangeError || e instanceof TypeError) return "rejected";
        throw e;
    }
});
process.stdout.write(JSON.stringify(output));
"""

    @staticmethod
    def code(values):
        return checked("MR1-" + "-".join(map(str, values)))

    def run_pairs(self, *pairs):
        run = subprocess.run(["node", "-e", self.program],
                             input=json.dumps(dict(rows=self.rows, pairs=pairs)),
                             text=True, capture_output=True, timeout=10)
        self.assertEqual(run.returncode, 0, run.stderr[:500])
        return json.loads(run.stdout)

    def test_relaxed_limit_can_hide_shortfall(self):
        # Fixed expected values independently checked with the Python planner.
        other = [100, 200, 558, 70, 30, 133]
        result, = self.run_pairs((self.code(self.base), self.code(other)))
        current = dict(values=self.base, minimum=580, shortfall=22)
        self.assertEqual(result, dict(local=current, held=current, changed=[3], relaxed=[3],
                                      incoming=dict(values=other, minimum=454, shortfall=0)))

    def test_held_recomputes_new_mix_and_budget_under_both_old_caps(self):
        original = [134, 134, 425, 66, 18, 134]
        other = [603, 604, 785, 65, 19, 604]
        result, = self.run_pairs((self.code(original), self.code(other)))
        self.assertEqual(result["changed"], list(range(6)))
        self.assertEqual(result["relaxed"], [4])
        self.assertEqual(result["local"], dict(values=original, minimum=425, shortfall=0))
        self.assertEqual(result["incoming"], dict(values=other, minimum=786, shortfall=1))
        self.assertEqual(result["held"], dict(values=[603, 604, 785, 66, 18, 604],
                                              minimum=None, shortfall=None))

    def test_same_code_and_preview_without_local(self):
        code = self.code(self.base)
        same, preview = self.run_pairs((code, code), ("", code))
        current = dict(values=self.base, minimum=580, shortfall=22)
        self.assertEqual(same, dict(local=current, incoming=current, held=current,
                                    changed=[], relaxed=[]))
        self.assertEqual(preview, dict(local=None, incoming=current, held=None,
                                       changed=[], relaxed=[]))

    def test_invalid_codes_do_not_fall_back_to_preview(self):
        valid = self.code(self.base)
        pairs = [(valid, ""), ("", "")]
        for invalid in (None, False, 0, " ", valid[:-1]+"8", checked("MR1-1-3-2-1-1-4")):
            pairs.extend([(invalid, valid), (valid, invalid), ("", invalid)])
        self.assertEqual(self.run_pairs(*pairs), ["rejected"] * len(pairs))
