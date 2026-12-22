"""Review a planned cutover at one instant across several time zones, read-only."""

import argparse
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

import mount


_STAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]"
    r"(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


def _instant(value):
    # fromisoformat also accepts compact dates and normalizes some bad offsets.
    if type(value) is str and _STAMP.fullmatch(value) and not value.endswith("-00:00"):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
        except (ValueError, OverflowError):
            pass
    raise ValueError("Use a valid YYYY-MM-DDTHH:MM:SS with Z or a known ±HH:MM offset")


def _zones(names):
    if (type(names) is not list or not 1 <= len(names) <= 5
            or any(type(name) is not str for name in names) or len(set(names)) != len(names)):
        raise ValueError("Use a list of one to five distinct time zones")
    try:
        # ZoneInfo alone may also accept host-specific files such as localtime.
        known = available_timezones() - {"localtime", "posixrules"}
        if not set(names) <= known:
            raise ValueError("Unknown time zone")
        return [ZoneInfo(name) for name in names]
    except (ValueError, OSError, ZoneInfoNotFoundError):
        raise ValueError("Use installed IANA time zone names") from None


def _utc_now():
    return datetime.now(timezone.utc)


def _zulu(instant):
    return instant.isoformat().replace("+00:00", "Z")


def _local(instant, zone):
    try:
        return instant.astimezone(zone).isoformat()
    except OverflowError:
        raise ValueError("Local time outside supported dates") from None


def review(db, replica, expected_head, opened, minutes, zones, *, now=None):
    """Combine one audit with [opened, due). A supplied now is for replay only.

    The window measures elapsed UTC minutes. Local offsets are for display.
    This report neither switches databases nor prevents subsequent writes.
    """
    if type(minutes) is not int or not 1 <= minutes <= 1440:
        raise ValueError("Use 1 to 1440 whole minutes")
    start = _instant(opened)
    reviewed = _instant(now) if now is not None else None
    locations = _zones(zones)
    try:
        due = start + timedelta(minutes=minutes)
    except OverflowError:
        raise ValueError("Cutover window outside supported dates") from None
    clocks = [dict(zone=zone.key, opened=_local(start, zone), due=_local(due, zone))
              for zone in locations]

    try:
        audit = mount.check_cutover(db, replica, expected_head)
    except (OSError, RuntimeError, sqlite3.Error, ValueError):
        raise ValueError("Check the databases, checkpoint and planned event ID") from None

    # A slow audit may have used up the window. Sample only after it finishes.
    if reviewed is None:
        reviewed = _utc_now().replace(microsecond=0)
    for row, zone in zip(clocks, locations):
        row["reviewed"] = _local(reviewed, zone)

    window = "EARLY" if reviewed < start else "OPEN" if reviewed < due else "EXPIRED"
    ready = window == "OPEN" and audit["decision"] == "PASS"
    return dict(audit=audit, opened_utc=_zulu(start), due_utc=_zulu(due),
                reviewed_utc=_zulu(reviewed), clocks=clocks,
                remaining_seconds=int((due - reviewed).total_seconds()),
                window=window, decision="READY" if ready else "HOLD", replay=now is not None)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse can quote private paths and unknown argument values.
        super().error("Invalid options. Use --help and specify each option once except --zone")


class _Once(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest) is not None:
            parser.error("Repeated option")
        setattr(namespace, self.dest, values)


def _minutes(text):
    digits = text.lstrip("0")
    if not re.fullmatch("[0-9]{1,4}", digits):
        raise argparse.ArgumentTypeError("Use 1 to 1440 whole minutes")
    return int(digits)


def main(argv=None):
    parser = _Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--state", action=_Once, required=True, help="source SQLite ledger")
    parser.add_argument("--replica", action=_Once, required=True, help="existing SQLite replica")
    parser.add_argument("--expect-head", action=_Once, required=True, type=mount._parse_expected_head,
                        help="planned last event ID")
    parser.add_argument("--opened", action=_Once, required=True,
                        help="window start, YYYY-MM-DDTHH:MM:SS with Z or ±HH:MM")
    parser.add_argument("--minutes", action=_Once, required=True, type=_minutes,
                        help="elapsed minutes, 1 to 1440")
    parser.add_argument("--zone", action="append", required=True,
                        help="IANA time zone, repeat for up to five locations")
    parser.add_argument("--at", action=_Once, help="replay only, same format as --opened")
    args = parser.parse_args(argv)
    try:
        report = review(args.state, args.replica, args.expect_head, args.opened,
                        args.minutes, args.zone, now=args.at)
    except ValueError as error:
        parser.exit(2, f"{parser.prog}: {error}\n")
    print(json.dumps(report, sort_keys=True))
    if report["audit"]["status"] == "DIVERGED":
        return 3
    return 0 if report["decision"] == "READY" else 4


if __name__ == "__main__":
    raise SystemExit(main())
