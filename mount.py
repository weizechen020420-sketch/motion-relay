"""AI-assisted sensitivity analysis of simulated wrist sensor rotations.

Use the published held-out aggregates. The hypothetical rotation is independent
of the trial. Each direction is a separate extreme of the unknown mixture.
"""

import argparse
import json
import re
import sqlite3
from contextlib import closing
from fractions import Fraction
from itertools import zip_longest
from math import ceil, fsum
from pathlib import Path


FRAMES = ("x90", "x180", "y90", "y180", "z90", "z180")
CLASSES = ["climb_stairs", "drink_glass", "getup_bed", "pour_water",
           "sitdown_chair", "standup_chair", "walk"]
SUPPORT = (102, 100, 101, 100, 100, 102, 100)
SIZE = sum(SUPPORT)
BLOCK_SIZES = (1, 2, 5, 10, 20)
SOURCE = "5d020e0d1e1011d634f3b79db81e095915c9aee18f8fe116fe3ae203bb46dceb"
ALERT_FIELDS = {"device", "session", "activity", "seq", "second"}
IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,32}")
MAX_SAFE_INTEGER = 2**53 - 1


def _validate_alert(event, index):
    if not isinstance(event, dict) or event.keys() != ALERT_FIELDS:
        raise ValueError(f"Event {index}: expected device, session, activity, seq and second")
    for key in ("device", "session"):
        if not isinstance(event[key], str) or not IDENTIFIER.fullmatch(event[key]):
            raise ValueError(f"Event {index}: invalid {key}")
    if event["activity"] not in CLASSES:
        raise ValueError(f"Event {index}: unknown activity")
    for key, minimum in (("seq", 1), ("second", 0)):
        value = event[key]
        if type(value) is not int or not minimum <= value <= MAX_SAFE_INTEGER:
            raise ValueError(f"Event {index}: invalid {key}")


def _check_batch(events, window):
    if type(window) is not int or not 0 <= window <= 60:
        raise ValueError("Use a whole merge window from 0 through 60 seconds")
    if not isinstance(events, list):
        raise ValueError("Expected a JSON array of alert events")


def merge_alerts(events, window):
    """Group one ordered batch of alerts into fixed windows per stream and label.

    The first alert opens a group. Repeats do not extend its deadline.
    A zero window disables grouping but still excludes transport retries.
    Sequence IDs are unique within each device session, across all activities.
    """
    _check_batch(events, window)
    seen, last, active = {}, {}, {}
    groups = []
    for index, event in enumerate(events, 1):
        _validate_alert(event, index)
        device, session = stream = (event["device"], event["session"])
        seq, second, activity = event["seq"], event["second"], event["activity"]
        identity = (device, session, seq)
        # A delayed retry can arrive after the stream has advanced.
        if identity in seen:
            if seen[identity] != event:
                raise ValueError(f"Event {index}: conflicting retry for the same sequence")
            continue
        if stream in last:
            prev_seq, prev_second = last[stream]
            if seq <= prev_seq or second < prev_second:
                raise ValueError(f"Event {index}: out of order in device session")
        seen[identity] = event
        last[stream] = (seq, second)

        key = (device, session, activity)
        group = active.get(key)
        if group is None or second - group["start"] >= window:
            group = {"device": device, "session": session, "activity": activity,
                     "start": second, "end": second, "seqs": []}
            groups.append(group)
            active[key] = group
        group["end"] = second
        group["seqs"].append(seq)
    return {"received": len(events), "unique": len(seen), "retries": len(events) - len(seen),
            "notifications": len(groups), "groups": groups}


_APP_ID = 0x4D524147  # MRAG, Motion Relay alert grouping
_SCHEMA = (
    "CREATE TABLE policy (seconds INTEGER NOT NULL)",
    """CREATE TABLE alerts (
        id INTEGER PRIMARY KEY, device TEXT NOT NULL, session TEXT NOT NULL,
        seq INTEGER NOT NULL, second INTEGER NOT NULL, activity TEXT NOT NULL,
        parent INTEGER REFERENCES alerts(id), UNIQUE (device, session, seq))""",
    "CREATE INDEX recent ON alerts(device, session, activity, id) WHERE parent IS NULL",
)


def _check_store(conn, window=None):
    """Validate under the transaction lock. Only a writer supplies a window."""
    app = conn.execute("PRAGMA application_id").fetchone()[0]
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    schema = {row[0] for row in conn.execute(
        "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL")}
    if window is not None and not schema and app == version == 0:
        for statement in _SCHEMA:
            conn.execute(statement)
        conn.execute(f"PRAGMA application_id = {_APP_ID}")
        conn.execute("PRAGMA user_version = 1")
        conn.execute("INSERT INTO policy VALUES (?)", (window,))
    elif app != _APP_ID or version != 1 or schema != set(_SCHEMA):
        raise ValueError("Unrecognized alert database or unsupported schema")
    else:
        policy = conn.execute("SELECT seconds FROM policy LIMIT 2").fetchall()
        if len(policy) != 1 or type(policy[0][0]) is not int or not 0 <= policy[0][0] <= 60:
            raise ValueError("Invalid saved merge window")
        if window is not None and policy[0][0] != window:
            raise ValueError("Merge window differs from the saved policy")


def _append_alert(conn, event, index, window):
    """Return increments for unique events and newly opened notifications."""
    _validate_alert(event, index)
    stream = (event["device"], event["session"])
    seq, second, activity = event["seq"], event["second"], event["activity"]
    prior = conn.execute(
        "SELECT second, activity FROM alerts WHERE device=? AND session=? AND seq=?",
        (*stream, seq)).fetchone()
    if prior is not None:
        if prior != (second, activity):
            raise ValueError(f"Event {index}: conflicting retry for the same sequence")
        return 0, 0
    last = conn.execute(
        "SELECT seq, second FROM alerts WHERE device=? AND session=? ORDER BY seq DESC LIMIT 1",
        stream).fetchone()
    if last and (seq <= last[0] or second < last[1]):
        raise ValueError(f"Event {index}: out of order in device session")
    # Only the first row in a group has no parent. Later events never move its deadline.
    anchor = conn.execute(
        """SELECT id, second FROM alerts WHERE device=? AND session=? AND activity=?
           AND parent IS NULL ORDER BY id DESC LIMIT 1""", (*stream, activity)).fetchone()
    parent = anchor[0] if anchor and second - anchor[1] < window else None
    conn.execute("INSERT INTO alerts(device,session,seq,second,activity,parent) VALUES (?,?,?,?,?,?)",
                 (*stream, seq, second, activity, parent))
    return 1, int(parent is None)


def _snapshot(conn):
    groups = {}
    total = 0
    rows = conn.execute("SELECT id,device,session,seq,second,activity,parent FROM alerts ORDER BY id")
    for row_id, device, session, seq, second, activity, parent in rows:
        total += 1
        if parent is None:
            parent = row_id
            groups[parent] = dict(device=device, session=session, activity=activity,
                                  start=second, seqs=[])
        group = groups[parent]
        group["end"] = second
        group["seqs"].append(seq)
    return total, list(groups.values())


def _check_path(db):
    if not isinstance(db, (str, Path)) or not str(db).strip() or str(db) == ":memory:" or (
            str(db).lower().startswith("file:")):
        raise ValueError("Use a local file path for persistent alert state")


def _latest_id(conn):
    """Find the last position visible in this transaction, including its own writes."""
    row = conn.execute("SELECT id FROM alerts ORDER BY id DESC LIMIT 1").fetchone()
    return row[0] if row else 0


def _check_limit(limit):
    if type(limit) is not int or not 1 <= limit <= 500:
        raise ValueError("Use a page size from 1 through 500")


def read_changes(db, after, limit=100, *, _previous=None):
    """Read a page of unique events from one append-only alert ledger.

    Resume from the last applied next_cursor. An extension references its
    original group_id even when that group began on an earlier page.
    """
    _check_path(db)
    if type(after) is not int or after < 0:
        raise ValueError("Use a nonnegative integer cursor")
    _check_limit(limit)
    path = Path(db).absolute()
    if not path.is_file():
        raise ValueError("An existing alert database is required")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True,
                                 isolation_level=None)) as conn:
        conn.execute("BEGIN")
        _check_store(conn)
        if after > _latest_id(conn):
            raise ValueError("Cursor is ahead of the alert ledger")
        # Check the replica boundary and read the next page in the same snapshot.
        if _previous is not None:
            previous = conn.execute(
                """SELECT id, COALESCE(parent, id), device, session, activity, seq, second
                   FROM alerts WHERE id = ?""", (after,)).fetchone()
            if previous != _previous:
                raise ValueError("Last replicated event differs from the source ledger")
        rows = conn.execute(
            """SELECT id, COALESCE(parent, id), device, session, activity, seq, second
               FROM alerts WHERE id > ? ORDER BY id LIMIT ?""", (after, limit + 1)).fetchall()
    # Leave the lookahead row for the next page.
    changes = [dict(id=i, group_id=group, device=device, session=session,
                    activity=activity, seq=seq, second=second)
               for i, group, device, session, activity, seq, second in rows[:limit]]
    return dict(changes=changes, next_cursor=changes[-1]["id"] if changes else after,
                has_more=len(rows) > limit)


_REPLICA_ID = 0x4D525250  # MRRP, Motion Relay replica
_MAX_HEAD = 2**63 - 1  # SQLite INTEGER PRIMARY KEY
_REPLICA_SCHEMA = (
    "CREATE TABLE checkpoint (source TEXT NOT NULL, cursor INTEGER NOT NULL)",
    """CREATE TABLE events (
        id INTEGER PRIMARY KEY CHECK (id > 0),
        group_id INTEGER NOT NULL REFERENCES events(id) CHECK (group_id <= id),
        device TEXT NOT NULL, session TEXT NOT NULL, activity TEXT NOT NULL,
        seq INTEGER NOT NULL, second INTEGER NOT NULL, UNIQUE (device, session, seq))""",
)


def _replica_position(conn, source, *, initialize=False):
    """Validate the saved position. Only a sync writer may initialize a replica."""
    app = conn.execute("PRAGMA application_id").fetchone()[0]
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    schema = {row[0] for row in conn.execute(
        "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL")}
    if initialize and not schema and app == version == 0:
        for statement in _REPLICA_SCHEMA:
            conn.execute(statement)
        conn.execute(f"PRAGMA application_id = {_REPLICA_ID}")
        conn.execute("PRAGMA user_version = 1")
        conn.execute("INSERT INTO checkpoint VALUES (?, 0)", (str(source),))
        return 0, None
    if app != _REPLICA_ID or version != 1 or schema != set(_REPLICA_SCHEMA):
        raise ValueError("Unrecognized replica database or unsupported schema")
    rows = conn.execute("SELECT source, cursor FROM checkpoint LIMIT 2").fetchall()
    if len(rows) != 1 or rows[0][0] != str(source):
        raise ValueError("Missing checkpoint or replica belongs to a different source")
    cursor = rows[0][1]
    last = conn.execute("SELECT * FROM events ORDER BY id DESC LIMIT 1").fetchone()
    if type(cursor) is not int or cursor < 0 or cursor != (last[0] if last else 0):
        raise ValueError("Replica checkpoint disagrees with stored events")
    return cursor, last


def _apply_change(conn, change):
    conn.execute("""INSERT INTO events VALUES
                    (:id, :group_id, :device, :session, :activity, :seq, :second)""", change)


def _check_replica_paths(source, target):
    # Opening either database can remove or overwrite files with these names.
    # Reserve them even before creation, including on case-insensitive volumes.
    for base, other in ((source, target), (target, source)):
        for suffix in ("", "-journal", "-wal", "-shm"):
            candidate = Path(str(base) + suffix)
            if str(candidate.resolve()).casefold() == str(other).casefold():
                raise ValueError("Ledger and replica files or SQLite sidecars overlap")
            try:
                if candidate.samefile(other):  # Also reject hard links.
                    raise ValueError("Ledger and replica must use separate files")
            except FileNotFoundError:
                pass  # The target or a transient sidecar may not exist yet.


def sync_page(db, replica, limit=100):
    """Atomically copy one page and advance a local replica's checkpoint.

    Requires the same append-only source history. Checking the path and last
    event catches some replacements, but cannot detect all earlier edits.
    """
    _check_path(db)
    _check_path(replica)
    _check_limit(limit)
    source, target = Path(db).resolve(), Path(replica).resolve()
    if not source.is_file():
        raise ValueError("An existing alert database is required")
    _check_replica_paths(source, target)
    with closing(sqlite3.connect(target, isolation_level=None)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA synchronous = FULL")
        # Serialize competing readers before either chooses its starting point.
        conn.execute("BEGIN IMMEDIATE")
        try:
            before, last = _replica_position(conn, source, initialize=True)
            page = read_changes(source, before, limit, _previous=last)
            for change in page["changes"]:
                _apply_change(conn, change)
            after = page["next_cursor"]
            if after != before:
                conn.execute("UPDATE checkpoint SET cursor = ?", (after,))
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    return dict(before=before, after=after, applied=len(page["changes"]),
                has_more=page["has_more"])


def audit_replica(db, replica):
    """Compare a replica with its source through the saved position, read-only.

    Pin the replica first so concurrent progress cannot put a newer checkpoint
    against an older source snapshot. An older restored ledger leaves extra
    rows in the replica. Stop at the first difference in event ID order.
    """
    _check_path(db)
    _check_path(replica)
    source, target = Path(db).resolve(), Path(replica).resolve()
    if not source.is_file() or not target.is_file():
        raise ValueError("An existing alert database and replica are required")
    _check_replica_paths(source, target)
    with closing(sqlite3.connect(target.as_uri() + "?mode=ro", uri=True,
                                 isolation_level=None)) as copy:
        copy.execute("BEGIN")
        cursor, _ = _replica_position(copy, source)
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True,
                                     isolation_level=None)) as ledger:
            ledger.execute("BEGIN")
            _check_store(ledger)
            head = _latest_id(ledger)
            expected = ledger.execute(
                """SELECT id, COALESCE(parent, id), device, session, activity, seq, second
                   FROM alerts WHERE id <= ? ORDER BY id""", (cursor,))
            actual = copy.execute(
                "SELECT id, group_id, device, session, activity, seq, second FROM events ORDER BY id")
            checked = 0
            for left, right in zip_longest(expected, actual):
                if left == right:
                    checked += 1
                    continue
                if right is None or (left is not None and left[0] < right[0]):
                    bad_id, reason = left[0], "MISSING"
                elif left is None or right[0] < left[0]:
                    bad_id, reason = right[0], "EXTRA"
                else:
                    bad_id, reason = left[0], "CHANGED"
                return dict(status="DIVERGED", cursor=cursor, head=head, checked=checked,
                            first_bad_id=bad_id, reason=reason)
    return dict(status="BEHIND" if head > cursor else "MATCH", cursor=cursor, head=head,
                checked=checked, first_bad_id=None, reason=None)


def check_cutover(db, replica, expected_head):
    """Decide from a single read-only audit. Later writes are not fenced."""
    if type(expected_head) is not int or not 0 <= expected_head <= _MAX_HEAD:
        raise ValueError("Use a nonnegative signed 64-bit integer for expected_head")
    report = audit_replica(db, replica)
    status = report["status"]
    blockers = []
    if status == "DIVERGED":
        blockers.append("DIVERGED")
    if report["head"] != expected_head:
        blockers.append("HEAD_CHANGED")
    if status == "BEHIND":
        blockers.append("BEHIND")
    if status == "MATCH" and report["checked"] == 0:
        blockers.append("EMPTY")
    ready = status == "MATCH" and report["checked"] > 0 and not blockers
    return {**report, "expected_head": expected_head,
            "decision": "PASS" if ready else "HOLD", "blockers": blockers}


def merge_persistent(events, window, db, *, receipt=False):
    """Commit one batch and return increments with a snapshot or a short receipt.

    A receipt avoids scanning history. Its cursor indicates the ledger head,
    not the position a downstream reader has processed.
    """
    _check_batch(events, window)
    _check_path(db)
    if type(receipt) is not bool:
        raise ValueError("receipt must be a boolean")
    unique = opened = 0
    with closing(sqlite3.connect(db, isolation_level=None)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA synchronous = FULL")
        conn.execute("BEGIN IMMEDIATE")
        try:
            _check_store(conn, window)
            for index, event in enumerate(events, 1):
                added, new_group = _append_alert(conn, event, index, window)
                unique += added
                opened += new_group
            report = dict(received=len(events), unique=unique,
                          retries=len(events) - unique, notifications=opened)
            if receipt:
                report["cursor"] = _latest_id(conn)
            else:
                total, groups = _snapshot(conn)
                report.update(total_unique=total, total_notifications=len(groups), groups=groups)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    return report


def _event_object(pairs):
    event = dict(pairs)
    if len(event) != len(pairs):
        raise ValueError("Duplicate JSON field in event")
    return event


def _count(value):
    return type(value) is int and 0 <= value <= SIZE


def _check_model(model):
    if not isinstance(model, dict):
        raise ValueError("Missing model statistics")
    matrix = model.get("confusion")
    if not isinstance(matrix, list) or len(matrix) != len(CLASSES):
        raise ValueError("Expected a seven-class confusion matrix")
    for row, total in zip(matrix, SUPPORT):
        if (not isinstance(row, list) or len(row) != len(CLASSES)
                or not all(map(_count, row)) or sum(row) != total):
            raise ValueError("Invalid class counts")
    for field in ("correct", "flips", "corrected", "regressed", "different_error"):
        if not _count(model.get(field)):
            raise ValueError("Invalid " + field)
    correct = sum(row[i] for i, row in enumerate(matrix))
    if model["correct"] != correct or model.get("accuracy") != round(correct / SIZE, 6):
        raise ValueError("Accuracy disagrees with diagonal")
    if model["flips"] != model["corrected"] + model["regressed"] + model["different_error"]:
        raise ValueError("Inconsistent prediction changes")


def _check_report(report):
    if (not isinstance(report, dict) or report.get("classes") != CLASSES
            or not _count(report.get("recordings")) or report["recordings"] != SIZE
            or not _count(report.get("participants")) or report["participants"] != 16
            or not isinstance(report.get("source"), dict)
            or report["source"].get("sha256") != SOURCE):
        raise ValueError("Expected the 705-trial, 16-participant rotation study")
    cases = report.get("scenarios")
    if not isinstance(cases, dict) or set(cases) != {"identity", *FRAMES}:
        raise ValueError("Expected the original frame and six rotations")
    for pair in cases.values():
        if not isinstance(pair, dict) or set(pair) != {"full", "norm"}:
            raise ValueError("Expected both model reports")
        for model in pair.values():
            _check_model(model)
    original = cases["identity"]
    if original["full"]["flips"] or original["norm"]["flips"]:
        raise ValueError("An unmodified frame cannot introduce changes")
    for pair in cases.values():
        if pair["norm"] != original["norm"]:
            raise ValueError("Magnitude model must remain invariant")
        full = pair["full"]
        base = original["full"]["correct"]
        if (full["correct"] != base + full["corrected"] - full["regressed"]
                or full["regressed"] > base
                or full["corrected"] + full["different_error"] > SIZE - base):
            raise ValueError("Changes disagree with original score")
    return cases


def _validated_cases(report, percent):
    if type(percent) is not int or not 0 <= percent <= 100:
        raise ValueError("Use a whole percentage from 0 through 100")
    return _check_report(report)


def breakdown(report, percent, frame):
    """Expected counts in hundredths, true classes in rows, predictions in columns."""
    if not isinstance(frame, str) or frame not in FRAMES:
        raise ValueError("Choose one of the six rotated frames")
    cases = _validated_cases(report, percent)
    result = {}
    for model in ("full", "norm"):
        original = cases["identity"][model]["confusion"]
        rotated = cases[frame][model]["confusion"]
        result[model] = [
            [base * (100 - percent) + turned * percent for base, turned in zip(a, b)]
            for a, b in zip(original, rotated)
        ]
    return result


def _project(report, percent, frame, activity, prevalence):
    """Keep the expected true and false alert counts exact through ranking."""
    if not isinstance(activity, str) or activity not in CLASSES:
        raise ValueError("Choose one of the seven activities")
    if type(prevalence) is not int or not 0 <= prevalence <= 100:
        raise ValueError("Use a whole target percentage from 0 through 100")
    target = CLASSES.index(activity)
    result = {}
    for model, matrix in breakdown(report, percent, frame).items():
        positive = sum(matrix[target])
        negative = sum(map(sum, matrix)) - positive
        hits = matrix[target][target]
        errors = sum(row[target] for row in matrix) - hits
        result[model] = (Fraction(10 * prevalence * hits, positive),
                         Fraction(10 * (100 - prevalence) * errors, negative))
    return result


def alerts(report, percent, frame, activity, prevalence):
    """Project true and false alerts per 1,000 trials and precision as a fraction.

    Only the target's share changes. Hold class-conditional predictions and the
    relative mix of the other six activities fixed. No alerts means undefined
    precision, even when the target share is zero.
    """
    counts = _project(report, percent, frame, activity, prevalence)
    result = {}
    for model, (hits, errors) in counts.items():
        total = hits + errors
        result[model] = {
            "true": float(hits),
            "false": float(errors),
            "precision": float(hits / total) if total else None,
        }
    return result


def _scores(report, percent, frame, activity, prevalence, miss_cost):
    """Yield exact counts and losses for both models and both controls."""
    if type(miss_cost) is not int or not 1 <= miss_cost <= 100:
        raise ValueError("Use a whole miss cost from 1 through 100")
    counts = _project(report, percent, frame, activity, prevalence)
    targets = 10 * prevalence
    counts["never"] = (0, 0)
    counts["always"] = (targets, 1000 - targets)
    for name, (hits, errors) in counts.items():
        missed = targets - hits
        yield name, hits, errors, missed, missed * miss_cost + errors


def _best(losses):
    minimum = min(losses.values(), default=None)
    return [name for name, value in losses.items() if value == minimum]


def decision(report, percent, frame, activity, prevalence, miss_cost):
    """Compare simulated losses per 1,000 clips, with one unit per false alert."""
    policies, losses = {}, {}
    scores = _scores(report, percent, frame, activity, prevalence, miss_cost)
    for name, _, errors, missed, loss in scores:
        losses[name] = loss
        policies[name] = {"missed": float(missed), "false": float(errors),
                          "loss": float(loss)}
    return {"policies": policies, "best": _best(losses)}


def limits(report, percent, frame, activity, prevalence, miss_cost, min_recall, max_alerts):
    """Minimize loss subject to a recall floor and expected alerts per 1,000.

    Zero targets make recall undefined, so only a disabled floor can pass.
    The required budget ignores the current cap and rounds up to whole alerts.
    """
    if type(min_recall) is not int or not 0 <= min_recall <= 100:
        raise ValueError("Use a whole minimum recall percentage from 0 through 100")
    if type(max_alerts) is not int or not 0 <= max_alerts <= 1000:
        raise ValueError("Use a whole alert budget from 0 through 1000")
    scores = _scores(report, percent, frame, activity, prevalence, miss_cost)
    policies, feasible, budgets = {}, {}, []
    for name, hits, errors, missed, loss in scores:
        targets = hits + missed
        recall = Fraction(hits, targets) if targets else None
        volume = hits + errors
        passes_recall = min_recall == 0 or (recall is not None and recall * 100 >= min_recall)
        passes_budget = volume <= max_alerts
        if passes_recall:
            budgets.append(ceil(volume))
            if passes_budget:
                feasible[name] = loss
        policies[name] = {
            "recall": float(recall) if recall is not None else None,
            "alerts": float(volume), "loss": float(loss),
            "passes_recall": passes_recall, "passes_budget": passes_budget,
        }
    return {"policies": policies, "best": _best(feasible),
            "required_budget": min(budgets, default=None)}


def _batch_tail(p, cap, coverage, block_size=1):
    """Return P(alerts > cap) and the minimum alert capacity for target coverage.

    Independent blocks each contribute either zero or block_size alerts.
    """
    if type(block_size) is not int or block_size not in BLOCK_SIZES:
        raise ValueError("Choose a block size of 1, 2, 5, 10 or 20 clips")
    n = 1000 // block_size
    if p == 0.0 or p == 1.0:
        fixed = 1000 if p else 0
        return float(fixed > cap), fixed

    # Scale the binomial masses relative to a mode. Starting at zero would
    # underflow when almost every clip triggers an alert.
    mode = int((n + 1) * p)
    mass = [0.0] * (n + 1)
    mass[mode] = 1.0
    for k in range(mode, 0, -1):
        mass[k - 1] = mass[k] * k * (1 - p) / ((n - k + 1) * p)
    for k in range(mode, n):
        mass[k + 1] = mass[k] * (n - k) * p / ((k + 1) * (1 - p))

    total = fsum(mass)
    # Sum the strict upper tail directly to preserve small risks.
    risk = fsum(mass[cap // block_size + 1:]) / total
    allowed = total * (100 - coverage) / 100
    tail = 0.0
    for k in range(n, -1, -1):
        tail += mass[k]
        if tail > allowed:
            return risk, k * block_size
    raise ArithmeticError("Incomplete batch distribution")


def overload(report, percent, frame, activity, prevalence, miss_cost,
             min_recall, max_alerts, coverage, block_size=1):
    """Project overload for batches of 1,000 clips with hypothetical alert runs.

    Consecutive clips within a block share the same alert outcome. Blocks are
    independent. This stress assumption preserves the expected alert count.
    The recall floor applies to the model rate, not to each realized batch.
    """
    summary = limits(report, percent, frame, activity, prevalence, miss_cost,
                     min_recall, max_alerts)
    if type(coverage) is not int or coverage not in (90, 95, 99):
        raise ValueError("Choose 90, 95 or 99 percent batch coverage")
    policies, budgets = {}, []
    for name, row in summary["policies"].items():
        risk, budget = _batch_tail(row["alerts"] / 1000, max_alerts, coverage, block_size)
        policies[name] = {"risk": risk, "budget": budget,
                          "passes_recall": row["passes_recall"]}
        if row["passes_recall"]:
            budgets.append(budget)
    return {"policies": policies, "required_budget": min(budgets, default=None)}


def analyze(report, percent):
    """Return expected hits per 705 trials in hundredths, without rounding."""
    cases = _validated_cases(report, percent)
    aligned = cases["identity"]["full"]["correct"] * (100 - percent)
    full = {key: aligned + cases[key]["full"]["correct"] * percent for key in FRAMES}
    norm = cases["identity"]["norm"]["correct"] * 100
    # Any mixture is a weighted mean of the six extremes. Ties are inconclusive.
    verdict = "mixed"
    if min(full.values()) > norm:
        verdict = "full"
    elif max(full.values()) < norm:
        verdict = "norm"
    return {"full": full, "norm": norm, "verdict": verdict}


def _parse_expected_head(text):
    digits = text.lstrip("0") or "0"
    if re.fullmatch("[0-9]+", text) and len(digits) <= len(str(_MAX_HEAD)):
        head = int(digits)
        if head <= _MAX_HEAD:
            return head
    raise argparse.ArgumentTypeError(f"use ASCII digits from 0 through {_MAX_HEAD}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--events", type=Path,
                      help="JSON alert array to group instead of simulating rotations")
    mode.add_argument("--percent", type=int,
                      help="hypothetical share of rotated trials (0 to 100)")
    mode.add_argument("--after", type=int,
                      help="read unique events after this ledger position (start at 0)")
    mode.add_argument("--replica", help="copy one page into a resumable local SQLite replica")
    mode.add_argument("--audit-replica", action="append",
                      help="check all copied events against --state read-only")
    parser.add_argument("--expect-head", action="append", type=_parse_expected_head,
                        help="require a nonempty match at this source ID for --audit-replica to pass")
    parser.add_argument("--limit", type=int,
                        help="events per --after or --replica page (1 to 500, default 100)")
    parser.add_argument("--receipt", action="store_true", default=None,
                        help="return batch counts and a cursor without loading history")
    parser.add_argument("--merge-window", type=int,
                        help="group alerts for 0 to 60 seconds from first alert (requires --events)")
    parser.add_argument("--state", action="append",
                        help="SQLite ledger for --events, --after, --replica or --audit-replica")
    parser.add_argument("--frame", choices=FRAMES,
                        help="show both confusion matrices in hundredths for one rotation")
    parser.add_argument("--activity", choices=CLASSES,
                        help="target label for alerts per 1,000 trials")
    parser.add_argument("--prevalence", type=int,
                        help="hypothetical share of trials with the target activity (0 to 100)")
    parser.add_argument("--miss-cost", type=int,
                        help="compare policies with this weight per missed target (1 to 100)")
    parser.add_argument("--min-recall", type=int,
                        help="minimum percent of target clips detected (0 disables the floor)")
    parser.add_argument("--max-alerts", type=int,
                        help="alert cap per 1,000 clips (mean by default, batch with --coverage)")
    parser.add_argument("--coverage", type=int, choices=(90, 95, 99),
                        help="percent of independent batches to fit within the alert cap")
    parser.add_argument("--block-size", type=int, choices=BLOCK_SIZES,
                        help="clips sharing an alert outcome (default 1, requires --coverage)")
    args = parser.parse_args()
    if args.expect_head is not None and any(
            values is None or len(values) != 1
            for values in (args.state, args.audit_replica, args.expect_head)):
        parser.error("use --state, --audit-replica and --expect-head exactly once for cutover")
    # Keep the previous last-value behavior outside the cutover check.
    if args.state is not None:
        args.state = args.state[-1]
    if args.audit_replica is not None:
        args.audit_replica = args.audit_replica[-1]
        if args.state is None or any(value is not None for name, value in vars(args).items()
                                     if name not in ("state", "audit_replica", "expect_head")):
            parser.error("--audit-replica requires --state and allows only --expect-head in addition")
        try:
            if args.expect_head is None:
                report = audit_replica(args.state, args.audit_replica)
            else:
                report = check_cutover(args.state, args.audit_replica, args.expect_head[0])
        except (OSError, ValueError, RuntimeError, sqlite3.Error):
            parser.error("Cannot audit replica. Check the databases, source and checkpoint")
        print(json.dumps(report, sort_keys=True))
        if report["status"] == "DIVERGED":
            raise SystemExit(3)
        if report.get("decision") == "HOLD":
            raise SystemExit(4)
        return
    if args.after is not None or args.replica is not None:
        if args.state is None or any(value is not None for name, value in vars(args).items()
                                     if name not in ("state", "after", "replica", "limit")):
            parser.error("--after and --replica each require --state and allow only --limit in addition")
        limit = 100 if args.limit is None else args.limit
        try:
            if args.replica is not None:
                page = sync_page(args.state, args.replica, limit)
            else:
                page = read_changes(args.state, args.after, limit)
        except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
            parser.error(str(error))
        print(json.dumps(page, sort_keys=True))
        return
    if args.limit is not None:
        parser.error("--limit requires --after or --replica")
    if args.receipt and (args.events is None or args.state is None):
        parser.error("--receipt requires --events, --merge-window and --state")
    if args.state is not None and args.events is None:
        parser.error("--state requires --events and --merge-window")
    if (args.events is None) != (args.merge_window is None):
        parser.error("use --events and --merge-window together")
    if args.events is not None:
        if any(value is not None for name, value in vars(args).items()
               if name not in ("events", "merge_window", "state", "receipt")):
            parser.error("event grouping cannot be combined with projection options")
        try:
            events = json.loads(args.events.read_text("utf-8"), object_pairs_hook=_event_object)
            if args.state is None:
                result = merge_alerts(events, args.merge_window)
            else:
                result = merge_persistent(events, args.merge_window, args.state,
                                          receipt=bool(args.receipt))
        except (OSError, ValueError, RecursionError, sqlite3.Error) as error:
            parser.error(str(error))
        print(json.dumps(result, sort_keys=True))
        return
    if args.block_size is not None and args.coverage is None:
        parser.error("--block-size requires --coverage")
    constrained = any(v is not None for v in (args.min_recall, args.max_alerts, args.coverage))
    if constrained and None in (args.min_recall, args.max_alerts, args.miss_cost):
        parser.error("limits require --miss-cost, --min-recall and --max-alerts together")
    project = any(v is not None for v in (args.activity, args.prevalence, args.miss_cost))
    if project and None in (args.frame, args.activity, args.prevalence):
        parser.error("alert projections require --frame, --activity and --prevalence together")
    try:
        report = json.loads(Path(__file__).with_name("rotation.json").read_text("utf-8"))
        if args.coverage is not None:
            result = overload(report, args.percent, args.frame, args.activity,
                              args.prevalence, args.miss_cost, args.min_recall,
                              args.max_alerts, args.coverage, args.block_size or 1)
        elif constrained:
            result = limits(report, args.percent, args.frame, args.activity, args.prevalence,
                            args.miss_cost, args.min_recall, args.max_alerts)
        elif args.miss_cost is not None:
            result = decision(report, args.percent, args.frame, args.activity,
                              args.prevalence, args.miss_cost)
        elif project:
            result = alerts(report, args.percent, args.frame, args.activity, args.prevalence)
        elif args.frame is None:
            result = analyze(report, args.percent)
        else:
            result = breakdown(report, args.percent, args.frame)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
