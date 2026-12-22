"""Combine an advisory queue snapshot with a comparison of two frozen ledgers."""
import argparse
import json
from handoff import handoff, note
from reconcile import reconcile

ADVICE = {
    "INVESTIGATE": ("Hold closure. Compare the two exports and their retention windows before retrying.",
                    "暂缓结案，先检查两份导出记录的范围和保留期限。"),
    "PENDING": ("Review outstanding work. Recheck ownership before a retry.",
                "仍有待处理的消息，重试前先核对当前处理权。"),
    "MATCHED": ("All allocated keys are present. Downstream processing remains unverified.",
                "已分配的消息编号全部对上了，后续处理结果仍需另查。"),
    "EMPTY": ("No events to assess. Check that the exports cover the intended period.",
              "没有可核对的消息，请检查导出时间范围。"),
}


def report(sender, receiver, now):
    # The caller must supply aligned, quiescent files. Neither read freezes a live pair.
    shift = handoff(sender, now)
    ledger = reconcile(sender, receiver)
    snapshot = shift["snapshot"]
    known_pending = sum(ledger[k] for k in ("unsent", "awaiting_ack", "conflict"))
    if known_pending != snapshot["pending"]:
        raise ValueError("Snapshot counts changed. Supply stationary copies")
    decision = ("INVESTIGATE" if snapshot["orphan"] else ledger["verdict"])
    return dict(decision=decision, shift=shift, ledger=ledger)


def markdown(result):
    en, zh = ADVICE[result["decision"]]
    shift, ledger = result["shift"], result["ledger"]
    if shift["snapshot"]["orphan"]:
        en, zh = ("Pause rollout. A reservation has no pending event. Review the migration.",
                  "暂停升级。领取记录没有对应的待发消息，先核对升级状态。")
    elif ledger["conflict"]:
        en, zh = ("Stop automatic retries. The same key has different contents.",
                  "暂停自动重试。同一编号的消息内容不一致。")
    elif ledger["awaiting_ack"] and not ledger["unsent"] and result["decision"] == "PENDING":
        en, zh = ("The receiver already has matching rows. Respect active leases and reuse the original keys.",
                  "接收端已存在相同记录。先核对处理权，重试时沿用原消息编号。")
    lines = ["# Delivery review · " + result["decision"], "", en, zh, "",
             "Observed UTC " + shift["observed"]["UTC"], "",
             "| Measure | Count |", "|---|---:|"]
    lines += [f"| {k.replace('_', ' ')} | {v} |" for k, v in ledger.items() if k != "verdict"]
    if result["decision"] != "INVESTIGATE":
        lines += ["", "Queue snapshot · " + shift["snapshot"]["action"]]
    if result["decision"] == "PENDING":
        lines.extend(["", note(shift).replace("# Motion Relay", "## Motion Relay", 1)])
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sender", help="Frozen leased sender database")
    parser.add_argument("receiver", help="Aligned receiver database")
    parser.add_argument("--at", type=int, required=True, help="Observation time in Unix seconds")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        result = report(args.sender, args.receiver, args.at)
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2) if args.json else markdown(result),
          end="\n" if args.json else "")
