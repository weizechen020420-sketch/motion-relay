"""Generate an offline sensor-orientation sensitivity explorer from UCI aggregates."""
import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from mount import CLASSES, FRAMES, analyze, breakdown, merge_alerts

ROOT = Path(__file__).resolve().parent
NAMES = {
    "climb_stairs": ("Climb stairs", "上楼"),
    "drink_glass": ("Drink", "喝水"),
    "getup_bed": ("Get out of bed", "起床"),
    "pour_water": ("Pour water", "倒水"),
    "sitdown_chair": ("Sit down", "坐下"),
    "standup_chair": ("Stand up", "站起"),
    "walk": ("Walk", "走路"),
}


def alert_card(key, en, cn):
    return f"""<div class="model">
<h3 data-zh="{cn}">{en}</h3>
<small data-zh="提示中报对的比例">Precision among alerts</small>
<strong id="{key}Precision"></strong>
<div id="{key}Split" class="split" aria-hidden="true"><span id="{key}Fill"></span></div>
<p><span data-zh="报对">Correct alerts</span> <b id="{key}True"></b> ·
<span data-zh="误报">False alerts</span> <b id="{key}False"></b></p>
<small id="{key}Note"></small></div>"""


def policy_row(key):
    return (f'<tr id="{key}Policy"><th scope="row" id="{key}Name"></th>'
            f'<td id="{key}Missed"></td><td id="{key}Errors"></td>'
            f'<td id="{key}Loss"></td></tr>')


def limit_row(key):
    return (f'<tr id="{key}Limit"><th scope="row" id="{key}Label"></th>'
            f'<td id="{key}Recall"></td><td id="{key}Volume"></td>'
            f'<td id="{key}Why"></td></tr>')


def risk_card(key):
    return f"""<div class="riskCard">
<strong id="{key}Risk"></strong><b id="{key}RiskName"></b>
<div class="riskRail" aria-hidden="true"><span id="{key}Bar"></span></div>
<small><span data-zh="所需容量">Required slots</span> <b id="{key}Budget"></b> ·
<span id="{key}State"></span></small>
<small id="{key}Mean"></small>
<small class="baseline" id="{key}Base" hidden></small></div>"""


def replay_examples():
    """Generate a fixed trace for the offline UI with the production calculation."""
    def event(seq, second, device="A", session="S1", activity="pour_water"):
        return dict(device=device, session=session, activity=activity, seq=seq, second=second)

    events = [event(1, 0), event(2, 1), event(1, 2, device="B"), event(3, 4),
              event(4, 5), event(5, 6), event(6, 7, activity="drink_glass"),
              event(1, 8, session="S2"), event(1, 0)]
    invalid = events[:-1] + [event(1, 0, activity="drink_glass")]
    try:
        merge_alerts(invalid, 5)
    except ValueError:
        pass
    else:
        raise AssertionError("Conflicting retry was accepted")
    return {"events": events, "invalid": invalid,
            "results": [merge_alerts(events, w) for w in range(11)]}


def restart_demo():
    """Run workers against a temporary ledger, losing the first result on purpose."""
    events = replay_examples()["events"]
    first, following = events[:3], events[3:]
    conflict = [dict(events[6], seq=7, second=10),
                dict(events[0], activity="drink_glass")]
    with tempfile.TemporaryDirectory() as directory:
        state = Path(directory) / "alerts.sqlite"
        source = Path(directory) / "batch.json"

        def run(batch, reject=False):
            source.write_text(json.dumps(batch), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-B", "mount.py", "--events", str(source),
                 "--merge-window", "5", "--state", str(state)],
                cwd=ROOT, capture_output=True, timeout=15)
            if reject:
                if proc.returncode != 2 or proc.stdout or b"conflicting retry" not in proc.stderr:
                    raise RuntimeError("Expected conflict with no partial output")
                return None
            proc.check_returncode()
            return json.loads(proc.stdout)

        # Terminate after commit but before stdout can acknowledge the result.
        child = subprocess.run(
            [sys.executable, "-B", "-c",
             "import json, os, sys\nfrom mount import merge_persistent\n"
             "merge_persistent(json.load(sys.stdin), 5, sys.argv[1])\nos._exit(73)",
             str(state)], cwd=ROOT, input=json.dumps(first).encode(),
            capture_output=True, timeout=15)
        if child.returncode != 73 or child.stdout:
            raise RuntimeError("Failed to inject post-commit exit")
        restored = run([])
        retry = run(first)
        continued = run(following)
        run(conflict, reject=True)
        rollback = run([])
        replayed = run(events)
        expected = merge_alerts(events, 5)["groups"]
        if (restored["groups"] != merge_alerts(first, 5)["groups"]
                or restored["groups"] != retry["groups"]
                or retry["notifications"] or replayed["notifications"]
                or any(row["groups"] != expected for row in (continued, rollback, replayed))):
            raise RuntimeError("Unexpected ledger after restart or rollback")
        return {"exit": child.returncode, "window": 5,
                "steps": [restored, retry, continued, rollback, replayed]}


def sync_demo():
    """Compare identical writes, then resume a one-row reader after a lost page."""
    from mount import merge_persistent, read_changes

    def size(obj):
        return len(json.dumps(obj, sort_keys=True).encode("utf-8"))

    def event(seq):
        return dict(device="A", session="S1", activity="walk", seq=seq, second=seq - 1)

    results = []
    for n in (100, 1000, 10000):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "review.db"
            clone = Path(folder) / "clone.db"
            seed = [event(i) for i in range(1, n + 1)]
            merge_persistent(seed, 5, db, receipt=True)
            merge_persistent(seed, 5, clone, receipt=True)
            batch = [event(n), event(n + 1), event(n + 2)]
            full = merge_persistent(batch, 5, clone)
            receipt = merge_persistent(batch, 5, db, receipt=True)
            if (any(full[k] != receipt[k] for k in ("unique", "retries", "notifications", "received"))
                    or merge_persistent([], 5, db)["groups"] != full["groups"]):
                raise RuntimeError("Receipt mode changed the stored groups")
            # Assume the reader has durably applied the seed. Drop the first response.
            lost = read_changes(db, n, 1)
            first = read_changes(db, n, 1)
            second = read_changes(db, first["next_cursor"], 1)
            empty = read_changes(db, second["next_cursor"], 1)
            if (lost != first or not first["has_more"] or second["has_more"]
                    or empty["changes"] or empty["next_cursor"] != n + 2):
                raise RuntimeError("Inconsistent page recovery")
            results.append(dict(history=n, full_bytes=size(full), receipt_bytes=size(receipt),
                                page_bytes=size(first) + size(second), receipt=receipt,
                                pages=[first, second]))
    return results


def cutover_demo():
    """Record real exit codes for two plans over five local database states."""
    from contextlib import closing
    import sqlite3
    from mount import merge_persistent, sync_page

    with tempfile.TemporaryDirectory() as folder:
        source, replica = (Path(folder) / name for name in ("events.db", "reader.db"))
        command = [sys.executable, "-B", "mount.py", "--state", str(source),
                   "--audit-replica", str(replica)]
        events = [dict(device="A", session="S1", activity="walk", seq=i, second=i-1)
                  for i in range(1, 8)]
        trace = []

        def run(*args):
            proc = subprocess.run(command + list(args), cwd=ROOT, timeout=15,
                                  capture_output=True)
            if proc.stderr or proc.returncode not in (0, 3, 4):
                raise RuntimeError(f"Unexpected audit exit {proc.returncode}: {proc.stderr!r}")
            return json.loads(proc.stdout), proc.returncode

        def record(cursor, head, status, expected_codes):
            before = source.read_bytes(), replica.read_bytes()
            audit, plain_exit = run()
            if ((audit["cursor"], audit["head"], audit["status"]) != (cursor, head, status)
                    or plain_exit != (3 if status == "DIVERGED" else 0)):
                raise RuntimeError("Unexpected plain audit")
            plans = []
            for planned, expected in zip((6, 7), expected_codes):
                report, code = run("--expect-head", str(planned))
                if (code != expected or report["expected_head"] != planned
                        or report["decision"] != ("PASS" if code == 0 else "HOLD")
                        or any(report[key] != value for key, value in audit.items())):
                    raise RuntimeError("Incorrect cutover decision")
                plans.append(dict(expected_head=planned, decision=report["decision"],
                                  blockers=report["blockers"], exit=code))
            if before != (source.read_bytes(), replica.read_bytes()):
                raise RuntimeError("Cutover check modified the ledger or replica")
            trace.append(dict(audit=audit, plain_exit=plain_exit, plans=plans))

        merge_persistent(events[:6], 5, source, receipt=True)
        sync_page(source, replica, 4)
        record(4, 6, "BEHIND", (4, 4))
        sync_page(source, replica)
        record(6, 6, "MATCH", (0, 4))
        merge_persistent(events[6:], 5, source, receipt=True)
        record(6, 7, "BEHIND", (4, 4))
        sync_page(source, replica)
        record(7, 7, "MATCH", (4, 0))
        with closing(sqlite3.connect(replica)) as conn:
            with conn:
                conn.execute("UPDATE events SET second=3 WHERE id=3")
        record(7, 7, "DIVERGED", (3, 3))
        return trace


def audit_demo():
    """Fault-inject only disposable replicas and capture the read-only CLI result."""
    import sqlite3
    from contextlib import closing
    from mount import merge_persistent, sync_page

    def timeline(db, table):
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
            values = dict(conn.execute(f"SELECT id, second FROM {table}"))
        return [values.get(i) for i in range(1, 7)]

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        source = root / "source.db"
        events = [dict(device="A", session="S1", activity="walk", seq=i, second=i-1)
                  for i in range(1, 7)]
        merge_persistent(events, 5, source, receipt=True)
        cases = []
        for case, fault, status, reason, checked in (
            ("changed", "UPDATE events SET second=3 WHERE id=3", "DIVERGED", "CHANGED", 2),
            ("missing", "DELETE FROM events WHERE id=4", "DIVERGED", "MISSING", 3),
            ("behind", None, "BEHIND", None, 4),
            ("rebuilt", None, "MATCH", None, 6),
        ):
            target = root / (case + ".db")
            cursor = 4 if case == "behind" else 6
            sync_page(source, target, cursor)
            if fault:
                with closing(sqlite3.connect(target)) as conn:
                    with conn:
                        conn.execute(fault)
                # A cheap resume check sees an intact tail in both broken replicas.
                if sync_page(source, target)["applied"]:
                    raise RuntimeError("Expected the reader to be at the ledger head")
            before = source.read_bytes(), target.read_bytes()
            proc = subprocess.run(
                [sys.executable, "-B", "mount.py", "--state", str(source),
                 "--audit-replica", str(target)], cwd=ROOT, capture_output=True, timeout=15)
            if proc.returncode != (3 if reason else 0) or proc.stderr:
                raise RuntimeError(f"Unexpected audit result {proc.returncode}: {proc.stderr!r}")
            result = json.loads(proc.stdout)
            expected = dict(status=status, cursor=cursor, head=6, checked=checked,
                            first_bad_id=checked+1 if reason else None, reason=reason)
            if result != expected or before != (source.read_bytes(), target.read_bytes()):
                raise RuntimeError("Incorrect audit or modified database")
            cases.append(dict(case=case, source=timeline(source, "alerts"),
                              replica=timeline(target, "events"), result=result, exit=proc.returncode))
        return cases


def checkpoint_demo():
    """Replay real process exits against a disposable local replica."""
    import sqlite3
    from contextlib import closing
    from mount import merge_persistent

    with tempfile.TemporaryDirectory() as folder:
        source, replica = (Path(folder) / name for name in ("source.db", "reader.db"))
        events = [dict(device="A", session="S1", activity="walk", seq=i, second=i-1)
                  for i in range(1, 7)]
        merge_persistent(events, 5, source, receipt=True)
        mid_page = """import mount, os, sys
insert = mount._apply_change
def interrupt(conn, change):
    insert(conn, change)
    os._exit(74)
mount._apply_change = interrupt
mount.sync_page(sys.argv[1], sys.argv[2], 2)
"""
        lost_reply = """import mount, os, sys
mount.sync_page(sys.argv[1], sys.argv[2], 2)
os._exit(73)
"""
        steps = []
        for fault, code, expected in [(None, 0, 2), (mid_page, 74, 2), (None, 0, 4),
                                      (lost_reply, 73, 6), (None, 0, 6)]:
            args = (["-c", fault, str(source), str(replica)] if fault else
                    ["mount.py", "--state", str(source), "--replica", str(replica),
                     "--limit", "2"])
            proc = subprocess.run([sys.executable, "-B", *args], cwd=ROOT,
                                  capture_output=True, timeout=15)
            if proc.returncode != code or (fault and proc.stdout):
                raise RuntimeError(f"Unexpected worker result {proc.returncode}: {proc.stderr!r}")
            with closing(sqlite3.connect(replica)) as conn:
                rows = conn.execute("SELECT id, group_id FROM events ORDER BY id").fetchall()
                saved = conn.execute("SELECT cursor FROM checkpoint").fetchone()[0]
            before = steps[-1]["saved"] if steps else 0
            if rows != [(i, 1 if i <= 5 else 6) for i in range(1, expected+1)] or saved != expected:
                raise RuntimeError("Replica data and progress diverged")
            reply = None if fault else json.loads(proc.stdout)
            if not fault and reply != dict(before=before, after=saved, applied=saved-before,
                                           has_more=saved < len(events)):
                raise RuntimeError("Worker response differs from durable state")
            steps.append(dict(exit=proc.returncode, saved=saved, rows=rows, reply=reply))
        return steps


def build():
    report = json.loads((ROOT / "rotation.json").read_text(encoding="utf-8"))
    table = [analyze(report, share) for share in range(101)]
    rows = []
    for key in FRAMES:
        label = f"{key[0].upper()} +{key[1:]}°"
        rows.append(f'<tr><th scope="row">{label}</th><td id="n-{key}"></td>'
                    f'<td aria-hidden="true"><div class="track"><i id="b-{key}"></i></div></td>'
                    f'<td id="d-{key}"></td></tr>')
    # Only the two ends of each linear interpolation need to travel with the page.
    matrices = breakdown(report, 0, FRAMES[0])
    for frame in FRAMES:
        matrices[frame] = breakdown(report, 100, frame)["full"]
    names = [NAMES[key] for key in CLASSES]
    options, predictions = [], []
    for i, (en, cn) in enumerate(names):
        options.append(f'<option value="{i}" data-zh="{cn}">{en}</option>')
        predictions.append(
            f'<tr id="row{i}"><th scope="row"><span data-zh="{cn}">{en}</span>'
            f'<span id="mark{i}"></span></th>'
            f'<td id="axis{i}"></td><td id="mag{i}"></td>'
            f'<td aria-hidden="true"><div class="rails"><i id="a{i}"></i>'
            f'<i class="neg" id="m{i}"></i></div></td></tr>')
    policies = ("full", "norm", "never", "always")
    parts = {
        "@@CUTOVER@@": json.dumps(cutover_demo(), sort_keys=True, separators=(",", ":")),
        "@@AUDIT@@": json.dumps(audit_demo(), sort_keys=True, separators=(",", ":")),
        "@@CHECKPOINT@@": json.dumps(checkpoint_demo(), sort_keys=True, separators=(",", ":")),
        "@@SYNC@@": json.dumps(sync_demo(), sort_keys=True, separators=(",", ":")),
        "@@RESTART@@": json.dumps(restart_demo(), separators=(",", ":"), sort_keys=True),
        "@@REPLAY@@": json.dumps(replay_examples(), separators=(",", ":")),
        "@@RISK@@": "\n".join(risk_card(key) for key in policies),
        "@@LIMITS@@": "\n".join(limit_row(key) for key in policies),
        "@@KEYS@@": json.dumps(CLASSES),
        "@@POLICIES@@": "\n".join(policy_row(key) for key in policies),
        "@@ALERTS@@": alert_card("full", "Axis", "三轴模型") +
                      alert_card("norm", "Magnitude", "仅幅值模型"),
        "@@TABLE@@": json.dumps(table, separators=(",", ":")),
        "@@MATRICES@@": json.dumps(matrices, separators=(",", ":")),
        "@@NAMES@@": json.dumps(names, ensure_ascii=False),
        "@@OPTIONS@@": "".join(options),
        "@@PREDICTIONS@@": "\n".join(predictions),
        "@@ROWS@@": "\n".join(rows),
    }
    page = (ROOT / "mount.template").read_text(encoding="utf-8")
    for tag, value in parts.items():
        if page.count(tag) != 1 or "</script" in value.lower():
            raise ValueError("Unexpected data or page template")
        page = page.replace(tag, value)
    return page


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--restart-demo", action="store_true",
                      help="run the alert restart experiment and print its snapshots")
    mode.add_argument("--sync-demo", action="store_true", help="compare SQLite response sizes")
    mode.add_argument("--checkpoint-demo", action="store_true", help="interrupt a replica twice")
    mode.add_argument("--audit-demo", action="store_true", help="check four disposable replicas")
    mode.add_argument("--cutover-demo", action="store_true", help="compare two migration plans")
    args = parser.parse_args()
    if args.cutover_demo:
        print(json.dumps(cutover_demo(), sort_keys=True))
        return
    if args.audit_demo:
        print(json.dumps(audit_demo(), sort_keys=True))
        return
    if args.checkpoint_demo:
        print(json.dumps(checkpoint_demo(), sort_keys=True))
        return
    if args.sync_demo:
        print(json.dumps(sync_demo(), sort_keys=True))
        return
    if args.restart_demo:
        print(json.dumps(restart_demo(), sort_keys=True))
        return
    output = ROOT / "mount.html"
    page = build().encode()
    if args.check:
        if output.read_bytes() != page:
            raise SystemExit("Stale mount.html")
    else:
        output.write_bytes(page)
    print("PASS | sensor orientation, six rotations, 101 mixtures and SQLite recovery")


if __name__ == "__main__":
    main()
