"""AI-assisted sensitivity analysis for simulated changes in unfamiliar activity."""

from fractions import Fraction
from math import ceil

from capacity import _count, _rank, _rows


def project(report, novel, slots, max_wrong, max_false):
    """Plan a fixed-size batch under a hypothetical unfamiliar clip count.

    Hold each group's conditional rates fixed. Compare exact expected counts
    to inclusive error caps. Only the required number of slots is rounded up.
    These are scenario estimates, not upper bounds on realized workload.
    """
    for limit in (novel, slots, max_wrong, max_false):
        _count(limit)
    rows = list(_rows(report))  # Validate every point, even unused policies.
    known, unknown = report["known"], report["unknown"]
    total = known + unknown
    if not known or not unknown:
        raise ValueError("Both reference groups need observations")
    if novel > total:
        raise ValueError("Unfamiliar clips exceed the batch size")

    known_weight = Fraction(total - novel, known)
    novel_weight = Fraction(novel, unknown)
    eligible = []
    for row in rows:
        wrong = row["wrong"] * known_weight
        false = row["false_accept"] * novel_weight
        if wrong > max_wrong or false > max_false:
            continue
        correct = row["correct"] * known_weight
        # Each clip is either labeled automatically or sent for review.
        reviews = total - correct - wrong - false
        eligible.append(dict(row, correct=correct, wrong=wrong,
                             false_accept=false, reviews=reviews))

    leanest = min(eligible, key=lambda r: (r["reviews"], _rank(r)), default=None)
    minimum = None if leanest is None else ceil(leanest["reviews"])
    choice = min((r for r in eligible if ceil(r["reviews"]) <= slots),
                 key=_rank, default=None)
    return dict(minimum=minimum, choice=choice, leanest=leanest,
                shortfall=None if minimum is None else max(0, minimum - slots))
