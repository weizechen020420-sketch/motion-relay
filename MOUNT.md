# Motion Relay · From wrist movements to reliable alerts

[Review a migration across three time zones](CUTOVER_SHIFT.md) · [Interactive handoff](shift-replay.html)

## Check the planned migration boundary

Open [Cutover check](mount.html#cutover). A team planned to copy through event 6. While the copy was running, a wristband produced event 7. The copy eventually caught up. Both databases now agree, but the switch would include an event outside the plan.

The original read-only audit answers whether the copied prefix matches. It can exit successfully while more events are pending. Use `--expect-head` when a script must also check that the replica is complete, nonempty and at the planned final event ID. Source and replica positions are event IDs, not row counts. The gate consumes one audit result and reports every applicable blocker.

| Moment | Source / copy | Plain audit | Plan through 6 | Plan through 7 |
| --- | --- | --- | --- | --- |
| First four copied | 6 / 4 | BEHIND · 0 | HOLD · 4 | HOLD · 4 |
| Six copied | 6 / 6 | MATCH · 0 | PASS · 0 | HOLD · 4 |
| Seventh arrives | 7 / 6 | BEHIND · 0 | HOLD · 4 | HOLD · 4 |
| Seven copied | 7 / 7 | MATCH · 0 | HOLD · 4 | PASS · 0 |
| Copy of event 3 altered | 7 / 7 | DIVERGED · 3 | HOLD · 3 | HOLD · 3 |

### Reproduce the decision

From the project directory with Python 3.9+ and Node 20+, run the five-step trace and regression tests. The trace invokes the CLI three times per step in a temporary directory. It checks both database files for changes after each set of read-only commands.

```sh
python3 -B mount_demo.py --cutover-demo
python3 -B -m unittest test_mount.CutoverTests test_mount_demo
python3 -B mount_demo.py --check
```

To see the stale-plan failure with a real exit code, run this disposable example. Both files already contain event 7. The first command checks consistency and the second also checks the original plan.

```sh
work=$(mktemp -d)
python3 -B - "$work" <<'PY'
from pathlib import Path
import sys
from mount import merge_persistent, sync_page
root = Path(sys.argv[1])
events = [dict(device="A", session="S1", activity="walk", seq=i, second=i-1)
          for i in range(1, 8)]
merge_persistent(events, 5, root / "source.db")
sync_page(root / "source.db", root / "copy.db")
PY
python3 -B mount.py --state "$work/source.db" --audit-replica "$work/copy.db"
rc=0
python3 -B mount.py --state "$work/source.db" --audit-replica "$work/copy.db" --expect-head 6 || rc=$?
test "$rc" -eq 4
```

For an automated check, read the planned ID from the reviewed migration plan. Never fill it automatically from the live source. Require exit 0 **and** a JSON decision of PASS. Stop on missing output or an unexpected code. Exit 2 means invalid input or an unreadable check. Exit 3 means data diverged, even if the head also changed. Exit 4 covers a changed head, a lagging copy or an empty match. The nonempty rule is a deliberate safeguard for this example.

**Scope.** AI-assisted implementation with synthetic wristband events and local SQLite. No traffic is switched. A PASS covers the two observed snapshots only. A concurrent append after the source snapshot can still invalidate the plan. Before an actual switch, pause writers, drain outstanding work, recheck against the reviewed plan and keep writers paused through the switch. An ID alone cannot detect two identically rewritten histories. The HTML replays captured outputs and never opens user databases.

**中文上手**　打开页面点“中文”。默认两边都到了第 7 条，原计划只到第 6 条，所以检查暂停。点“修订计划 · 7”可看新计划下的结果，再点“第 3 条被改”，两份计划都会拦截。实际使用要先确认计划，不能为了通过就把编号改成最新值。这个工具只给出检查结果，不会真的切换数据库。

## Check a replica before switching databases

Open [Migration audit](mount.html#audit). Both databases show position 6, yet a routine sync that checks the most recent row can miss an earlier edit. Try the four cases below. The timeline shows capture times in seconds. A dash means the replica has no event at that position.

| Synthetic case | Source / copy positions | Matching rows before the stop | Result | Next action |
| --- | --- | ---: | --- | --- |
| Event 3 changed from 2 s to 3 s | 6 / 6 | 2 | DIVERGED · CHANGED | Hold the switch and investigate event 3 |
| Event 4 deleted from the copy | 6 / 6 | 3 | DIVERGED · MISSING | Keep the copy for inspection |
| Two new events still pending | 6 / 4 | 4 | BEHIND | Resume copying and recheck |
| Separate copy built from the original | 6 / 6 | 6 | MATCH | Recheck with writes paused before switching |

### Reproduce offline

Use Python 3.9+ and Node 20+ in the project directory. The demo builds four temporary SQLite replicas, deliberately alters two of them and runs the CLI as a subprocess. It checks that neither database file changes during the audit. The offline HTML replays the measured output.

```sh
python3 -B mount_demo.py --audit-demo
python3 -B -m unittest test_mount.ReplicaAuditTests test_mount_demo
python3 -B mount_demo.py --check
```

To run the audit yourself, use the following disposable example. It changes only the temporary copy. The regular sync reports zero new rows even after the time changes. The read-only audit locates event 3. The final command checks a separate fresh copy, leaving the suspect file intact.

```sh
work=$(mktemp -d)
python3 -B - "$work" <<'PY'
from pathlib import Path
import sqlite3, sys
from contextlib import closing
from mount import merge_persistent, sync_page
source, copy = (Path(sys.argv[1]) / name for name in ("source.db", "copy.db"))
events = [dict(device="A", session="S1", activity="walk", seq=i, second=i-1)
          for i in range(1, 7)]
merge_persistent(events, 5, source)
sync_page(source, copy)
with closing(sqlite3.connect(copy)) as conn:
    with conn:
        conn.execute("UPDATE events SET second=3 WHERE id=3")
print(sync_page(source, copy))
PY
rc=0
python3 -B mount.py --state "$work/source.db" --audit-replica "$work/copy.db" || rc=$?
test "$rc" -eq 3
python3 -B mount.py --state "$work/source.db" --replica "$work/fresh.db"
python3 -B mount.py --state "$work/source.db" --audit-replica "$work/fresh.db"
```

### Reading the result

The audit opens both files read-only. It pins the replica snapshot first and compares events in ID order up to its checkpoint. It checks ID, group ID, device, session, activity, sequence number and capture second. The first differing event ends the scan. The report contains positions and a reason code, without raw event fields. A matching prefix of length zero can be valid for a new empty replica.

- Exit 0 means the comparison completed without a difference in the copied prefix. Require **MATCH** for a complete copy. **BEHIND** also exits 0 and requires more sync calls.
- Exit 3 means **DIVERGED**. The copy lacks a row (MISSING), contains an unexpected row (EXTRA), or differs at the same event ID (CHANGED). EXTRA can occur after restoring an older source. Investigate which history to trust before rebuilding.
- Exit 2 means the check could not run. Verify file paths, schema, source identity and checkpoint consistency.

**Limits.** AI-assisted demo using synthetic events. Time grows with the matching prefix. The comparison streams rows with bounded application memory. Long read transactions can delay writes. These are two local snapshots, so new commits can arrive after inspection. This check compares event data only. It cannot detect identical corruption on both sides, establish which copy is authoritative or switch databases automatically. Keep routine sync incremental and use the audit before a migration or after a restore.

**中文上手**　打开页面点“中文”，在“迁移核对”中切换四个场景。先看两行的第 3 列，源库是 2 秒，副本是 3 秒，哪怕最后编号都是 6 也不能切换。再看“还没同步完”，前 4 条都对，只需继续同步。核对只读，发现异常不会改库。确认源库可信后再另建副本，保留原文件。

## Recover a reader after two different crashes

Open [Reader recovery](mount.html#checkpoint) and click through the five steps. A simulated wristband produces six walking events one second apart. A local reader copies them two at a time. A five-second window groups events 1–5 together, even across page boundaries. Event 6 starts a second group.

### Reproduce the failure

Run these commands from the project directory with Python 3.9+ and Node 20+. The first command uses a temporary directory. It deliberately exits two child processes and inspects the reopened database after each step.

```sh
python3 -B mount_demo.py --checkpoint-demo
python3 -B -m unittest test_mount test_mount_demo
python3 -B mount_demo.py --check
```

| Step | What the worker did | Saved position | New durable rows | Response |
| --- | --- | ---: | ---: | --- |
| 1 | Copied the first page | 2 | 2 | Success |
| 2 | Exited after inserting event 3, before commit | 2 | 0 | None, exit 74 |
| 3 | Reopened the replica and retried the page | 4 | 2 | Success |
| 4 | Committed events 5 and 6, then exited | 6 | 2 | None, exit 73 |
| 5 | Retried after losing the response | 6 | 0 | Caught up |

Saving the position first could lose a row. Saving the rows first in a separate transaction could leave a retry trying to insert a duplicate. Here a single SQLite transaction commits the rows and the reader position together. Workers targeting the same replica acquire the write lock before reading that position. They take turns. This does not parallelize writes to one file.

### Run a reader against your own synthetic ledger

Use two different files with distinct names. Avoid SQLite sidecar names ending in `-journal`, `-wal` or `-shm`. Each call copies at most one page. Repeat until `has_more` is false, then call again when more events arrive. Leave the source in place throughout the experiment.

```sh
work=$(mktemp -d)
printf '%s\n' '[{"device":"A","session":"S1","activity":"walk","seq":1,"second":0},{"device":"A","session":"S1","activity":"walk","seq":2,"second":1}]' > "$work/events.json"
python3 -B mount.py --events "$work/events.json" --merge-window 5 --state "$work/source.db" --receipt
for attempt in 1 2 3
do
  python3 -B mount.py --state "$work/source.db" --replica "$work/reader.db" --limit 1
done
```

Expect `applied` values 1, 1 and 0. The final result has `before=after=2`. The event IDs are ledger positions, independent of device sequence numbers. The replica keeps the original group IDs. Read the source directly with `--after` only when managing a separate checkpoint yourself.

**Scope.** AI-assisted implementation with synthetic data and actual local process exits. Use a trusted, append-only source at a stable path and a dedicated replica file. The reader checks the resolved source path, the last copied event and the stored position. Earlier edits can still go undetected. If the source is moved, restored or rewritten, reconcile its history and build a fresh replica. This test covers local transactions only. It does not test machine power loss, network delivery, clinical use or exactly-once effects in external services.

**中文上手**　打开页面点“中文”，在“接收端恢复”里依次点五个按钮。第 3 条写到一半退出，进度仍是 2，重启后补齐第 3、4 条。最后两条已经保存才丢回执，所以再启动新增 0 条。下面的两组编号说明前 5 条属于一组，第 6 条另起一组。这里只回放本机实验，网页不会操作你的数据库。

## Incremental sync after a lost page

Open [Incremental sync](mount.html#sync). A wristband sends three walking messages. The first is a retry, and the other two belong to one new notification. Compare the default full response with a compact write receipt plus two one-record pages. The reader has already applied the previous history.

| Prior events | Full response (bytes) | Receipt (bytes) | Two pages (bytes) | Receipt + pages (bytes) |
| ---: | ---: | ---: | ---: | ---: |
| 100 | 2,370 | 77 | 321 | 398 |
| 1,000 | 23,077 | 78 | 331 | 409 |
| 10,000 | 242,684 | 79 | 341 | 420 |

The AI-assisted demo writes synthetic messages to two temporary SQLite files with identical histories. Events arrive one second apart with a five-second grouping window. The script compares the final groups and counts UTF-8 bytes from Python's sorted JSON output, excluding the trailing newline, request bodies, retries, headers and compression. The page displays these recorded results. This measures response size only. It does not measure elapsed time or network speed.

### Reproduce offline

From the repository directory with Python 3.9+ and Node 20+, run

```sh
python3 -B mount_demo.py --sync-demo
python3 -B -m unittest test_mount.PersistentMergeTests test_mount_demo
python3 -B mount_demo.py --check
```

Try a fresh reader with no checkpoint. The second record extends the first notification even though it arrives on a different page.

```sh
work=$(mktemp -d)
printf '%s\n' '[{"device":"A","session":"S1","activity":"walk","seq":1,"second":0},{"device":"A","session":"S1","activity":"walk","seq":2,"second":1}]' > "$work/two.json"
python3 -B mount.py --events "$work/two.json" --merge-window 5 --state "$work/review.db" --receipt
python3 -B mount.py --state "$work/review.db" --after 0 --limit 1
python3 -B mount.py --state "$work/review.db" --after 0 --limit 1
python3 -B mount.py --state "$work/review.db" --after 1 --limit 1
python3 -B mount.py --state "$work/review.db" --after 3 --limit 1
test "$?" -eq 2
```

**Failure case.** The writer returns `cursor=2`. A new reader starting there would skip both events. Start at zero and discard the first read to simulate disconnection. Retry from zero and confirm the same ID. After applying that record, request the page after 1. IDs 1 and 2 share `group_id=1`. A position ahead of the ledger, such as 3, fails with exit 2. Repeating the write creates no new record.

### Reader contract

- Use `--receipt` for writes that need counts and the current ledger head. Omitting it preserves the existing full snapshot. The compact path skips snapshot construction.
- Read an existing ledger with `--after` and a limit from 1 to 500 (default 100). SQLite seeks by increasing primary key and requests one extra row to detect another page. A reader sees a consistent view per call. Later calls can see new commits.
- Apply each change once by ledger and event ID, extending the notification given by `group_id`. Save `next_cursor` only after applying the page. A consumer should commit its updates and checkpoint together or tolerate a replay. `has_more=false` means caught up at that instant. An empty page preserves the previous position.
- This feed assumes one append-only file. Checkpoints belong to that specific history. A replacement file with the same or a larger record count cannot be detected from a number alone. Reset and reconcile after replacement. The manual `--after` mode leaves checkpoint storage to the caller. Use `--replica` for automatic local progress. Neither mode prunes history or delivers external messages.

**中文上手**　打开页面点“中文”，选择“10,000 条”。依次点“断线”“重新读取”“继续同步”，读取位置从 10,000 变到 10,001、10,002。写入回执只能说明数据库已有多少进度。读端要等处理完一页再记下位置，否则会跳过还没读到的记录。示例只模拟断线，没有删除任何历史。

## Resume alert grouping after a crash

Open [the five-step replay](mount.html#resume). A process commits three synthetic wristband messages to SQLite, then exits without returning its result. Should a second process open more notifications when the caller tries again?

| Step | Distinct records on disk | Review notifications on disk | What to check |
| --- | ---: | ---: | --- |
| Restart | 3 | 2 | The first process exited with code 73 and empty stdout. |
| Retry first batch | 3 | 2 | All three messages are recognized. No group opens. |
| Continue | 8 | 5 | The next six messages include one old retry. A/S1/#3 joins the original group across the restart. #4 starts the next group at exactly five seconds. |
| Conflict | 8 | 5 | A valid #7 precedes a conflicting #1. Neither change survives. |
| Replay all | 8 | 5 | Nine retries create zero new notifications. |

### Reproduce the worker exits

From the project directory with Python 3.9+ and Node 20+, run

```sh
python3 -B mount_demo.py --restart-demo
python3 -B -m unittest -v test_mount.PersistentMergeTests test_mount_demo
python3 -B mount_demo.py --check
```

The first command uses a fresh temporary database and separate processes. The browser replays their recorded results. Steps 1 and 4 show a fresh snapshot from an empty input because the failed process did not return a report. A dash means no count was returned by that operation. The tests also exit the process after an insert before commit, retry after commit without an acknowledgement and start two writers on the same batch.

### Try your own synthetic batches

The following commands create a temporary directory with fake data. The first two messages start one group. The next batch repeats #1, adds #3 at four seconds and opens a new group at five. Run the same batch again and check that `notifications` falls from 1 to 0 while `total_notifications` remains 2.

```sh
work=$(mktemp -d)
python3 -B - "$work" <<'PY'
import json, sys
from pathlib import Path
def event(i, t):
    return dict(device="A", session="S1", activity="pour_water", seq=i, second=t)
for name, rows in [("first", [event(1, 0), event(2, 1)]),
                   ("next", [event(1, 0), event(3, 4), event(4, 5)]),
                   ("bad", [event(5, 6), event(1, 9)]), ("empty", [])]:
    (Path(sys.argv[1]) / (name + ".json")).write_text(json.dumps(rows), encoding="utf-8")
PY
for name in first next next
do
  python3 -B mount.py --events "$work/$name.json" --merge-window 5 --state "$work/review.db"
done
python3 -B mount.py --events "$work/bad.json" --merge-window 5 --state "$work/review.db"
test "$?" -eq 2
python3 -B mount.py --events "$work/empty.json" --merge-window 5 --state "$work/review.db"
```

**Failure case.** The bad file changes the timestamp for an existing ID. Expect exit 2 and no JSON report. The final snapshot still contains four events across two groups, with no #5. Use an unused local database path. Keep the same window for the life of a database. Changing it or pointing to an unrelated populated database fails. Omitting `--state` runs the original single-batch calculation.

**Reading the output.** The fields `received`, `unique`, `retries` and `notifications` count arrivals, new records, repeated arrivals and newly opened review groups in the current call. The fields `total_unique`, `total_notifications` and `groups` describe the cumulative snapshot. Use the group’s device, session and first sequence number to identify an existing review row when later events extend it. A zero increment can occur after a lost reply. Use the full snapshot to recover earlier groups.

**Limits.** AI-assisted implementation. The movement messages and failure points are synthetic. The processes and SQLite transactions are real. One local writer holds a lock per batch. Distinct new IDs must arrive in order per device session. By default each batch returns the entire history, so snapshot cost and storage grow with use. No automatic expiry, external notification delivery or clinical validation. A committed review group does not prove that anyone received a push message.

**中文上手**　打开页面点“中文”，依次点“重启”“重发首批”“接收后续”“编号冲突”“全部重放”。看“本步新增通知”和下方原始编号。重发首批时新增 0 条，第 4 秒到来的记录可以接到上次的通知里。编号冲突时，连这批前面刚写的第 7 条也会一起撤销。网页展示本地程序的实测结果，手环数据为模拟。

## How a sensor turn can reverse the model ranking

Try the [notification grouping replay](mount.html#merge) for a two-device example with retries and a conflicting record. See [reproduction steps](#group-repeated-alerts-without-losing-their-ids).

Open [the standalone explorer](mount.html). Select **0%**, **10%** and **17%**. Each row asks what would happen if all rotated clips had that particular turn. The rest keep their recorded axes. The bars show the difference in expected correct counts, with zero at the center. The scale changes with the slider.

The model using all three axes starts ahead by 26 correct predictions. At **10%**, the choice depends on the mounting pattern. If all affected recordings turn around Y by 180°, the axis model trails by 2.60 expected correct labels per 705 clips. A 90° turn around Z instead puts it ahead by 10. At **17%**, magnitude alone leads in all six scenarios. This is a reason to measure orientation in a field trial before picking a classifier.

## Reproduce offline

Use Python 3.9+ and Node 20+ in this directory. No dependencies or sensor downloads are needed. The overall and matrix modes return counts multiplied by 100 so that comparisons use integers. For example, 47040 means 470.40 expected correct labels.

```sh
python3 -B mount.py --percent 10
python3 -B -m unittest -v test_rotation test_mount test_mount_demo
python3 -B mount_demo.py --check
```

A failure case is `python3 -B mount.py --percent 101`. Expect exit code 2 and no score. Tests also remove a frame, alter a confusion matrix without changing its diagonal, and construct an exact tie. A tie cannot produce a strict winner. The page tests run the embedded JavaScript against a small stand-in for the DOM. They do not verify browser layout. To regenerate the snapshot after reviewing any source change, run `python3 -B mount_demo.py`.

## How to read the range

The [rotation experiment](ROTATION.md) uses the same 705 held-out recordings from 16 people across all frames. The two nearest-centroid classifiers use either 60 features including the axes or 15 based on magnitude alone. The [aggregate counts](rotation.json) precede manual review. These are separate from the neural network scores.

Let p be the fraction of all clips rotated. If a direction scored C correct on the original experiment's rotated set, its expected total is (1 − p) × 499 + p × C. With arbitrary proportions across the six turns this total is a weighted average of their six results. The smallest and largest values therefore bound all such mixtures. Magnitude alone stays at 473. The extreme ties occur at 26 / (499 − 213) and 26 / (499 − 339), about 9.09% and 16.25%. The slider uses integer percentages. The range measures sensitivity to direction and carries no statistical confidence level.

**Limits.** AI-assisted analysis using [public UCI 283 aggregates and attribution](MODEL.md#data-credit). Only the baseline counts come from held-out data. Coordinate transformations and mixture shares are synthetic. The mixture assumes rotation is independent of wearer, activity and difficulty. A subgroup that wears the device differently could violate that assumption. The same recordings recur across scenarios. Physical remounting, changes of wrist, drift, live accuracy and clinical use remain untested. No raw signals or identifiers are bundled.

## 中文上手

打开网页，点右上角“中文”。依次点 0%、10%、17%。这三个数字表示有多少比例的记录发生了模拟坐标旋转。10% 时比较 Y +180° 和 Z +90° 两行，差值一负一正。只看旋转比例还不足以决定选哪种模型，要看方向。17% 时，六行差值全为负，只看加速度大小的模型在这六种情景下都领先。小数是平均预期，不是实际测到了半段动作。这个实验没有让人重新佩戴手环，也不能当成医疗结论。

## Find the errors behind an overall win

Open the activity panel below the rotation table and click **Try stairs · 10%**. This resets the slider to 10%, selects Z +90° and uses stair climbing as the true activity. Each model labels the same 102 stair clips. Read down its column to see where those labels went. The highlighted row contains correct labels. The remaining rows are specific mistakes.

| Expected counts at 10% Z +90° | Axis | Magnitude |
| --- | ---: | ---: |
| Correct across all 705 clips | 483.00 | 473.00 |
| Correct across 102 stair clips | 33.30 | 70.00 |
| Stairs labeled as walking | 63.10 | 19.00 |

An overall lead of ten correct labels hides a large difference on stairs. Select **Get out of bed** without changing the rotation. On that activity the axis model leads with 77.80 versus 51.00 expected correct labels out of 101. A product team evaluating stair recognition should track that activity separately before deciding which model to test on hardware.

Run the following in the project directory to reconstruct the table from the public report.

```sh
python3 -B mount.py --percent 10 --frame z90
python3 -B -m unittest -v test_mount test_mount_demo test_rotation
python3 -B mount_demo.py --check
```

The optional frame flag returns two seven-by-seven confusion matrices. Rows are true activities and columns are predictions in the order in [rotation.json](rotation.json). Divide each integer by 100. For example, the first row and last column of the axis model (full) give 6310, or 63.10 expected stair clips labeled as walking. Without rotation that cell is 68. Under Z +90° it is 19. The estimate is 0.90 × 68 + 0.10 × 19. A frame of identity is rejected with exit code 2. Use a 0% share with any listed turn to reproduce the unrotated counts.

The Python checks independently accumulate changes one percentage point at a time. The page stores only the endpoint matrices and interpolates in the browser. Node checks the displayed numbers and bar widths for 101 shares, six directions, seven true labels, seven predictions and two models. This AI-assisted analysis reuses aggregate measurements and simulates the same rotation proportion for every activity. It cannot identify shared errors on particular recordings or establish performance on a new wearer.

**中文上手**　点“中文”，在下方点“试一下上楼 · 10%”。先看 705 段的总体结果，再读“走路”这一行。这里选的是实际动作“上楼”，所以“走路”表示把上楼错认成了走路。改选“起床”，比较两个模型的正确行。页面中的小数是模拟期望，不能理解成真实采集了半段动作。

## What fraction of alerts can you trust?

Open [the alert panel](mount.html#alerts). Start with **Try stairs · 10%** and select **Rare · 1%**. Now switch to **Frequent · 20%**. The upper tables keep their original class mix. Only the alert panel changes. It asks how often a prediction of stairs is correct, even when stairs are rare. Each clip labeled as the target triggers one simulated alert.

| Stairs in 1,000 clips | Model | Correct alerts | False alerts | Precision |
| ---: | --- | ---: | ---: | ---: |
| 10 | Axis | 3.26 | 39.24 | 7.7% |
| 10 | Magnitude | 6.86 | 59.10 | 10.4% |
| 200 | Axis | 65.29 | 31.71 | 67.3% |
| 200 | Magnitude | 137.25 | 47.76 | 74.2% |

At 1%, magnitude finds more stairs and has higher precision. It also sends nearly 20 additional false alerts per 1,000 clips. A team with limited review time should compare the number of false alerts alongside missed events. The two sliders describe separate assumptions. The first rotates 10% of clips about Z by +90°. The second changes how often stairs occur.

### Reproduce the estimates

Run from the project directory. Alert counts are in clips per 1,000 and precision is a fraction between 0 and 1. The display rounds only at the end.

```sh
python3 -B mount.py --percent 10 --frame z90 --activity climb_stairs --prevalence 1
python3 -B mount.py --percent 10 --frame z90 --activity climb_stairs --prevalence 20
python3 -B mount.py --percent 100 --frame x180 --activity pour_water --prevalence 1
python3 -B -m unittest test_rotation test_mount test_mount_demo
python3 -B mount_demo.py --check
```

Read the stairs prediction column of the mixed matrix. In the axis model, 33.30 of 102 actual stair clips and 23.90 of 603 other clips trigger a stairs alert. For a hypothetical 10 stair clips, correct alerts average 10 × 33.30 / 102. False alerts average 990 × 23.90 / 603. Divide correct alerts by all alerts to get precision. The third command reproduces a failure. The axis model never predicts pouring water under X +180°. With zero alerts its precision is undefined, shown as a dash in the page and null in JSON. Changing the last argument to 101 rejects the run with exit code 2.

**Scope.** This AI-assisted projection reweights public held-out counts. It assumes that only the frequency of the selected activity changes, the other six stay in the same relative proportions and each class keeps its conditional prediction rates. It excludes unfamiliar movements, idle periods, repeated notifications, time correlations and user-specific shifts. The figures describe hypothetical clips, with no daily alert forecast, new training, hardware trial or medical validation. Tests compare browser-script output against Python across 840 settings with a simulated DOM.

**中文上手**　打开页面点“中文”，再点“直接查看上楼误报模拟”。保持 10% 的记录绕 Z 轴旋转 90°，依次点“少见 · 1%”和“常见 · 20%”。前者表示 1,000 段里只有 10 段在上楼。三轴模型报对约 3 次，误报约 39 次。后者有 200 段上楼，提示中报对的比例升到约 67%。模型没有变，变化的是上楼出现的频率。回到上方选“倒水”、X +180°、旋转比例 100%，再看下方三轴模型的短横线。它一次倒水也没报出来。这里用公开数据做假设推算，不能换算成真实用户每天收到的提示次数。

## Should the model trigger an alert at all?

Open [Compare alert policies](mount.html#decision). Select **Try pouring · 1% frequency**. This sets 10% of clips to Z +90°, with pouring present in 10 out of 1,000 hypothetical clips. Select **5**, **6** and **7** in turn. Each false alert costs one point. The slider sets the points for missing a real pour. Lower totals are better.

| Policy | Misses | False alerts | Loss at 5 | Loss at 6 | Loss at 7 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Axis | 3.75 | 34.36 | 53.11 | **56.86** | 60.61 |
| Magnitude | 3.50 | 36.00 | 53.50 | 57.00 | **60.50** |
| Never alert | 10.00 | 0.00 | **50.00** | 60.00 | 70.00 |
| Always alert | 0.00 | 990.00 | 990.00 | 990.00 | 990.00 |

The magnitude model avoids 0.25 expected misses at the price of about 1.64 extra false alerts per 1,000 clips. At six points per miss, that benefit is worth 1.50 points. At seven it is worth 1.75. The two models swap places even though their predictions stay fixed. At five points, both models lose to silence. This failure exposes the need to specify a minimum detection requirement if missing every event is unacceptable.

### Reproduce and challenge the ranking

Use Python 3.9+ and Node 20+ from this directory. Open the teammate panel to get the command for your current inputs. Run it against the same project revision. No recordings leave the device.

```sh
python3 -B mount.py --percent 10 --frame z90 --activity pour_water --prevalence 1 --miss-cost 6
python3 -B mount.py --percent 100 --frame x180 --activity drink_glass --prevalence 1 --miss-cost 10
python3 -B mount.py --percent 3 --frame z90 --activity drink_glass --prevalence 17 --miss-cost 6
python3 -B -m unittest test_mount test_mount_demo test_rotation
python3 -B mount_demo.py --check
```

The second case gives both models 87 points and retains both winners. The third case shows 213.36 for each model, but the axis model scores about 213.35936 against 213.36364. The page flags this rounding effect. Try a miss penalty of 0 to get exit code 2. The supported range is 1 through 100 in whole points.

The score is false alerts plus missed targets times the chosen penalty. Python uses fractions. The page uses integer numerators with a shared denominator and groups consecutive penalties that yield the same winners. A Node test expands those ranges and checks all 100 weights across 42 scenarios against Python. The simulation reuses the assumptions of the alert panel. It compares four fixed rules, with no threshold tuning or new training. Differences of a fraction of a point carry no claim of statistical significance. The AI-assisted example uses public aggregates and hypothetical preferences. No field costs, clinical risks, notification delays or review capacity were measured.

**中文上手**　点“中文” → “比较漏报与误报” → “倒水示例”。依次点 5、6、7，观察绿色行。假设每 1,000 段里有 10 段倒水，每次误报记 1 分。漏报一次记 5 分时，从不提示的分数最低，但它漏掉了全部 10 次。调到 6 分时三轴模型最低，调到 7 分时仅幅值模型最低。模型没换，变的是你有多在意漏报。分数是模拟偏好，不能换算成钱或医疗风险。展开“把这组参数发给同事复算”，可以复制当前场景的复现命令。

## Can the team review the alerts?

Open [Check alert capacity](mount.html#limits) and select **Try pouring · 42 alerts**. The team wants to detect at least 63% of real pours while reviewing at most 42 alerts on average per 1,000 clips. In this simulation, 1% of clips are pours, 10% of the axes rotate by Z +90° and a missed pour costs five points. These are illustrative product requirements.

| Policy | Real pours detected | Total expected alerts | Why it fails at 42 |
| --- | ---: | ---: | --- |
| Axis | 62.5% | 40.61 | Below 63% |
| Magnitude | 65% | 42.50 | Above 42 |
| Never alert | 0% | 0 | Misses all pours |
| Always alert | 100% | 1,000 | Above 42 |

No rule qualifies. Click **Use minimum feasible budget**. With an integer budget of 43, magnitude qualifies. Alternatively, reset the example and lower the detection requirement to 62%. The axis model now qualifies even at 41. Changing a requirement needs product agreement. The page only simulates the change.

Detection is correct alerts divided by actual target clips. Volume includes correct and false alerts. Both comparisons include equality. The solver filters out failures before ranking by loss and preserves ties. It reports the ceiling of the smallest expected volume among policies meeting the detection requirement. Without target clips, recall is undefined and a positive requirement yields no feasible budget. Set the floor to zero to disable it. The unconstrained comparison above remains unchanged.

### Reproduce the boundary cases

Run these commands from the project directory with Python 3.9+ and Node 20+. Change 42 to 43 for the first case and 404 to 405 for the second.

```sh
python3 -B mount.py --percent 10 --frame z90 --activity pour_water --prevalence 1 --miss-cost 5 --min-recall 63 --max-alerts 42
python3 -B mount.py --percent 0 --frame z90 --activity getup_bed --prevalence 52 --miss-cost 5 --min-recall 70 --max-alerts 404
python3 -B -m unittest test_mount test_mount_demo test_rotation
python3 -B mount_demo.py --check
```

In the second case the axis model expects about 404.00236 alerts. A rounded display could suggest it fits. The panel shows **>404** and rejects the policy. An empty best list is a valid outcome. Incomplete constraint pairs or an alert budget above 1,000 produce exit code 2. Python uses exact fractions and the page compares integer counts before formatting.

**Scope.** This AI-assisted exercise reuses public UCI 283 aggregate results with hypothetical rotation, activity mix and staffing limits. The budget constrains a mean. It cannot bound the alerts in a particular batch. It does not simulate queues, bursts, real staffing levels or clinical performance. The two constant rules are reference points. No live alerts are sent.

**中文上手**　点“中文” → “检查提示容量” → “试试倒水案例”。如果一次漏报算 5 分，只追求低分会选“从不提示”，但这会漏掉每次倒水。加上至少识别 63% 的要求后，平均每千段最多处理 42 条提示时四种策略都不达标。点“采用最低所需上限”，上限会变成 43，仅幅值模型达标。展开“复现这次容量检查”可以复制命令让同事复算。这是模拟平均值，不保证某一批提醒不会超过 43 条。

## How often does a batch overflow?

Open [Batch risk](mount.html#risk), click **Pouring · 43 slots** and compare the mean check above with the risk panel. Click **Apply required capacity**. With the detection minimum held at 63%, the magnitude model detects 65% of pours and the axis model detects 62.5%. Only magnitude and the always-alert control qualify for the capacity calculation.

| Slots per batch | Chance of more alerts than slots, magnitude model | Meets 95% coverage |
| ---: | ---: | --- |
| 43 | 42.86% | No |
| 52 | 6.21% | No |
| 53 | 4.62% | Yes |

The mean of 42.5 alerts hides variation between batches. For this example, 90%, 95% and 99% coverage need 51, 53 and 58 slots respectively. These are model-based projections. The axis model needs only 51 at 95% but fails the detection requirement. Setting the detection minimum to zero admits the silent policy, which needs no slots and finds no targets.

### Reproduce offline

Use Python 3.9+ and Node 20+ in this directory. Change the cap from 43 to 52 and 53. The output reports risk as a fraction, each rule's budget, whether it passes the recall floor and the smallest budget among qualifying rules. No qualifying rule gives a null required budget. The miss penalty stays in the shared scenario for the other panels. It does not affect the alert count distribution.

```sh
python3 -B mount.py --percent 10 --frame z90 --activity pour_water --prevalence 1 --miss-cost 5 --min-recall 63 --max-alerts 43 --coverage 95
python3 -B -m unittest test_mount test_mount_demo test_rotation
python3 -B mount_demo.py --check
```

A coverage argument of 97 exits with code 2. Omitting coverage keeps the separate mean calculation. The tests independently sum integer binomial weights for the pouring example, check tiny upper tails, compare the page logic with Python and cover always-alert and never-alert rules.

### What the calculation assumes

Each batch draws 1,000 independent clips with the same underlying probabilities. Pouring has probability 0.01 per draw, so the batch can contain more or fewer than ten pours. The other activity proportions follow the held-out mix. Ten percent of clips independently rotate by Z +90°. The magnitude model flags a clip with probability 0.01 × 0.65 + 0.99 × (22 / 605) = 0.0425. For X drawn from Binomial(1000, 0.0425), overflow at capacity c means X > c. Exactly filling the slots is allowed. Find the smallest integer c whose upper tail is at most 1 minus the coverage target. Both implementations build relative probabilities from the mode to avoid starting with a vanishing probability. The page marks tiny nonzero risks below display precision. Extreme tails can underflow in floating-point calculations.

This AI-assisted analysis uses public UCI 283 aggregate counts and synthetic batches. It assumes fixed alert rates and does not model uncertainty in those rates, repeated movements, queue carryover or a shift schedule. Real wrist recordings can cluster. Coverage applies to the number of alerts, with no per-batch guarantee on recall. There is no hardware or clinical validation.

**中文上手**　打开页面点“中文” → “查看超量风险” → “倒水 · 43 条”。看仅幅值模型的橙色条，约 42.86% 的模拟批次会超量。点“采用所需容量”，容量变成 53，风险降到约 4.62%。把目标改成 99%，需要 58 条。这里假定每段动作独立随机出现，实际动作可能连续发生。结果用于比较假设，不能保证真实排班一定够用。

## When alerts arrive in bursts

A reviewer can handle 53 alerts per batch of 1,000 clips. Would that still cover 95% of batches if consecutive clips triggered together? Open [Batch risk & bursts](mount.html#risk), select **Pouring in bursts · 53 slots** and read the magnitude card. The independent comparison uses the same capacity, detection floor and per-clip rate. Try **Apply required capacity**, then reduce it by one.

| Clips per group | Mean alerts | Chance of exceeding 53 | Minimum slots for 95% coverage |
| ---: | ---: | ---: | ---: |
| 1 | 42.5 | 4.62% | 53 |
| 2 | 42.5 | 12.41% | 58 |
| 5 | 42.5 | 23.30% | 65 |
| 10 | 42.5 | 25.23% | 80 |
| 20 | 42.5 | 35.78% | 100 |

**Failure case.** With groups of five, both 53 and 54 slots fail equally often because alert totals are multiples of five. At 64 slots, 8.63% of batches still overflow. At 65 slots, that falls to 4.76%. An exact fill counts as success. The axis classifier misses the 63% recall floor, even when the review budget is sufficient.

### Reproduce the comparison

From this directory, run the following commands with Python 3.9+ and Node 20+. Read the `norm` entry in `policies`. Change `--max-alerts` to 64 and 65 to test the boundary.

```sh
for b in 1 2 5 10 20
do
  echo "Group size $b"
  python3 -B mount.py --percent 10 --frame z90 --activity pour_water --prevalence 1 --miss-cost 5 --min-recall 63 --max-alerts 53 --coverage 95 --block-size "$b"
done
python3 -B -m unittest test_mount test_mount_demo test_rotation
python3 -B mount_demo.py --check
```

Leaving out `--block-size` preserves the independent calculation. An unsupported size such as 4 or a size without a coverage target exits with code 2. Tests compare exact integer probability sums with the Python results and check the page logic across all five sizes, six rotations, seven labels and three coverage targets.

### Interpretation and limits

For group size b, split 1,000 clips into 1,000/b independent groups. Each group triggers b separate alerts with probability p, otherwise zero. The count is b times a binomial variable with 1,000/b draws and success probability p. Its mean stays at 1,000p and its variance is b times the independent variance. Overflow occurs when the number of triggering groups exceeds floor(capacity/b). The risk need not increase with every change in b because possible totals move in discrete steps.

This AI-assisted stress test uses the public UCI 283 aggregate results for the single-clip probability. Grouping is synthetic. The example assumes perfect agreement within groups and no merging of repeated notifications. It does not infer run lengths from wearers or estimate delays, queue carryover or clinical outcomes. Validate those assumptions with time-ordered clips before using the result for staffing.

**中文上手**　点“中文” → “查看超量风险” → “连续倒水 · 53 条”，看“仅幅值”卡片。假设每 5 段动作一起触发，每条都需要人工处理，平均数量不变，但约每 4 批就有 1 批处理不完。点“采用所需容量”调到 65 条，再退到 64 条，就能看出哪一档满足 95% 目标。分组是人为设定的压力测试，没有从真实佩戴者身上测出这个连续长度。

## Group repeated alerts without losing their IDs

Open [Group repeated alerts](mount.html#merge). Select **Retries only**, then **Group for 5 seconds**. The example feeds nine synthetic messages from two devices into an offline review queue. One is a late retry. There are eight distinct records and five review notifications. The grouping step saves three reviews in this example. Each row retains its device, session, activity, first and last timestamps and original sequence IDs.

In session S1, device A flags pouring at seconds 0, 1, 4, 5 and 6. At five seconds, the first notification covers [0, 5) and holds #1, #2 and #3. The alert at second 4 does not extend that window. At exactly second 5 a second notification opens for #4 and #5. Move the slider to six seconds. The count stays at five notifications overall, but #4 now belongs to the first row. Check the IDs as well as the count.

### Reproduce with Python 3.9+ and Node 20+

Run in the repository directory. The sample files live in a fresh temporary folder. The page embeds Python outputs for windows 0 through 10. The CLI accepts other ordered batches and windows through 60.

```sh
work=$(mktemp -d)
python3 -B - "$work" <<'PY'
import json, sys
from pathlib import Path
from mount_demo import replay_examples
samples = replay_examples()
for key in ("events", "invalid"):
    (Path(sys.argv[1]) / (key + ".json")).write_text(json.dumps(samples[key]), encoding="utf-8")
PY
python3 -B mount.py --events "$work/events.json" --merge-window 0
python3 -B mount.py --events "$work/events.json" --merge-window 5
python3 -B mount.py --events "$work/invalid.json" --merge-window 5
test "$?" -eq 2
python3 -B -m unittest test_mount test_mount_demo
python3 -B mount_demo.py --check
```

**Failure case.** Select **Simulate ID conflict**. The last message reuses A/S1/#1 but changes the activity to drinking. The CLI exits with status 2 and emits no partial report. The page clears all rows. Replay the original trace with **Group for 5 seconds**.

### Input contract

Supply a UTF-8 JSON array. Every record must have exactly these fields.

- `device` and `session` each contain 1–32 ASCII letters, digits, underscores or hyphens.
- `seq` starts at 1 or higher. `second` is elapsed time starting at zero or higher. Both are integers up to 9007199254740991.
- `activity` is one of climb_stairs, drink_glass, getup_bed, pour_water, sitdown_chair, standup_chair or walk.

Within a device session, new sequence numbers increase across all activities and time cannot go backwards. Gaps are allowed. Streams may interleave. An identical retransmission is ignored even after newer records. A conflicting reuse fails. A zero window disables grouping while retaining retry checks. Only matching device, session and activity share a notification. Output follows the order in which groups first opened. Each group's end is the last observed timestamp.

**Limits.** AI-assisted implementation with invented event times. The trace is independent of UCI aggregates and the previous batch-risk model. A longer window may group distinct actions. No accuracy improvement is implied. Without `--state`, IDs stay in memory for a single invocation. Use the SQLite mode above for retries across batches. Review window boundaries before using the counts. No clinical validation.

**中文上手**　点“中文” → “合并重复提醒” → “只去重”，9 条消息里去掉 1 条重发。再点“合并 5 秒内提醒”，8 条记录变成 5 条通知，序号都在。把滑块从 5 秒拖到 6 秒，第 5 秒的第 4 条记录会换组。点“模拟编号冲突”可以看到程序拒绝错误数据。这里展示单批模拟消息。跨批次重启演示见页首，未接入真实设备。
