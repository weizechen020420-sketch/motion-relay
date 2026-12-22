"""AI-assisted review planning before the unfamiliar clip count is known."""

from fractions import Fraction
from math import ceil

from capacity import _count, _rank, _rows


def _bounds(row, weights, total):
    # A group's rate is held fixed, so all expectations are affine in the
    # unfamiliar count. Either endpoint can give the larger review demand.
    projections = []
    for familiar, unfamiliar in weights:
        correct = row["correct"] * familiar
        wrong = row["wrong"] * familiar
        false = row["false_accept"] * unfamiliar
        reviews = total - correct - wrong - false
        projections.append((correct, wrong, false, reviews))
    correct, wrong, false, reviews = zip(*projections)
    return dict(row, correct=min(correct), wrong=max(wrong),
                false_accept=max(false), reviews=max(reviews))


def plan_range(report, low, high, slots, max_wrong, max_false):
    """Choose one setting for every unfamiliar count from low through high.

    Each row stores separate worst-case expectations. They may occur at
    different endpoints, so adding the four fields need not yield batch size.
    The minimum ignores slot availability but respects both error caps.
    These projections do not bound actual errors or workload.
    """
    for value in (low, high, slots, max_wrong, max_false):
        _count(value)
    rows = list(_rows(report))
    known, unknown = report["known"], report["unknown"]
    total = known + unknown
    if not known or not unknown:
        raise ValueError("Both reference groups need observations")
    if not low <= high <= total:
        raise ValueError("Expected an ordered range within the batch")

    weights = [(Fraction(total - n, known), Fraction(n, unknown))
               for n in (low, high)]
    bounds = (_bounds(row, weights, total) for row in rows)
    eligible = [r for r in bounds
                if r["wrong"] <= max_wrong and r["false_accept"] <= max_false]
    leanest = min(eligible, key=lambda r: (r["reviews"], _rank(r)), default=None)
    minimum = None if leanest is None else ceil(leanest["reviews"])
    choice = min((r for r in eligible if ceil(r["reviews"]) <= slots),
                 key=_rank, default=None)
    return dict(minimum=minimum, choice=choice, leanest=leanest,
                shortfall=None if minimum is None else max(0, minimum - slots))
