"""Check the portable HTML and simulate contradictory source records."""
from html.parser import HTMLParser
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tour import ROOT, build


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.nodes = []

    def handle_starttag(self, tag, attrs):
        self.nodes.append((tag, dict(attrs)))

    def elements(self, tag):
        return [attrs for name, attrs in self.nodes if name == tag]


class TourPage(unittest.TestCase):
    def setUp(self):
        self.doc = build()
        self.page = Page()
        self.page.feed(self.doc)
        self.page.close()

    def test_single_file_without_runtime_dependencies(self):
        self.assertEqual(self.doc.encode(), (ROOT / "tour.html").read_bytes())
        for tag, attrs in self.page.nodes:
            self.assertNotIn(tag, ("script", "iframe", "link", "form", "object", "embed"))
            self.assertNotIn("src", attrs)
            self.assertFalse(any(k.startswith("on") for k in attrs))
            if "href" in attrs:
                self.assertEqual(tag, "a")
                self.assertTrue(attrs["href"].startswith(("#", "https://github.com/weizechen020420-sketch/motion-relay",
                                                        "https://archive.ics.uci.edu/dataset/283/")))
        self.assertNotIn("url(", self.doc.lower())
        self.assertNotIn("@import", self.doc.lower())

    def test_navigation_and_bilingual_controls(self):
        ids = [attrs["id"] for _, attrs in self.page.nodes if "id" in attrs]
        self.assertEqual(len(ids), len(set(ids)))
        targets = [a["href"][1:] for a in self.page.elements("a") if a["href"].startswith("#")]
        self.assertEqual(targets, ["mix", "capacity", "wire", "incidents"])
        self.assertEqual(targets, [node["id"] for node in self.page.elements("article")])
        self.assertEqual(len(self.page.elements("summary")), 4)
        self.assertEqual(len(self.page.elements("table")), 4)
        self.assertEqual(len(self.page.elements("td")), 24)
        self.assertEqual(self.page.elements("label")[0]["for"], self.page.elements("input")[0]["id"])
        languages = [node["lang"] for node in self.page.elements("span")]
        self.assertGreater(len(languages), 60)
        self.assertEqual(languages, ["en", "zh-CN"] * (len(languages)//2))
        self.assertIn('#zh:not(:checked)~main [lang="zh-CN"]', self.doc)
        self.assertIn('#zh:checked~main [lang="en"]', self.doc)

    def test_rendered_units_and_signs(self):
        for cell in ("+3.69", "-1.44", "78.84%", "77.40%", "10 s", "15 s", "13 s", "20 s"):
            self.assertIn(f"<td>{cell}</td>", self.doc)

    def test_reject_changed_exit_action_or_policy(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("neural.json", "open_set.json", "incident_results.json",
                         "wire_results.json", "tour.template"):
                (root/name).write_bytes((ROOT/name).read_bytes())
            wire = root / "wire_results.json"
            for key, bad in (("exit", 0), ("next_action", "CLEAR")):
                report = json.loads((ROOT/wire.name).read_bytes())
                report["lost"]["trace"][0][key] = bad
                wire.write_text(json.dumps(report))
                with self.assertRaises(ValueError):
                    build(root)
            wire.write_bytes((ROOT/wire.name).read_bytes())
            source = root / "open_set.json"
            report = json.loads(source.read_bytes())
            row = report["points"][3]["margin"]["unknown"]
            row["false_accept"] += 1
            row["review"] -= 1
            source.write_text(json.dumps(report))
            with self.assertRaises(ValueError):
                build(root)

    def test_shift_radio_controls_and_bilingual_results(self):
        radios = [x for x in self.page.elements("input") if x["type"] == "radio"]
        self.assertEqual([x["id"] for x in radios if "checked" in x], ["n134"])
        self.assertEqual([x["id"] for x in radios], ["n133","n134","n135","n604"])
        self.assertEqual({x["name"] for x in radios}, {"novel"})
        for x, en, cn in zip(radios, ("558 slots", "425 slots", "559 slots", "No setting fits"),
                             ("需要 558", "刚好够用", "需要 559", "没有达标设置")):
            target = x["aria-controls"]
            self.assertIn(f'#{x["id"]}:checked~div #{target}', self.doc)
            self.assertIn(f'<label for="{x["id"]}">', self.doc)
            panel = self.doc.split(f'id="{target}">')[1].split("</div>")[0]
            self.assertIn(en, panel)
            self.assertIn(cn, panel)

    def test_changed_fallback_cannot_publish_stale_estimates(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("neural.json", "incident_results.json", "wire_results.json", "tour.template"):
                (root/name).write_bytes((ROOT/name).read_bytes())
            report = json.loads((ROOT/"open_set.json").read_bytes())
            row = report["points"][4]["margin"]["known"]
            row["review"] += 1
            row["correct"] -= 1
            (root/"open_set.json").write_text(json.dumps(report))
            with self.assertRaisesRegex(ValueError, "unfamiliar clip scenarios"):
                build(root)
