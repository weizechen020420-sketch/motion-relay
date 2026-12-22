# Can the next shift still rely on this migration check?

[Open the bilingual replay](shift-replay.html) · [How the database check works](MOUNT.md#check-the-planned-migration-boundary)

A team agrees to review a copy of six simulated wristband events within 15 minutes. The outgoing team saw a match. The incoming team needs to know both **whether the window is still open** and **whether the current data still fits the plan**. The command checks both files again. It never accepts a previous PASS as evidence.

## Try the clock changes

Open the HTML offline. Set elapsed time to 10 minutes and select Match. The incoming shift has five minutes left in either case. The UTC offsets distinguish repeated local times.

| 2026 transition | New York start → deadline | Hong Kong | London | Elapsed |
| --- | --- | --- | --- | --- |
| Nov 1 | 01:55 −04:00 → 01:10 −05:00 | 13:55 → 14:10 | 05:55 → 06:10 | 15 min |
| Mar 8 | 01:55 −05:00 → 03:10 −04:00 | 14:55 → 15:10 | 06:55 → 07:10 | 15 min |

Select Late event. The source has advanced to ID 7 while the copy is at 6. The review holds even with five minutes left. Select Edited copy to see what happens when the replica catches up but event 3 differs. The original plan still ends at ID 6. Return to Match and drag the slider to minute 15. The data check passes, but the window has expired.

## Reproduce locally

Use Python 3.9+ with SQLite and IANA time zone data, plus Node 20+ for the offline controls test. Run from the project directory.

```sh
python3 -B -m unittest test_cutover_shift test_shift_replay
python3 -B shift_replay.py --check
```

The generator evaluates two clock changes, three synthetic database states and 18 review instants per combination. It checks that neither database file changes during review. Run without `--check` to rebuild the HTML. The 108 combinations include 30 READY and 78 HOLD results. These counts describe a deliberately constructed test grid, not an operational success rate.

### Reproduce the failure at the deadline

This shell example uses a fresh temporary directory. It checks the same two files one second before the cutoff and exactly at the cutoff, then simulates a late event in a separate replay.

```sh
work=$(mktemp -d)
python3 -B - "$work" <<'PY'
from pathlib import Path
from mount import merge_persistent, sync_page
import sys
root = Path(sys.argv[1])
events = [dict(device="A", session="S1", activity="walk", seq=i, second=i-1)
          for i in range(1, 7)]
merge_persistent(events, 5, root / "source.db")
sync_page(root / "source.db", root / "copy.db")
PY
review_replay() {
  python3 -B cutover_shift.py --state "$work/source.db" --replica "$work/copy.db" \
    --expect-head 6 --opened 2026-11-01T01:55:00-04:00 --minutes 15 \
    --zone America/New_York --zone Asia/Hong_Kong --zone Europe/London --at "$1"
}
review_replay 2026-11-01T01:09:59-05:00
rc=0
review_replay 2026-11-01T01:10:00-05:00 || rc=$?
test "$rc" -eq 4
python3 -B - "$work" <<'PY'
from pathlib import Path
from mount import merge_persistent
import sys
merge_persistent([dict(device="A", session="S1", activity="walk", seq=7, second=6)],
                 5, Path(sys.argv[1]) / "source.db")
PY
rc=0
review_replay 2026-11-01T14:05:00+08:00 || rc=$?
test "$rc" -eq 4
```

Expect READY with one second remaining, HOLD with zero seconds left, then HOLD with 300 seconds remaining and both HEAD_CHANGED and BEHIND. A local time without an offset is rejected.

## How to read a shift note

- Use the agreed final ID and start time. The start is inclusive and the UTC deadline exclusive. Use 1–1,440 whole minutes and one to five distinct IANA zone names.
- Omit `--at` for a current check. The live clock is sampled after the audit so a slow scan cannot use a stale start time to pass the deadline. The review reports signed seconds to the deadline.
- Require exit 0, READY and `replay=false` for a live result. Exit 2 means the request or data could not be validated. Exit 3 identifies a data mismatch, even after expiry. Exit 4 means hold for time, missing progress, changed scope or an empty copy. Check both `window` and `audit.blockers`.
- The HTML shows simulated notes. It does not transmit them. An explicit `--at` supplies a simulated review instant and still inspects the files currently on disk. It cannot restore a historical database.

**Limits.** AI-assisted implementation and synthetic events. The experiment uses local SQLite, not a production incident or clinical data. It relies on a correctly set clock and installed time zone rules. The review checks snapshots. Later writes can invalidate a result. Pause writers, drain outstanding work and repeat the live check before switching. The command does not freeze writes, approve changes or switch traffic.

## 中文上手

打开页面点“中文”，默认是纽约拨慢时钟的那天。当地时间从 01:55 走到 01:10，实际经过 15 分钟。拖到第 10 分钟，香港、纽约、伦敦都还剩 5 分钟。点“新来一条”，旧计划失效。点“数据一致”再拖到第 15 分钟，复核期已截止，仍然暂停。底部摘要可手动复制，页面不会自动发送。演示数据和时间均为模拟，实际交接须重新检查。
