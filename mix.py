"""AI-assisted sensitivity analysis for the aggregate wrist activity report.

Only the mix of true activities changes. Each conditional prediction rate
stays fixed at its observed value, so projections are hypothetical.
"""
from fractions import Fraction

from train import CLASSES


def _counts(model, n):
    matrix = model.get("confusion") if type(model) is dict else None
    if type(matrix) is not list or len(matrix) != n:
        raise ValueError("Expected one confusion row per activity")
    support, hits = [], []
    for i, row in enumerate(matrix):
        if (type(row) is not list or len(row) != n
                or any(type(v) is not int or v < 0 for v in row)
                or not sum(row)):
            raise ValueError("Each activity needs nonnegative counts and positive support")
        support.append(sum(row))
        hits.append(row[i])
    return support, hits


def evaluate(report, walk_pct=None):
    """Return exact accuracies, delta, crossover and true-class weights.

    Pass None for the empirical mix or an integer walking percentage.
    All outputs are fractions of one. Crossing is None when there is
    no unique tie in the closed interval from zero to one.
    """
    if type(report) is not dict:
        raise ValueError("Expected an aggregate report")
    labels = report.get("classes")
    if (type(labels) is not list or len(labels) != len(CLASSES)
            or any(type(label) is not str for label in labels)
            or set(labels) != set(CLASSES)):
        raise ValueError("Expected the seven known activities exactly once")
    if walk_pct is not None and (type(walk_pct) is not int or not 0 <= walk_pct <= 100):
        raise ValueError("Walking percentage must be a whole number from 0 through 100")

    support, baseline = _counts(report.get("cadence"), len(labels))
    candidate_support, neural = _counts(report.get("fp32"), len(labels))
    total = report.get("recordings")
    if type(total) is not int or total != sum(support) or support != candidate_support:
        raise ValueError("Both models must cover the same activity counts and total")

    walk = labels.index("walk")
    others = total - support[walk]
    share = Fraction(support[walk], total) if walk_pct is None else Fraction(walk_pct, 100)
    weights = [share if i == walk else (1 - share) * Fraction(count, others)
               for i, count in enumerate(support)]

    def accuracy(hits):
        return sum(weight * hit / count for weight, hit, count in zip(weights, hits, support))

    cadence, fp32 = accuracy(baseline), accuracy(neural)
    # The accuracy gap is affine in walking share. Solve from its endpoints.
    walk_gain = neural[walk] - baseline[walk]
    at_zero = Fraction(sum(neural) - sum(baseline) - walk_gain, others)
    at_one = Fraction(walk_gain, support[walk])
    crossing = None
    if at_zero != at_one and at_zero * at_one <= 0:
        crossing = at_zero / (at_zero - at_one)
    return dict(cadence=cadence, fp32=fp32, delta=fp32 - cadence,
                crossing=crossing, weights=weights)
