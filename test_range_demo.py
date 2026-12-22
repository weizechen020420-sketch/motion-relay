"""Exercise the public command and both views of the portable decision."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parent


class RangeDemoTests(unittest.TestCase):
    def invoke(self, code, *limits):
        run = subprocess.run([sys.executable, "-B", str(ROOT/"range_demo.py"),
                              "--limits", *map(str, limits)], capture_output=True,
                             text=True, timeout=10)
        self.assertEqual(run.returncode, code, run.stderr)
        if code == 2:
            self.assertNotIn("Traceback", run.stderr)
            self.assertEqual(run.stdout, "")
            return
        return json.loads(run.stdout)

    def test_shortfall_differs_from_value_of_information(self):
        for slots in [558, 579, 580]:
            out = self.invoke(int(slots < 580), 100, 200, slots, 66, 30)
            self.assertEqual(out["shortfall"], 580-slots)
            self.assertEqual(out["extra"], 22)
            self.assertEqual(out["fits"], slots == 580)
            self.assertEqual(out["lightest_fixed"], ["margin", .25])

    def test_no_solution_has_no_numeric_gap(self):
        out = self.invoke(1, 603, 604, 839, 66, 18)
        for key in ("shortfall", "extra", "fixed_minimum", "informed_minimum", "lightest_fixed"):
            self.assertIsNone(out[key])

    def test_reject_bad_forecast(self):
        self.invoke(2, 200, 100, 580, 66, 30)
        self.invoke(2, 0, 840, 580, 66, 30)

    def test_portable_switch(self):
        page = (ROOT/"tour.html").read_text("utf-8")
        self.assertIn('#freeze:not(:checked)~#decision .fixed', page)
        self.assertIn('#freeze:checked~#decision .free', page)
        block = page.split('<section class="advance"')[1].split('</section>')[0]
        self.assertIn('id="freeze" aria-controls="decision"', block)
        self.assertIn('for="freeze"', block)
        free, fixed = block.split('<div class="fixed">')
        for word in ("558 slots", "558 个名额", "100–200", "上限改为 30"):
            self.assertIn(word, free)
        for word in ("580 slots", "580 个名额", "还差 22", "short by 22"):
            self.assertIn(word, fixed)
