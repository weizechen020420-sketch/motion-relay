# What survives a sender restart?

[Explore the checkpoints](https://weizechen020420-sketch.github.io/motion-relay/restart.html) · [Experiment](restart.py) · [Recorded results](restart.json) · [Tests](test_restart.py)

After nine abrupt process exits across three scenarios, every queued event reached the receiver and all three outboxes drained. **The outage still made 29 events late.** A first arrival within five virtual seconds of emission counts as on time.

| Failure point | Exits | HTTP requests | Retries | Unique rows | On time | Late | Next sequence |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Offline backlog | 1 | 72 | 0 | 72 | 43 | 29 | 73 |
| Commit before reply | 6 | 78 | 6 | 72 | 72 | 0 | 73 |
| Empty outbox | 2 | 73 | 0 | 73 | 73 | 0 | 74 |

## Inspect the failure boundaries

- **Offline backlog.** The sender stops transmitting from second 12 through 31. It exits after queuing event 32. A fresh worker finds 12 stored rows and pending sequences 13–32. Uploads resume at second 32, two per second. Sequences 13–41 miss the deadline.
- **Commit before reply.** For sequences 7, 16, 28, 35, 59 and 69, the receiver commits the insert and closes the channel before replying. The worker exits with the event still pending. The next worker retries it first, one virtual second later.
- **Empty outbox.** The sender removes event 72 after HTTP 201, then exits. A new worker gets a send opportunity with no new input, sends nothing and exits again. Both restarts recover an empty queue with 73 available. The last worker assigns 73 to a new `walk` event.

The [outbox](outbox.py) commits each sequence allocation and pending row together. A retry preserves the device, session, sequence, label and emission time. The [receiver](RECEIVER.md) returns 201 for a new row, 200 for an identical retry and 409 for conflicting content under the same key. Only 200 or 201 clears the matching pending row. Deduplication preserves the first arrival. **This does not establish end-to-end exactly-once delivery.** Requests repeat, and downstream side effects are outside the transaction.

## Reproduce locally

Run from the repository root with Python 3.9+ and the standard library.

```sh
python3 -B restart.py --check
python3 -B -m unittest -v test_outbox test_restart test_receiver test_relay
```

The check starts 12 real worker processes, forces nine exits with `os._exit` and compares the rebuilt report byte for byte with `restart.json`. Omit `--check` to print the JSON. Each worker runs both endpoints over a local HTTP/1.1 socket pair and reopens two separate SQLite files. The supervisor supplies only upcoming inputs. Recovery reads persisted state.

## Scope

This AI-assisted experiment uses one active sender, synthetic labels, a virtual clock and scheduled failures. The [in-memory simulator](relay.py) can prioritize reviews, expire events and evict the oldest item. The persistent sender uses FIFO, retains pending events without expiry and rejects new input when its 32 slots fill. The restart runs stay below capacity. They do not test concurrent senders, power loss, disk failure, public networks or real-world latency.
