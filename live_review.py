"""Reject a delivery review if a concurrent commit changes either ledger."""
import argparse
import json
import sys
from ledger_watch import watch
from receipt_check import markdown, report


class UnstableReview(ValueError):
    """The retry budget expired without a quiet observation window."""


def review(sender, receiver, now, *, attempts=3):
    """Return a read-only advisory report for a fixed lease-clock instant."""
    if type(attempts) is not int or not 1 <= attempts <= 5:
        raise ValueError("Choose one to five attempts")
    for number in range(1, attempts + 1):
        with watch(sender, receiver) as changed:
            try:
                result = report(sender, receiver, now)
            except ValueError:
                # A moving pair can also trip the frozen reader's count check.
                if not changed():
                    raise
                continue
            if not changed():
                return dict(attempts=number, report=result)
    raise UnstableReview("Ledgers changed during review. Retry with coordinated snapshots.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sender")
    parser.add_argument("receiver")
    parser.add_argument("--at", type=int, required=True, help="Fixed UTC Unix second for lease checks")
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        outcome = review(args.sender, args.receiver, args.at, attempts=args.attempts)
    except UnstableReview:
        print("UNSTABLE · Pause review and use coordinated snapshots. 数据持续变化，请暂停交接。",
              file=sys.stderr)
        return 3
    except ValueError:
        print("INVALID · Check inputs, ledger access and clock. 请检查输入、读取权限和时间。",
              file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(outcome, indent=2))
    else:
        print(markdown(outcome["report"]), end="")
        print("\nReview attempts ·", outcome["attempts"])
        print("Advisory only. Recheck ownership before acting. 操作前请重新确认处理权。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
