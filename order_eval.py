"""Compare two offline triage runs using a variant-to-original ID map."""
import json
import sys

from triage_eval import grade, load_batch


def compare(gold, original, variant, mapping):
    """Score both runs in gold order, comparing each pair independently of correctness."""
    first = grade(gold, original)
    if (type(mapping) is not dict or len(mapping) != len(gold)
            or any(type(k) is not str or type(v) is not str for k, v in mapping.items())
            or set(mapping.values()) != {row["id"] for row in gold}):
        raise ValueError("Expected a one-to-one map covering the reference IDs")

    # Relabel the reference so grade validates the actual variant IDs before alignment.
    aliases = {key: alias for alias, key in mapping.items()}
    variant_gold = [dict(row, id=aliases[row["id"]]) for row in gold]
    second = grade(variant_gold, variant)
    originals = {row["id"]: row for row in original}
    variants = {row["id"]: row for row in variant}
    rows = []
    for a, b in zip(first["rows"], second["rows"]):
        left, right = originals[a["id"]], variants[b["id"]]
        rows.append(dict(
            id=a["id"], alias=b["id"],
            original_ok=a["action_ok"] and a["evidence_ok"],
            variant_ok=b["action_ok"] and b["evidence_ok"],
            action_changed=left["action"] != right["action"],
            evidence_changed=set(left["evidence"]) != set(right["evidence"]),
        ))
    return dict(
        total=len(rows), original_exact=first["exact"], variant_exact=second["exact"],
        changed_action=sum(row["action_changed"] for row in rows),
        changed_evidence=sum(row["evidence_changed"] for row in rows),
        both_exact=sum(row["original_ok"] and row["variant_ok"] for row in rows),
        rows=rows,
    )


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate mapping key")
    return obj


def main(argv):
    if len(argv) != 4:
        print(json.dumps({"error": "Expected GOLD ORIGINAL VARIANT MAP_PATH"}))
        return 2
    try:
        with open(argv[3], encoding="utf-8") as stream:
            mapping = json.load(stream, object_pairs_hook=_unique_object)
        report = compare(load_batch(argv[0]), load_batch(argv[1]), load_batch(argv[2]), mapping)
    except (OSError, TypeError, ValueError, RecursionError):
        print(json.dumps({"error": "Invalid or mismatched triage batches or ID map"}))
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["both_exact"] == report["total"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
