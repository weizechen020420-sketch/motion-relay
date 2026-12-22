"""AI-assisted checks for a fixed tour of aggregate counts and synthetic replays."""
from fractions import Fraction
import json
from pathlib import Path

from capacity import plan
from incidents import episodes
from mix import evaluate


def _expect(actual, expected, topic):
    # Keep true, 1 and 1.0 distinct even inside lists of measurements.
    if json.dumps(actual, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ValueError(f"Review the tour narrative for {topic}")


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate report key")
    return result


def _mix(report):
    _expect([report["participants"], report["recordings"]], [16, 705], "cohort")
    observed = evaluate(report)
    walk = evaluate(report, 100)
    if (observed["cadence"] != Fraction(552, 705) or observed["fp32"] != Fraction(578, 705)
            or observed["weights"][report["classes"].index("walk")] != Fraction(100, 705)
            or walk["cadence"] != Fraction(79, 100) or walk["fp32"] != Fraction(76, 100)):
        raise ValueError("Unexpected model counts")
    rows = [[float(round(score[k] * 100, 2)) for k in ("cadence", "fp32", "delta")]
            for score in (observed, evaluate(report, 80))]
    _expect(rows, [[78.30, 81.99, 3.69], [78.84, 77.40, -1.44]], "walking mix")
    return rows


def _capacity(report):
    _expect([report["known"], report["unknown"], report["challenge_participants"]],
            [705, 134, 5], "challenge")
    rows = []
    for slots in (424, 425):
        result = plan(report, slots, 66, 18)
        ordinary = next(r for r in result["rows"] if r["rule"] == "margin" and r["threshold"] == .15)
        _expect([ordinary["reviews"], ordinary["false_accept"]], [413, 21], "plain margin")
        choice = dict(rule="guarded", threshold=.15, correct=330, wrong=66,
                      false_accept=18, reviews=425)
        _expect(result["choice"], choice if slots == 425 else None, "review policy")
        rows.append([slots, result["minimum"], result["shortfall"]])
    _expect(rows, [[424, 425, 1], [425, 425, 0]], "review slots")
    return rows


def _wire(report):
    _expect(report["synthetic"], True, "wire simulation")
    rows = []
    for case, first, codes in (("refused", 15, [201, 201]), ("lost", 10, [201, 201, 200])):
        run = report[case]
        trace = run["trace"]
        _expect([step["second"] for step in trace], [10, 11, 14, 15, 16], case)
        _expect([run["first_seen"], run["next_id"]], [[first, 11], 3], case)
        _expect([s["exit"] for s in trace], [71 if case == "refused" else 72, 0, 0, 73, 0], case)
        _expect([s["next_action"] for s in trace], ["SEND", "WAIT", "WAIT", "CLEAR", "CLEAR"], case)
        for step in trace:
            t = step["second"]
            received = [i for i, seen in enumerate(run["first_seen"], 1) if seen <= t]
            pending = [i for i, ack in enumerate((15, 11), 1) if t < ack]
            posts = len(received) + int(case == "lost" and t >= 15)
            _expect([step["received"], step["pending"], step["posts"], step["server_codes"],
                     step["awaiting_ack"]],
                    [received, pending, posts, codes[:posts], len(set(received) & set(pending))],
                    case)
        rows.append([len(trace[0]["received"]), trace[-1]["posts"], run["first_seen"][0]])
    return rows


def _incidents(report):
    _expect([report[k] for k in ("synthetic", "timeout", "post_commit_exit",
                                 "changes_after_restart", "parallel_writes", "stale_rejected")],
            [True, 5, 71, 0, [0, 1], True], "journal")
    samples = report["samples"]
    _expect([s["seconds"] for s in samples], [0, 9, 10, 13, 19, 20, 60], "sample times")
    transitions = {9: ("OPEN", 1), 13: ("RECOVER", 1), 19: ("OPEN", 2), 20: ("RECOVER", 2)}
    events, rows = [], []
    for sample in samples:
        t = sample["seconds"]
        stalled = t in (9, 10, 19)
        status = "STALLED" if stalled else ("ACTIVE" if t < 20 else "COMPLETE")
        _expect([sample["alarm"], sample["status"], sample["missing"]],
                [stalled, status, int(t < 13) + int(t < 20)], "progress")
        expected = []
        if t in transitions:
            kind, n = transitions[t]
            expected.append(dict(ref="A01", episode=n, kind=kind, status=status, at=1797757200+t))
        _expect(sample["changes"], expected, "incident transitions")
        events.extend(sample["changes"])
        for change in sample["changes"]:
            if change["kind"] == "RECOVER":
                rows.append([t, sample["missing"], change["episode"]])
    _expect(report["episodes"], episodes(events), "incident history")
    return rows


def evidence_and_report(root: Path):
    """Return display metrics and the validated challenge. Refuse stale or malformed evidence."""
    def read(name):
        return json.loads((root / name).read_text(encoding="utf-8"), object_pairs_hook=_unique)

    try:
        neural, challenge = read("neural.json"), read("open_set.json")
        _expect(neural["source"]["sha256"], challenge["source_sha256"], "data source")
        return dict(mix=_mix(neural), capacity=_capacity(challenge),
                    wire=_wire(read("wire_results.json")),
                    incidents=_incidents(read("incident_results.json"))), challenge
    except (KeyError, IndexError, TypeError, OSError, OverflowError) as exc:
        raise ValueError("Incomplete tour evidence") from exc


def evidence(root: Path):
    return evidence_and_report(root)[0]
