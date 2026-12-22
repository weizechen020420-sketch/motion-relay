# Eight events stored, only two visible

[Open the offline handoff](timeline.html). The wrist tracker has already sent everything. Asking it to resend the batch would create extra traffic without advancing the ordered timeline. The next shift needs to resume the local consumer.

## Reproduce the failure

Use Python 3.9+, SQLite 3.24+, IANA time zones and Node 20+ for the interface test. Run from this directory with a writable temporary folder and permission to start child processes.

```sh
python3 -B -m unittest -v test_timeline_check test_timeline_demo
python3 -B timeline_demo.py --check
```

The generator creates three disposable databases. Each run starts a child that commits event 3 to the receiver and exits abruptly with code 76 before updating the ordered table. The parent opens a new connection, verifies the state and resumes at two events per round. The check rebuilds all 21 snapshots and compares the HTML byte for byte. Omit `--check` to regenerate the page.

| UTC on 1 November 2026 | What happened | Stored | Visible | Ready | Blocked | Decision with early marker |
|---|---|---:|---:|---:|---:|---|
| 05:58 | Event 3 is missing | 7 | 2 | 0 | 5 | GAP |
| 05:59 | Event 4 arrives again | 7 | 2 | 0 | 5 | GAP |
| 06:00 | Event 3 commits, worker exits | 8 | 2 | 6 | 0 | DRAIN |
| 06:01 | New worker processes 3 and 4 | 8 | 4 | 4 | 0 | DRAIN |
| 06:02 | Another two become visible | 8 | 6 | 2 | 0 | DRAIN |
| 06:03 | Timeline matches the end marker | 8 | 8 | 0 | 0 | COMPLETE |
| 06:04 | Identical end marker arrives again | 8 | 8 | 0 | 0 | COMPLETE |

For an isolated check of the failure point, run

```sh
python3 -B - <<'PY'
from timeline_demo import simulate
row = simulate("early")[2]
print(row["status"], row["stored"], row["visible"], row["ready"])
assert (row["status"], row["stored"], row["visible"], row["ready"]) == ("DRAIN", 8, 2, 6)
PY
```

## Review a receiver without advancing it

For a trusted Motion Relay receiver, run `python3 -B timeline_check.py FILE DEVICE SESSION` with the path and the two stream keys. The command prints aggregate JSON. Exit 0 means COMPLETE. Exit 1 reports a pending or conflicting state. Exit 2 means the reader could not validate the snapshot. A missing database is never created.

The read-only connection uses one SQLite transaction to read the final marker, receipts and ordered events. It compares each visible row to its receipt, including capture time, label and first arrival. The projection must start at 1 with no gaps. A mismatch, even with equal counts, rejects the report. The two ordered scans take linear time in the selected rows and constant extra Python space. Missing ranges are never expanded.

Check in this order after validation.

1. **CONFLICT**. A receipt exceeds the final sequence. Preserve the evidence and reconcile the marker.
2. **DRAIN**. The contiguous received prefix extends past the visible one. Resume the [ordered worker](FAIR.md), then check again. A later gap may still exist.
3. **GAP**. The next event is absent but a later event or the marker proves it is needed. Check upstream delivery.
4. **OPEN**. All observed work is visible but no end marker confirms the total.
5. **COMPLETE**. The final marker, receipts and ordered records agree for this snapshot.

In a valid snapshot, stored equals visible plus ready plus blocked. Ready counts records within the contiguous prefix still waiting for projection. Blocked counts stored records beyond a hole. Neither count includes absent records.

## 中文上手

点“中文”。默认停在第 3 步，8 条都已入库，只有 2 条可显示。点“上一步”看缺号，再点“下一步”看第 3 条补齐。纽约当地时间从 01:59 退回 01:00，香港和 UTC 时间仍在前进。交接摘要采用 UTC，避免把两段重复的本地时间混在一起。

切换到“最后才确认共 8 条”，退一步看为什么收齐仍要等结束标记。再切到“最后声称只有 7 条”，系统保留第 8 条并提示核对。英文摘要可选中复制，页面不会自动发送消息。

AI-assisted implementation and tests. Data, clocks and shift boundaries are simulated. SQLite transactions and abrupt process exits are real. This checks a trusted local database at one instant. Visibility means the ordered table contains the event. Actual screen refresh, device latency and clinical use are outside the experiment.
