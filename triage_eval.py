"""Score a complete batch of structured handoff predictions against a reference."""
import json
from pathlib import Path
import re
import sys


ACTIONS = frozenset(("MATCH", "WAIT", "SEND", "RECLAIM", "INVESTIGATE", "EMPTY"))
EVIDENCE = frozenset(("matched", "active", "ready", "expired", "orphan",
                      "conflict", "missing", "unexpected", "empty"))


def _index(batch):
    """Validate both sides identically and retain the caller's order."""
    if type(batch) is not list or not batch:
        raise ValueError("Expected a nonempty batch")
    index = {}
    for row in batch:
        if type(row) is not dict or row.keys() != {"id", "action", "evidence"}:
            raise ValueError("Unexpected fields")
        key, action, evidence = row["id"], row["action"], row["evidence"]
        if type(key) is not str or not re.fullmatch(r"T[0-9]{2}", key) or key in index:
            raise ValueError("Invalid or duplicate case ID")
        if type(action) is not str or action not in ACTIONS:
            raise ValueError("Invalid action")
        if (type(evidence) is not list or not evidence
                or any(type(item) is not str or item not in EVIDENCE for item in evidence)
                or len(set(evidence)) != len(evidence)):
            raise ValueError("Invalid or duplicate evidence")
        index[key] = (action, frozenset(evidence))
    return index


def grade(gold, predictions):
    """Return counts and per-case checks. Evidence order is insignificant."""
    reference = _index(gold)
    answers = _index(predictions)
    if reference.keys() != answers.keys():
        raise ValueError("Batch IDs do not match")
    rows = []
    action_correct = evidence_correct = exact = false_match = unsafe_dispatch = 0
    for key, (expected, reasons) in reference.items():
        predicted, cited = answers[key]
        action_ok = expected == predicted
        evidence_ok = reasons == cited
        rows.append(dict(id=key, action_ok=action_ok, evidence_ok=evidence_ok))
        action_correct += action_ok
        evidence_correct += evidence_ok
        exact += action_ok and evidence_ok
        if not action_ok:
            false_match += predicted == "MATCH"
            # Dispatching with the wrong ownership policy is also unsafe.
            unsafe_dispatch += predicted in ("SEND", "RECLAIM")
    return dict(total=len(rows), action_correct=action_correct,
                evidence_correct=evidence_correct, exact=exact, false_match=false_match,
                unsafe_dispatch=unsafe_dispatch, rows=rows)


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field")
        result[key] = value
    return result


def _reject_constant(_):
    raise ValueError("Nonstandard JSON constant")


def load_batch(path):
    """Read a UTF-8 JSON batch without echoing paths, payloads or parse details."""
    try:
        batch = json.loads(Path(path).read_text(encoding="utf-8"),
                           object_pairs_hook=_unique_fields, parse_constant=_reject_constant)
        _index(batch)
        return batch
    except (OSError, TypeError, ValueError, RecursionError):
        raise ValueError("Cannot read a valid triage batch") from None


def main(argv):
    if len(argv) != 2:
        print(json.dumps({"error": "Expected reference and prediction files"}))
        return 2
    try:
        report = grade(load_batch(argv[0]), load_batch(argv[1]))
    except ValueError:
        print(json.dumps({"error": "Invalid or mismatched triage batches"}))
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["exact"] == report["total"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
