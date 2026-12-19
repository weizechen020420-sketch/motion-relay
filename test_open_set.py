"""Offline checks on the published report and synthetic participant splits."""
import json
import unittest
from unittest.mock import patch

import open_set as probe
import train


class ChallengeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(probe.REPORT.read_bytes())
        cls.main = json.loads((train.HERE / "metrics.json").read_bytes())

    def test_original_evaluation_is_unchanged(self):
        self.assertEqual(self.data["source_sha256"], self.main["source"]["sha256"])
        self.assertEqual(self.data["known"] + self.data["unknown"], self.main["source"]["original_trials"])
        self.assertEqual((len(self.data["activities"]), self.data["challenge_participants"]), (7,5))
        self.assertEqual([p["threshold"] for p in self.data["points"]], list(probe.MARGINS))
        for point, base in zip(self.data["points"], self.main["margins"]):
            k = point["margin"]["known"]
            self.assertEqual(point["threshold"], base["threshold"])
            self.assertEqual(k["correct"]+k["wrong"], base["accepted"])
            self.assertEqual(round(k["correct"]/base["accepted"],6), base["accuracy"])

    def test_gate_can_only_remove_automatic_decisions(self):
        previous = {"margin":134, "guarded":134}
        for point in self.data["points"]:
            for name in previous:
                known, other = point[name]["known"], point[name]["unknown"]
                self.assertEqual(sum(known.values()), 705)
                self.assertEqual(sum(other.values()), 134)
                self.assertLessEqual(other["false_accept"], previous[name])
                previous[name] = other["false_accept"]
                for group, key in (("known","correct"), ("known","wrong"), ("unknown","false_accept")):
                    self.assertLessEqual(point["guarded"][group][key], point["margin"][group][key])
        self.assertEqual([p["margin"]["unknown"]["false_accept"] for p in self.data["points"]],
                         [134,59,38,21,9,4])

    def test_action_breakdown_is_at_the_declared_threshold(self):
        rows = self.data["activities"]
        self.assertEqual(sum(r["count"] for r in rows), 134)
        self.assertEqual(self.data["default_threshold"], train.THRESHOLD)
        point, = [p for p in self.data["points"] if p["threshold"] == train.THRESHOLD]
        for row in rows:
            self.assertLessEqual(row["guarded_false_accept"], row["false_accept"])
            self.assertEqual(sum(row["labels"].values()), row["false_accept"])
            self.assertLessEqual(row["false_accept"], row["count"])
            self.assertTrue(set(row["labels"]) <= set(train.CLASSES))
        for name,k in (("margin","false_accept"), ("guarded","guarded_false_accept")):
            self.assertEqual(sum(r[k] for r in rows), point[name]["unknown"]["false_accept"])
        self.assertEqual(point["guarded"]["known"], {"correct":330,"wrong":66,"review":309})
        self.assertEqual(next(r for r in rows if r["activity"]=="liedown_bed")["labels"]["sitdown_chair"],11)

    def test_threshold_includes_boundary_and_gate_rejects_far_examples(self):
        result = [(1,1,.15,True),(2,0,.15,False),("novel",0,.15,False),("novel",1,.14,True)]
        self.assertEqual(probe.summarize(result,.15,False)["unknown"]["false_accept"],1)
        self.assertEqual(probe.summarize(result,.15,True)["known"],dict(correct=1,wrong=0,review=1))
        self.assertEqual(probe.summarize(result,.15,True)["unknown"]["review"],2)

    def test_nearest_rank_excludes_largest_of_twenty(self):
        rows = [(0,"a",[float(i)]) for i in range(1,21)]
        with patch.object(probe,"distance",side_effect=lambda model,x,label:x[0]):
            self.assertEqual(probe.radius(None,rows),19.0)
            with self.assertRaises(ValueError):
                probe.radius(None,[])

    def test_challenge_stays_out_of_training_and_scaling(self):
        known = [(k,p,[float(k)]*60) for p in ("a","b") for k in range(7) for _ in range(5)]
        novel = [("novel","a",[900.0]*60)]
        with patch.object(probe,"radius",wraps=probe.radius) as radius:
            rows = probe.predictions(known, novel)
            self.assertEqual(len(rows),71)
            self.assertEqual([r[0] for r in rows].count("novel"),1)
            self.assertEqual(radius.call_count,2)
            for call in radius.call_args_list:
                model, data = call.args
                self.assertEqual(len(data),35)
                self.assertEqual(model["mean"],[3.0]*60)
                self.assertEqual(len({p for _,p,_ in data}),1)
        for label, person in [("novel","missing"),("walk","a")]:
            with self.assertRaises(ValueError):
                probe.predictions(known,[(label,person,[0.0]*60)])
