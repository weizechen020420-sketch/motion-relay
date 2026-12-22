# Which 01:30 shift owns the alert?

[Read the three handoffs](brief.html) · [How incidents are recorded](INCIDENTS.md)

On 1 November 2026 in New York, 01:30 occurs twice. A team using a wall-clock string as a unique key could overwrite the first shift. This report uses instants with explicit offsets. At the first handoff two uploads have missed their first-event deadline. One hour later only B02 still needs attention.

| End in UTC | New York | Hong Kong | Carried in | New | Cleared | Hand over |
| --- | --- | --- | ---: | ---: | ---: | --- |
| 05:30 | 01:30 UTC−04 | 13:30 | 0 | 2 | 0 | A01, B02 |
| 06:30 | 01:30 UTC−05 | 14:30 | 2 | 0 | 1 | B02 |
| 07:30 | 02:30 UTC−05 | 15:30 | 1 | 0 | 1 | None recorded |

B02 becomes overdue exactly at 05:30 UTC. The outgoing shift counts it once. The next shift inherits the alert without opening another one. B02's first event arrives at 06:31 UTC. Rebuilding the 06:30 report still shows B02 as outstanding. Both recoveries mean ACTIVE. Without an end marker the receiver cannot certify completeness.

## Reproduce offline

Use Python 3.9+ with IANA time zone data on Linux or macOS. Run from this directory.

```sh
python3 -B -m unittest -v test_shift_brief test_brief
python3 -B brief_demo.py --check
```

The replay creates an isolated SQLite receiver and journal, takes seven observations, then reads all three shifts **after** the recoveries. It compares the UTF-8 page byte for byte. Omit `--check` to rebuild the sample. To see just the middle shift and reproduce a rejected request, run the following in a shell.

```sh
python3 -B - <<'PY'
from pathlib import Path
import subprocess, sys, tempfile
from brief_demo import simulate

with tempfile.TemporaryDirectory() as tmp:
    journal = simulate(Path(tmp))
    cmd = [sys.executable, "-B", "brief.py", journal, "2026-11-01T01:30:00-04:00"]
    subprocess.run(cmd + ["2026-11-01T01:30:00-05:00", "--json"], check=True)
    late = subprocess.run(cmd + ["2026-11-01T07:30:01Z"], capture_output=True)
    assert late.returncode == 2 and late.stdout == b""
    print("Rejected an end time one second beyond the last observation")
PY
```

## Use a private journal

Read an existing journal produced by `incidents.py check`. Substitute the actual path and shift boundaries. Keep the export private and use a new output file, separate from the database. HTML shows UTC plus the requested zones. The defaults are New York, London and Hong Kong. JSON emits whole Unix seconds.

```sh
python3 -B brief.py ../private/journal.db 2026-11-01T01:30:00-04:00 2026-11-01T01:30:00-05:00 --zone America/New_York --zone Asia/Hong_Kong
```

- Start is exclusive and end inclusive. The start snapshot carries all previously unresolved incidents, including transitions at the start. CHANGE updates the reason without increasing the count. A recovery followed by another opening is a new episode.
- A report succeeds with exit 0 even when work remains. Check carry_out. Exit 2 and empty stdout indicate invalid input, unavailable evidence or a bad journal. Do not treat this as a clear shift.
- The reader validates the full retained history and cursor in one read-only transaction. Later valid events never change an earlier shift. Invalid later rows can block export. The scan costs time proportional to history length.
- The last observation must reach the deadline. The journal does not retain the first observation or each quiet check. A blank interval cannot establish uninterrupted coverage. Use a retained, trusted journal per receiver. This tool cannot detect all deletions or verify that a handoff was accepted.
- AI-assisted engineering demo. Synthetic IDs, schedules and clock with real SQLite transactions. No patient data, external messaging, live device or medical validation. Only aliases, incident numbers, states and timestamps appear in the incident lists.

## 中文上手

打开演示，看橙色的“待交接”从 2 变到 1，再变到 0。纽约两个凌晨一点半相隔一小时，香港对应下午一点半和两点半。B02 恰好在第一次交班时超时，第二班直接接手，不重复报新故障。它在香港时间 14:31 才上传，所以回看 14:30 的记录仍然要跟进。解除告警只表示开始上传，不能据此判断数据收齐。若最后一次检查早于交班时间，程序拒绝生成报告。
