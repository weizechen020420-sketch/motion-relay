"""Crash a synthetic sender and inspect its outbox from a fresh Python process."""
import argparse
from dataclasses import asdict
from http.client import RemoteDisconnected
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import receiver
import relay
from outbox import Outbox

HERE = Path(__file__).resolve().parent
REPORT = HERE / "restart.json"
INJECTED_EXIT = 73


def worker():
    """Read only new ticks. State from previous ticks must come from SQLite."""
    tasks, crash = json.load(sys.stdin)
    sender = Outbox("sender.db")
    inbox = receiver.Inbox("receiver.db")
    boot = dict(pending=[m.seq for m in sender.pending()],
                next_seq=sender.next_seq(), stored=len(inbox.rows()))
    attempts = []
    for at, label, online, lose in tasks:
        if label is not None:
            sender.enqueue(label, at)
        if not online:
            continue
        for message in sender.pending(relay.UPLOADS_PER_TICK):
            raw = json.dumps(asdict(message), separators=(",", ":")).encode()
            try:
                code = receiver.post(inbox, raw, at, drop=lose == message.seq)
            except RemoteDisconnected:
                if lose != message.seq:
                    raise
                attempts.append([message.seq, at, None])
                break
            if not sender.ack(message, code):
                raise RuntimeError("Event was not acknowledged")
            attempts.append([message.seq, at, code])
    # The parent uses stdout for observation only. Never feed the log back.
    print(json.dumps(dict(boot=boot, attempts=attempts)), flush=True)
    if crash:
        os._exit(INJECTED_EXIT)
    sender.close()
    inbox.close()


def launch(directory, tasks, crash=False):
    # Isolate worker mode from normal CLI use. Only the supervisor supplies
    # temporary database paths, via the working directory.
    command = [sys.executable, "-B", "-c",
               "import sys; sys.path.insert(0, sys.argv[1]); import restart; restart.worker()",
               str(HERE)]
    result = subprocess.run(command, cwd=directory, input=json.dumps([tasks, crash]),
                            text=True, capture_output=True, timeout=30)
    if result.returncode != (INJECTED_EXIT if crash else 0):
        raise RuntimeError(result.stderr or "Unexpected worker exit")
    return json.loads(result.stdout)


def plan(name):
    """Partition the source at failure boundaries. Never replay earlier input."""
    if name not in ("outage", "ack", "drained"):
        raise ValueError("Unrecognized scenario")
    lost = relay.LINKS["ack"].lost if name == "ack" else ()
    batch = []
    for at in range(72):
        seq = at + 1
        label = "review" if at % 6 == 0 else relay.LABELS[at % len(relay.LABELS)]
        online = name != "outage" or not 12 <= at < 32
        batch.append([at, label, online, seq if seq in lost else None])
        if (name == "outage" and at == 31) or seq in lost or (name == "drained" and at == 71):
            yield batch, at
            batch = []
    if name == "drained":
        # A restart with a send opportunity but no new reading must be silent.
        yield [[72, None, True, None]], 72
        batch = [[72, "walk", True, None]]
    yield batch, None


def exercise(name):
    attempts, checkpoints, expected = [], [], []
    last_exit = None
    with TemporaryDirectory() as directory:
        for batch, exit_at in plan(name):
            expected.extend((t, label) for t, label, _, _ in batch if label is not None)
            log = launch(directory, batch, crash=exit_at is not None)
            if last_exit is not None:
                checkpoints.append(dict(at=last_exit, **log["boot"]))
            attempts.extend(log["attempts"])
            last_exit = exit_at
        # Inspect from another connection after the final process has gone.
        sender = Outbox(Path(directory) / "sender.db")
        inbox = receiver.Inbox(Path(directory) / "receiver.db")
        try:
            rows = inbox.rows()
            remaining, next_seq = len(sender.pending()), sender.next_seq()
        finally:
            sender.close()
            inbox.close()

    if remaining or len(rows) != len(expected) or next_seq != len(rows) + 1:
        raise ValueError("Incomplete recovery")
    by_seq = {}
    for seq, tick, status in attempts:
        by_seq.setdefault(seq, []).append((tick, status))
    if sorted(by_seq) != list(range(1, next_seq)):
        raise ValueError("Unexpected sequence numbers")
    events = []
    for i, row in enumerate(rows, 1):
        at, label = expected[i-1]
        first = row[-1]
        sends = by_seq[i]
        if row[:-1] != ("unit", "run", i, at, label) or first != sends[0][0]:
            raise ValueError("Lost original message identity or first arrival")
        statuses = [status for _, status in sends]
        if statuses not in ([201], [None, 200]):
            raise ValueError("Expected a creation or a dropped reply followed by a duplicate")
        result = "on_time" if first - at <= relay.DEADLINE else "late"
        events.append(dict(seq=i, at=at, label=label, first=first, attempts=len(sends),
                           status=result, responses=statuses))
    on_time = sum(r["status"] == "on_time" for r in events)
    return dict(id=name, requests=len(attempts), unique=len(rows), on_time=on_time,
                late=len(rows)-on_time, retries=len(attempts)-len(rows),
                remaining=remaining, next_seq=next_seq, exits=len(checkpoints),
                checkpoints=checkpoints, events=events)


def render():
    result = dict(schema=1, synthetic=True,
                  cases=[exercise(c) for c in ("outage", "ack", "drained")])
    return (json.dumps(result, indent=2, allow_nan=False) + "\n").encode("utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = render()
    if not args.check:
        sys.stdout.buffer.write(data)
    elif data != REPORT.read_bytes():
        sys.exit("Stored restart evidence differs")
    else:
        print("PASS | sender recovery across nine abrupt process exits")
