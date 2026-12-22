# Recover the last sequence number after a lost reply

[Five snapshots](marker.html) · [Measured trace](marker_results.json) · [Earlier local comparison](SESSION.md)

A recording has three motion events. A remote reviewer has only two. To tell whether the recording is complete, the reviewer needs the final sequence number. That number can itself be delayed or acknowledged incorrectly.

## Reproduce offline

Use Python 3.9+ on Linux or macOS with SQLite 3.24+ and local TCP enabled. Run from this directory. All databases are temporary.

```sh
python3 -B marker_demo.py --check
python3 -B -m unittest -v test_marker_store test_marker_delivery
```

The first command launches four fresh sender processes and compares the trace and page with the checked-in files. Run without `--check` to regenerate them. Open `marker.html` offline and expand each evidence panel. The page displays a recorded run. The Python command performs the network and database operations.

| Step | Receiver decision for end marker | Sender still owes marker | Receiver coverage |
| --- | --- | --- | --- |
| Port bound without a listener, exit 71 | None | Yes | 2 received, total unknown |
| Commit, close TCP before replying, exit 72 | 201, reply lost | Yes | 2 of 3 |
| Reopen both databases, retry, exit 73 | 200, same marker | No | 2 of 3 |
| Fresh process after confirmation | No request | No | 2 of 3 |
| Send event 3 on its own route | No marker request | No | 3 of 3 |

The child checks the delivery outcome before calling `os._exit`. The parent checks exit codes, server counters and durable state after each attempt. Failures leave the marker eligible for retry. The event queue is independent.

## Integration contract

1. Call `session_seal.seal(db, device, session)` after issuing the last event. The immutable seal is the outbound work item. A new recording needs a fresh session ID.
2. Call `marker_delivery.deliver(sender_path, device, session, port)` once per attempt. The lab posts up to 1024 bytes of UTF-8 JSON to `/v1/session-end` on 127.0.0.1. Both sides require exactly `application/json` and a single explicit content length for a successful exchange.
3. The receiver commits a row keyed by device and session. It returns 201 for the first insert, 200 for an identical retry, and 409 for a conflicting final number. Investigate a conflict before retrying. The original value is preserved.
4. Only a 201 or 200 with the exact matching receipt can confirm the local seal. Wrong session, boolean sequence, extra fields and duplicate JSON keys fail validation. No SQLite write lock spans a network request.
5. Use `marker_store.received(db, device, session)` to load the receiver evidence. If absent, the total is unknown. Otherwise pass the marker to `session_audit.audit` for a snapshot of stored sequence numbers. This check cannot establish payload quality or downstream processing.

Example request and successful receipt

```json
{"device":"unit","session":"run","final_seq":3}
```

```json
{"stored":{"device":"unit","session":"run","final_seq":3}}
```

## Scope

AI-assisted engineering exercise using synthetic labels, actual local HTTP, separate SQLite files and injected failures. The receiver handles one request at a time. Multiple senders can race and submit duplicates. This requires one trusted, stable sender and receiver database pairing. A restored or replaced receiver needs reconciliation. There is no authentication, TLS, retry scheduler or real sensor. Never expose this lab or send personal data. No physical power failure or wide-area network was tested.

## 中文上手

打开同目录的 marker.html，展开第 2 至第 4 步。设备说“这次共 3 条”，接收端记下了这个数字，但回信在途中丢了。设备重启会再发一次，接收端认出这是同一份记录。设备保存回信后，再重启就不会重发。此时还缺第 3 条动作，直到最后一步才真正收齐。运行上面的两条命令可以重做实验。故障由程序在本机模拟，重试由演示脚本发起。
