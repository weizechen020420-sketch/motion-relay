"""Produce a read-only shift note for a queue using Unix seconds."""
import argparse
from datetime import datetime, timezone
import json
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from shift_snapshot import inspect_queue

ZONES = ("America/New_York", "Europe/London", "Asia/Hong_Kong")
NOTES = {
    "SEND": ("Ask an available worker to claim ready events.",
             "有未领取的消息，可由空闲程序领取。"),
    "WAIT": ("Keep the current owner. Recheck at the earliest expiry.",
             "保留当前处理权，等到最早到期时再查。"),
    "RECLAIM": ("Recheck the queue and claim expired work with the original event key.",
                "重新查询队列，接管过期任务时沿用原消息编号。"),
    "INVESTIGATE": ("Pause rollout. A reservation has no pending event. Reconcile before retrying.",
                    "暂停升级。存在找不到待发消息的领取记录，先核对再重试。"),
    "CLEAR": ("No pending events or reservations in this snapshot. Check the receiver separately.",
              "此刻没有待发消息或领取记录，接收端结果需另查。"),
}


def clocks(epoch, zones=ZONES):
    if type(epoch) is not int or epoch < 0:
        raise ValueError("Expected a nonnegative whole Unix second")
    try:
        instant = datetime.fromtimestamp(epoch, timezone.utc)
        return {name: instant.astimezone(ZoneInfo(name)).isoformat(timespec="seconds")
                for name in dict.fromkeys(("UTC", *zones))}
    except (ValueError, OverflowError, OSError, ZoneInfoNotFoundError) as error:
        raise ValueError("Unsupported instant or unavailable IANA time zone") from error


def handoff(path, now, zones=ZONES):
    """Call only on a database whose lease clock is in UTC Unix seconds."""
    current = clocks(now, zones)
    state = inspect_queue(path, now)
    expiry = state["next_expiry"]
    return dict(snapshot=state, observed=current,
                earliest_active_expiry=clocks(expiry, zones) if expiry is not None else None,
                seconds_until_active_expiry=expiry - now if expiry is not None else None)


def note(report):
    state = report["snapshot"]
    en, zh = NOTES[state["action"]]
    lines = ["# Motion Relay · " + state["action"], "", en, zh, "",
             "| Pending | Ready | Active | Expired | Orphan |", "|---:|---:|---:|---:|---:|",
             "| " + " | ".join(str(state[k]) for k in
                               ("pending", "ready", "active", "expired", "orphan")) + " |", "",
             "| Zone | Observed | Earliest active expiry |", "|---|---|---|"]
    expires = report["earliest_active_expiry"] or {}
    for zone, when in report["observed"].items():
        lines.append(f"| {zone} | {when} | {expires.get(zone, '—')} |")
    if expires:
        lines.extend(["", f"Time to earliest active expiry: {report['seconds_until_active_expiry']} s."])
    lines.extend(["", "Read-only snapshot. Recheck before acting. No message contents included.",
                  "只读快照，操作前请重新核对。此单不含消息正文。"])
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database")
    parser.add_argument("--at", type=int, required=True, help="Observation time in Unix seconds")
    parser.add_argument("--zone", action="append", help="IANA zone, repeat for multiple teams")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        report = handoff(args.database, args.at, args.zone or ZONES)
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2) if args.json else note(report), end="\n" if args.json else "")


if __name__ == "__main__":
    main()
