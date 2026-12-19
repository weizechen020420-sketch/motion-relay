# The insert succeeded. The sender heard nothing.

[Receipt](receipt.json) · [HTTP and SQLite implementation](receiver.py) · [Tests](test_receiver.py) · [Link experiment](NETWORK.md)

A wearable gateway sends event 7 at virtual second 6. SQLite commits the row, then the receiver closes the channel before replying. The sender sees a disconnection. If it assumes failure and blindly inserts again, the activity appears twice. If it assumes success, an actual failure before the insert could leave a gap.

The sender keeps the event until it gets a reply. The receiver recognizes the original event after reopening the database.

## Reproduce

Run these commands in the project directory with Python 3.9 or later on macOS or Linux. The test fixture comes from the synthetic ACK-loss scenario in [relay.py](relay.py). No account, package installation, hardware or data download is required.

```sh
python3 -B receiver.py
python3 -B receiver.py --check
python3 -B -m unittest -v test_receiver
```

The first command prints a JSON report. The second repeats the exchanges against a fresh temporary database and compares the report byte for byte with the saved receipt. The third exercises the wire protocol and the database, including conflicting payloads, reordered JSON keys and malformed messages.

| Observation | Expected |
| --- | ---: |
| Original synthetic events | 72 |
| HTTP requests, including retries | 78 |
| Replies deliberately suppressed after commit | 6 |
| Database connections reopened after a lost reply | 6 |
| Retries acknowledged as already stored | 6 |
| Final unique rows matching the reference | 72 |

Virtual ticks determine the schedule. HTTP request counts include retries. Event counts include each stable identity once. Each saved record is checked against its original label, emission time and first acceptance time. The demo also compares duplicate counts and the final tick with the FIFO link simulation.

## Request contract

The local harness sends `POST /v1/events` with `Content-Type: application/json` and a single content length. Only synthetic events are used. The fixture sends no raw signal or personal identifiers.

```json
{"device":"unit","session":"run","seq":7,"at":6,"label":"review"}
```

The primary key consists of device, session and sequence number. A restarted sender that resets its sequence should use a fresh session identifier. The first accepted row owns its timestamp. A retry with different JSON formatting still matches if the parsed fields agree.

| Result | Meaning |
| --- | --- |
| 201 | New event committed. Six selected first responses are dropped before any HTTP bytes are returned. |
| 200 | Same identity and same event content. The original row and first arrival time stay intact. |
| 409 | Same identity but a different valid label or emission time. Preserve the row and investigate the producer. |
| 400 | Invalid message, duplicate key, unknown label or timestamp later than the virtual receiver clock. |
| 404 / 413 / 415 | Wrong route, payload over 1,024 bytes, or unsupported media type. |

## Trace one failure

1. At second 6 the receiver stores event 7 and commits. Its HTTP handler returns without sending a response.
2. The client observes `RemoteDisconnected`. The test closes SQLite, constructs a new receiver on the same file and verifies the prior row.
3. At second 7 the sender retries event 7. SQLite finds an identical event, so the handler returns 200. Event 8 can use the second upload slot.
4. The receipt retains second 6 as the first arrival. A missing acknowledgement creates extra work even though the event reached storage on time.

## Scope

This is a single-process, local integration experiment. Python's HTTP client and request handler exchange HTTP/1.1 bytes through a fresh connected socket pair. No TCP listener is opened. The SQLite file exists only for a run. Real commits, disconnections and database reopens exercise the persistence boundary. The sender queue, timing and failure schedule are synthetic. Sender process recovery, simultaneous writers, remote networks, authentication, real cloud deployment and physical power loss remain outside the experiment.

The unique key prevents duplicate stored rows in this design. It cannot make unrelated downstream side effects run exactly once.
