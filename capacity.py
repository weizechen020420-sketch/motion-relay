"""AI-assisted review planning from aggregate open-set trial counts."""

from open_set import MARGINS


def _count(value):
    if type(value) is not int or value < 0:
        raise ValueError("Expected a nonnegative integer count")
    return value


def _fields(obj, *names):
    if type(obj) is not dict or obj.keys() != set(names):
        raise ValueError("Missing or unexpected open-set fields")
    return tuple(obj[name] for name in names)


def _rows(report):
    if type(report) is not dict:
        raise ValueError("Expected an open-set report")
    known = _count(report.get("known"))
    unknown = _count(report.get("unknown"))
    points = report.get("points")
    if type(points) is not list or len(points) != len(MARGINS):
        raise ValueError("Expected the complete threshold sweep")

    sweep = {}
    for point in points:
        t, margin, guarded = _fields(point, "threshold", "margin", "guarded")
        if type(t) not in (int, float) or t not in MARGINS or t in sweep:
            raise ValueError("Unexpected or repeated threshold")
        sweep[t] = (margin, guarded)

    for threshold in MARGINS:
        for rule, counts in zip(("margin", "guarded"), sweep[threshold]):
            seen, novel = _fields(counts, "known", "unknown")
            correct, wrong, held = map(_count, _fields(seen, "correct", "wrong", "review"))
            false, deferred = map(_count, _fields(novel, "false_accept", "review"))
            # Conserve each group separately so errors cannot cancel across groups.
            if correct + wrong + held != known or false + deferred != unknown:
                raise ValueError("Trial counts do not match group totals")
            yield dict(rule=rule, threshold=threshold, correct=correct, wrong=wrong,
                       false_accept=false, reviews=held + deferred)


def _rank(row):
    return (-row["correct"], row["reviews"], row["false_accept"], row["wrong"],
            row["rule"] != "margin", row["threshold"])


def plan(report, slots, max_wrong, max_false):
    """Maximize correct automatic labels within three inclusive batch limits.

    One deferred clip consumes one slot, regardless of review outcome. The
    minimum ignores the slot budget. It is None if neither rule at any tested
    threshold meets both error caps. No interpolation or future guarantee.
    """
    for limit in (slots, max_wrong, max_false):
        _count(limit)
    rows = list(_rows(report))
    eligible = [r for r in rows if r["wrong"] <= max_wrong and r["false_accept"] <= max_false]
    minimum = min((r["reviews"] for r in eligible), default=None)
    choice = min((r for r in eligible if r["reviews"] <= slots), key=_rank, default=None)
    return dict(rows=rows, choice=choice, minimum=minimum,
                shortfall=None if minimum is None else max(0, minimum - slots))
