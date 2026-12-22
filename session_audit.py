"""Check receiver coverage against a trusted end-of-session marker."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from outbox import IDENTIFIER, MAX_INT
from receiver import unique_fields


def audit(db, device, session, marker):
    """Scan stored keys in one snapshot. Never expand a missing sequence range."""
    if not all(type(key) is str and IDENTIFIER.fullmatch(key) for key in (device, session)):
        raise ValueError("Invalid stream")
    if type(marker) is not dict or set(marker) != {"device", "session", "final_seq"}:
        raise ValueError("Invalid marker")
    if (marker["device"], marker["session"]) != (device, session):
        raise ValueError("Marker is for a different stream")
    final = marker["final_seq"]
    if type(final) is not int or not 1 <= final <= MAX_INT:
        raise ValueError("Invalid final sequence")

    previous = covered = extra = last_covered = 0
    first_missing = None
    for seq, in db.execute("""SELECT seq FROM main.received
            WHERE device=? AND session=? ORDER BY seq""", (device, session)):
        if type(seq) is not int or seq <= previous:
            raise ValueError("Receiver keys must be positive and unique")
        if seq > final:
            extra += 1
        else:
            if seq != previous + 1 and first_missing is None:
                first_missing = previous + 1
            covered += 1
            last_covered = seq
        previous = seq
    tail = final - last_covered
    if tail and first_missing is None:
        first_missing = final - tail + 1
    missing = final - covered
    status = "CONFLICT" if extra else "INCOMPLETE" if missing else "COMPLETE"
    return dict(status=status, expected=final, covered=covered,
                first_missing=first_missing, missing_tail=tail,
                missing_inside=missing-tail, unexpected=extra)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receiver")
    parser.add_argument("device")
    parser.add_argument("session")
    parser.add_argument("marker")
    args = parser.parse_args()
    try:
        with open(args.marker, "rb") as stream:
            payload = stream.read(1025)
        if len(payload) > 1024:
            raise ValueError("Marker too large")
        marker = json.loads(payload.decode("utf-8"), object_pairs_hook=unique_fields)
        uri = Path(args.receiver).resolve(strict=True).as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
            result = audit(db, args.device, args.session, marker)
    except (OSError, ValueError, sqlite3.Error, RuntimeError):
        parser.exit(2, "No decision. Check the marker, stream and receiver database.\n")
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "COMPLETE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
