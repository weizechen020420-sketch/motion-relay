"""Exercise an outbox upgrade with old connections and real process exits."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

from outbox import Outbox
from leased_outbox import LeasedOutbox
from lease_guard import set_guard, GuardError

ROOT = Path(__file__).resolve().parent
REPORT = ROOT / "guard.json"


def require(ok, why):
    if not ok:
        raise RuntimeError(why)


def crash_worker(path, enable, when):
    """Exit as SQLite prepares COMMIT or just after the migration returns."""
    db = sqlite3.connect(path)

    def hook(action, verb, arg, schema, source):
        if action == sqlite3.SQLITE_TRANSACTION and verb == "COMMIT":
            os._exit(81)
        return sqlite3.SQLITE_OK

    if when == "before":
        db.set_authorizer(hook)
    result = set_guard(db, enable)
    require(result["changed"], "Expected a real schema change")
    if when == "after":
        os._exit(82)
    raise RuntimeError("COMMIT hook was never reached")


def transition(enable, when):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "queue.db"
        with closing(LeasedOutbox(path)) as box:
            event = box.enqueue("review", 1)
            if not enable:
                set_guard(box.db, True)
        command = [sys.executable, "-B", "-c",
                   "import sys; sys.path.insert(0, sys.argv[4]); import guard_demo as g; "
                   "g.crash_worker(sys.argv[1], "
                   "sys.argv[2]=='on', sys.argv[3])",
                   str(path), "on" if enable else "off", when, str(ROOT)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=15)
        require(result.returncode == (81 if when == "before" else 82),
                result.stderr or "Unexpected child exit")
        with closing(LeasedOutbox(path)) as box:
            present = box.db.execute("""SELECT count(*) FROM sqlite_master
                WHERE type='trigger' AND name='motion_relay_guard'""").fetchone()[0] == 1
            require(present == (enable if when == "after" else not enable), "Torn upgrade")
            require(box.db.execute("PRAGMA integrity_check").fetchone() == ("ok",),
                    "Integrity check failed")
            require(box.pending() == [event] and box.next_seq() == 2, "Queue changed")
            retry = set_guard(box.db, enable)
            require(retry["changed"] == (when == "before"), "Unsafe retry")
            require(not set_guard(box.db, enable)["changed"], "Repeated migration")
            return dict(operation="enable" if enable else "disable", exit=when,
                        recovered_guard=present, retry_changed=retry["changed"],
                        pending=[m.seq for m in box.pending()], next_seq=box.next_seq())


def trial(guarded):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "queue.db"
        with closing(Outbox(path)) as old, closing(LeasedOutbox(path)) as new:
            event = old.enqueue("walk", 1)
            stale = old.pending(1)[0]
            if guarded:
                preview = set_guard(new.db, True, dry_run=True)
                require(preview == set_guard(new.db, True), "Preview did not match upgrade")
            ticket = new.claim("east", 2, 5)
            require(ticket.message == event, "Claim failed")
            try:
                removed = old.ack(stale, 201)
            except sqlite3.IntegrityError as exc:
                if not guarded or str(exc) != "leased event":
                    raise
                removed = False
            rollback = "not requested"
            if guarded:
                try:
                    set_guard(new.db, False)
                except GuardError:
                    rollback = "blocked"
                else:
                    raise RuntimeError("Removed guard while a lease was outstanding")
            finished = new.complete(ticket, 200, 3)
            leases = new.db.execute("SELECT count(*) FROM outbox_leases").fetchone()[0]
            require((removed, finished, leases) == (not guarded, guarded, int(not guarded)),
                    "Unexpected mixed-version result")
            if guarded:
                require(set_guard(new.db, False)["changed"], "Cannot roll back after drain")
                rollback = "blocked until drained"
            require(new.pending() == [] and new.next_seq() == 2, "Unexpected queue state")
            return dict(guard=guarded, old_delete=removed, current_confirmed=finished,
                        orphan_leases=leases, rollback=rollback)


def render():
    data = dict(schema=1, synthetic=True, mixed=[trial(False), trial(True)],
                crashes=[transition(enabled, phase) for enabled in (True, False)
                         for phase in ("before", "after")])
    return (json.dumps(data, indent=2) + "\n").encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = render()
    if args.check:
        require(result == REPORT.read_bytes(), "Guard report differs")
        print("PASS | stale acknowledgement and four interrupted schema changes")
    else:
        sys.stdout.buffer.write(result)
