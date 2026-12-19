"""Verify sender restarts against a closed-form schedule and two prior ledgers."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import restart


HERE = Path(__file__).resolve().parent
LOST = (7, 16, 28, 35, 59, 69)
LABELS = ("climb_stairs", "drink_glass", "getup_bed", "pour_water",
          "sitdown_chair", "standup_chair", "walk")
EVENT_FIELDS = ("seq", "at", "label", "first", "attempts", "status")


def event_values(event):
    return tuple(event[k] for k in EVENT_FIELDS)


def checkpoint_values(case):
    return [(point["at"], point["pending"], point["next_seq"], point["stored"])
            for point in case["checkpoints"]]


class RestartTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Observe real child launches. Keep the original subprocess and transport.
        cls.workers = []
        launch = restart.launch

        def observe(directory, tasks, crash=False):
            log = launch(directory, tasks, crash)
            cls.workers.append((tasks, crash, log))
            return log

        with patch.object(restart, "launch", observe):
            cls.output = restart.render()
        cls.report = json.loads(cls.output.decode("utf-8"))
        cls.cases = {case["id"]: case for case in cls.report["cases"]}
        relay = json.loads((HERE / "relay.json").read_bytes())
        cls.fifo = {case["id"]: case["fifo"] for case in relay["cases"]}
        cls.receipt = json.loads((HERE / "receipt.json").read_bytes())

    def test_render_matches_saved_bytes(self):
        self.assertIs(type(self.output), bytes)
        self.assertEqual(self.output, (HERE / "restart.json").read_bytes())

    def test_three_synthetic_scenarios_and_nine_exits(self):
        self.assertEqual(self.report["schema"], 1)
        self.assertIs(self.report["synthetic"], True)
        self.assertCountEqual([c["id"] for c in self.report["cases"]], ["outage", "ack", "drained"])
        for name, exits in (("outage", 1), ("ack", 6), ("drained", 2)):
            case = self.cases[name]
            self.assertEqual(case["exits"], exits)
            self.assertEqual(len(case["checkpoints"]), exits)
            for at, pending, next_seq, stored in checkpoint_values(case):
                self.assertIsInstance(pending, list)
                for value in [at, next_seq, stored, *pending]:
                    self.assertIs(type(value), int)
                self.assertEqual(pending, sorted(set(pending)))
                self.assertTrue(all(1 <= seq < next_seq for seq in pending))

    def test_process_boundaries_and_idle_restart(self):
        self.assertEqual(len(self.workers), 12)
        exits = [tasks[-1][0] for tasks, crash, _ in self.workers if crash]
        self.assertCountEqual(exits, [31, 71, 72] + [s - 1 for s in LOST])
        idle = [log for tasks, crash, log in self.workers if crash and tasks == [[72, None, True, None]]]
        self.assertEqual(len(idle), 1)
        self.assertEqual(idle[0]["attempts"], [])
        self.assertEqual(idle[0]["boot"], dict(pending=[], next_seq=73, stored=72))

    def test_every_event_has_one_final_outcome(self):
        for name, case in self.cases.items():
            with self.subTest(case=name):
                events = case["events"]
                self.assertEqual(case["remaining"], 0)
                self.assertEqual(case["unique"], len(events))
                self.assertEqual(case["next_seq"], len(events) + 1)
                self.assertEqual(case["requests"], sum(e["attempts"] for e in events))
                self.assertEqual(case["requests"], case["unique"] + case["retries"])
                self.assertEqual(case["unique"], case["on_time"] + case["late"])
                for status in ("on_time", "late"):
                    self.assertEqual(case[status], sum(e["status"] == status for e in events))
                for seq, event in enumerate(events, 1):
                    for field in ("seq", "at", "first", "attempts"):
                        self.assertIs(type(event[field]), int)
                    at = seq - 1
                    label = "review" if at % 6 == 0 else LABELS[at % 7]
                    if seq == 73:
                        label = "walk"
                    self.assertEqual((event["seq"], event["at"], event["label"]), (seq, at, label))
                    self.assertGreaterEqual(event["first"], at)
                    expected = "on_time" if event["first"] - at <= 5 else "late"
                    self.assertEqual(event["status"], expected)
                    lost = name == "ack" and seq in LOST
                    self.assertEqual(event["responses"], [None, 200] if lost else [201])
                    self.assertEqual(len(event["responses"]), event["attempts"])

    def test_outage_recovers_the_entire_uncommitted_suffix(self):
        case = self.cases["outage"]
        self.assertEqual(checkpoint_values(case), [(31, list(range(13, 33)), 33, 12)])
        self.assertEqual((case["requests"], case["unique"], case["retries"]), (72, 72, 0))
        self.assertEqual((case["on_time"], case["late"]), (43, 29))
        for t, event in enumerate(case["events"]):
            # After the first 12 arrivals, the receiver has two slots per second
            # starting at t=32. No slot can deliver an event before its emission.
            first = t if t < 12 else max(t, 32 + (t - 12) // 2)
            self.assertEqual((event["first"], event["attempts"]), (first, 1))
        late = [e["seq"] for e in case["events"] if e["status"] == "late"]
        self.assertEqual(late, list(range(13, 42)))

    def test_ack_recovery_preserves_the_original_commit(self):
        case = self.cases["ack"]
        self.assertEqual(checkpoint_values(case), [(s - 1, [s], s + 1, s) for s in LOST])
        self.assertEqual((case["requests"], case["unique"], case["retries"]), (78, 72, 6))
        self.assertEqual((case["on_time"], case["late"]), (72, 0))
        for event in case["events"]:
            self.assertEqual(event["first"], event["at"])
            self.assertEqual(event["attempts"], 2 if event["seq"] in LOST else 1)

    def test_lost_acknowledgements_match_http_receipts(self):
        case = self.cases["ack"]
        for key, reference in (("requests", "requests"), ("unique", "unique_events"),
                               ("retries", "duplicate_replies"), ("exits", "lost_responses")):
            self.assertEqual(case[key], self.receipt[reference])
        retried = [(e["seq"], e["first"]) for e in case["events"] if e["attempts"] == 2]
        self.assertEqual(retried, [(r["seq"], r["committed_s"]) for r in self.receipt["recovery"]])

    def test_first_send_after_each_lost_reply_is_a_duplicate(self):
        recoveries = []
        for i, (_, crash, log) in enumerate(self.workers):
            if not log["attempts"] or log["attempts"][-1][-1] is not None:
                continue
            self.assertTrue(crash)
            seq, committed, _ = log["attempts"][-1]
            retried, tick, code = self.workers[i+1][2]["attempts"][0]
            self.assertEqual((retried, tick, code), (seq, committed + 1, 200))
            recoveries.append(dict(seq=seq, committed_s=committed, retry_s=tick, response=code))
        self.assertEqual(recoveries, self.receipt["recovery"])

    def test_empty_outbox_retains_next_sequence_across_two_exits(self):
        case = self.cases["drained"]
        self.assertEqual(checkpoint_values(case), [(71, [], 73, 72), (72, [], 73, 72)])
        self.assertEqual((case["requests"], case["unique"], case["retries"]), (73, 73, 0))
        self.assertEqual((case["on_time"], case["late"], case["next_seq"]), (73, 0, 74))
        self.assertEqual(event_values(case["events"][-1]), (73, 72, "walk", 72, 1, "on_time"))

    def test_restarts_preserve_the_original_fifo_ledger(self):
        for name, baseline in (("outage", "outage"), ("ack", "ack"), ("drained", "clean")):
            with self.subTest(case=name):
                actual = self.cases[name]["events"][:72]
                expected = self.fifo[baseline]["events"]
                self.assertEqual(list(map(event_values, actual)), list(map(event_values, expected)))


if __name__ == "__main__":
    unittest.main()
