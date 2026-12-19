# When the wearable goes offline

Can the receiver get uncertain predictions in time for human review? The [experiment](relay.py) compares two ways of draining the same outbox. All 72 events are synthetic. One event appears each virtual second, starting at zero. Every sixth event starting at sequence 1 requests review. The remaining labels rotate through seven activities. No waveform leaves the simulated device.

## Reproduce the results

Run from this directory with Python 3.9 or newer and the standard library.

```sh
python3 -B -m unittest test_relay
python3 -B relay.py --check
```

The check rebuilds all eight runs in memory and compares the bytes to [relay.json](relay.json). To intentionally regenerate that file, run `python3 -B relay.py > relay.json`. Each case contains separate `fifo` and `priority` results. Inspect `events` for each decision and `timeline` for queue depth and cumulative unique receipts.

## What changed

Counts below use the same 5-second deadline, inclusive. On-time and eventual delivery both use all emitted events as the denominator. A missing event therefore counts against both rates.

| Link | Policy | On time | Reviews on time | Other on time | Eventually received | Peak backlog |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Connected | Both | 72/72 | 12/12 | 60/60 | 72/72 | 0 |
| Offline 20 s | FIFO | 43/72 | 7/12 | 36/60 | 72/72 | 20 |
| Offline 20 s | Review first | 44/72 | 9/12 | 35/60 | 72/72 | 20 |
| Lost acknowledgements | Both | 72/72 | 12/12 | 60/60 | 72/72 | 1 |
| Limited storage | FIFO | 55/72 | 9/12 | 46/60 | 60/72 | 12 |
| Limited storage | Review first | 54/72 | 9/12 | 45/60 | 60/72 | 12 |

**Look at sequences 31 and 42 in the outage run.** Prioritizing reviews cuts the delay for review 31 from 11 to 3 seconds. Ordinary event 42 moves from 5 to 6 seconds and misses its deadline. The longest delay rises from 20 to 21 seconds. Under limited storage, prioritization saves no extra reviews and costs another on-time ordinary event. The shorter queue improves some deadlines by discarding earlier work. Check coverage alongside timeliness.

## Mechanics

1. During seconds 12 through 31 inclusive, the outage and limited links are down. The other two stay online. An online sender first removes queued messages older than the time to live. The default is 60 seconds. While offline, expiry scans pause.
2. A new message enters a 32-slot buffer. On overflow the oldest queued message is evicted under either policy. The limited case uses 12 slots and an 8-second lifetime. Eight events are evicted while offline, then four expire at reconnect.
3. Each online tick sends up to two distinct messages. FIFO uses sequence order. Review first sends reviews in sequence order, then ordinary labels in sequence order. A lost acknowledgement leaves the message eligible to retry on a later tick. In the acknowledgement case the first replies to sequences 7, 16, 28, 35, 59 and 69 are lost.
4. The receiver stores the first arrival per `(device, session, sequence)` and rejects conflicting payloads. Retries preserve the original timestamp. The acknowledgement case takes 78 attempts for 72 unique receipts. An outstanding acknowledgement can therefore increase backlog even after delivery.
5. Backlog is sampled after sending and acknowledgements. The simulation continues until the outbox drains. Unique receipts equal on-time plus late events. Missing events equal evictions plus expirations. Each event has exactly one final status.

## Try a different prediction sequence

```python
from relay import simulate

labels = ["walk"] * 30 + ["review"] + ["walk"] * 41
for policy in ("fifo", "priority"):
    run = simulate(labels, "outage", policy, device="demo", session="batch_1")
    print(policy, run["events"][30], run["received"] / len(labels))
```

Supply a nonempty iterable of short, non-identifying label codes. Map each abstention to `review`. Labels, device and session keys must start with a lowercase ASCII letter and contain up to 32 lowercase letters, digits, underscores or hyphens. The adapter models a fresh run with one label per second regardless of the original sampling rate.

The experiment uses a virtual clock, in-memory state and deterministic failures. It measures simulated delivery delays. Real networks, persistent storage, energy use and actual human response times remain untested.

For a separate local persistence test, [inspect the HTTP receiver](RECEIVER.md). For recorded model decisions under the same simulated link settings, [compare the end-to-end results](PIPELINE.md).
