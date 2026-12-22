# Motion Relay

Motion Relay tests wrist activity recognition and message delivery. The model uses recorded movements. A simulator replays the predictions through a queue. A separate HTTP test checks what happens when a database write succeeds but the reply never arrives.

[Compare queue policies](https://weizechen020420-sketch.github.io/motion-relay/#delivery) · [Interactive tour](https://weizechen020420-sketch.github.io/motion-relay/tour.html) · [中文导读](GUIDE.md) · [Run locally](#run-locally) · [CI](https://github.com/weizechen020420-sketch/motion-relay/actions/workflows/check.yml)

## Wrist activity recognition

The [baseline](MODEL.md) classifies seven activities from pre-cut, 32 Hz wrist recordings. Each of the 16 participants takes a turn as the test subject. The nearest-centroid classifier gets **499 of 705 trials right**. Accuracy drops from 70.78% to 65.09% when each person has equal weight because the number of recordings ranges from six to 245 per person.

When two activities are nearly tied, the classifier can defer the decision. It compares the two smallest squared distances to distinct activity classes. The margin is `1 − nearest / second nearest`, or zero if both distances are zero. A small margin means a close call.

The replay uses **0.15** as an example cutoff. Holding it fixed gives both queues the same workload. Below that margin, 300 cases go to review. Of the 405 automatic labels, 339 are correct. [Raising the cutoff to 0.25](MODEL.md#what-review-costs) increases accuracy among automatic labels from 83.70% to 90.07%, but leaves only 272 of them.

These 705 decisions form the input to the [queue simulation](pipeline.py).

## Five seconds to deliver a decision

The clock starts after classification. During a 20-second outage in each batch, the queue builds up. Once the link returns, sending review requests first helps triage but delays some correct labels. The table counts requests that reached the receiver, regardless of when a person might review them.

| Outcome across 705 held-out decisions | Connected | Outage, FIFO | Outage, reviews first |
| --- | ---: | ---: | ---: |
| Correct automatic label on time | 339 | 182 | 171 |
| Wrong automatic label on time | 66 | 44 | 39 |
| Review request on time | 300 | 189 | 225 |
| Late, any type | 0 | 290 | 270 |
| Missing | 0 | 0 | 0 |

I'd keep first-in, first-out (FIFO) for a display that needs timely correct labels. The trade-off held across [64 simulated event orders](SENSITIVITY.md) with the same outage. Prioritizing review got 31–57 more requests through on time at the cost of 4–18 timely correct labels. [Rebuild the table](PIPELINE.md).

## A retry after a successful write

In the [local HTTP test](RECEIVER.md), SQLite saves event 7 at second 6. The connection closes before the sender gets a reply. The retry at second 7 must return the original arrival time and leave just one row. Across the synthetic fixture, 78 requests produce 72 distinct events.

Run the [receiver](receiver.py) and [pipeline tests](test_pipeline.py) without downloading the wrist data.

```sh
python3 -B receiver.py --check
python3 -B -m unittest test_receiver test_pipeline
```

## Investigate a failure

<details>
<summary><strong>Signal quality, model selection and unfamiliar actions</strong></summary>

## Four ways to inspect the system

| Live investigation | Try this | Evidence |
| --- | --- | --- |
| [01 · Wrist signal](https://weizechen020420-sketch.github.io/motion-relay/#signal) | Switch from swing to clipped. Inspect one XYZ reading and the nearest classes. A separate browser warning catches low movement and saturation. | [Features](features.py) · [Browser](edge.js) · [C99](EDGE.md) · [Cross-language check](PARITY.md) |
| [02 · Unseen wearer](https://weizechen020420-sketch.github.io/motion-relay/#model) | Examine stairs predicted as walking. Select **With cadence**. Then compare 0.15 and 0.25 for the original model to see how much work moves to review. | [Evaluation](MODEL.md) · [Cadence experiment](CADENCE.md) · [Paired changes](cadence.json) |
| [03 · Disconnected device](https://weizechen020420-sketch.github.io/motion-relay/#network) | Compare events 31 and 42 during an outage. Select lost acknowledgements and inspect event 7. This view uses a separate, fully synthetic 72-event example. | [Queue rules](NETWORK.md) · [HTTP and SQLite](RECEIVER.md) · [Recovery evidence](receipt.json) |
| [04 · From label to receipt](https://weizechen020420-sketch.github.io/motion-relay/#delivery) | Change to limited storage. More reviews make the deadline, yet the number of lost events increases from 120 to 131. | [Join logic](pipeline.py) · [All eight runs](pipeline.json) |

## The model decision

A 32 Hz recording becomes 60 numbers. For each of three axes and the vector magnitude, calculate the mean, standard deviation and mean absolute step over the whole action and four quarters. Learn a feature scale and one center for each action using only the training participants. Classify by the smallest squared distance.

| Model | Correct / 705 | Trial accuracy | Equal weight per person |
| --- | ---: | ---: | ---: |
| Up to three centers per class | 479 | 67.94% | 60.41% |
| One center, used in the browser | 499 | 70.78% | 65.09% |
| One center with seven cadence features, exploratory | 552 | 78.30% | 70.28% |

Stairs and walking accounted for 86 of the original 206 errors. Measuring whether the motion repeats after a short lag reduced those confusions to 46. Across seven actions, the change corrected 73 decisions and broke 20. One participant did worse. The same folds motivated and evaluated the change. A new cohort, fresh threshold analysis and a device cost measurement are the next checks before switching.

Three numbers answer three different questions.

- **499 / 705** is accuracy before any deferral. Each of 16 people takes a turn as the held-out participant.
- **339 / 405** is accuracy among automatic decisions at margin 0.15. Another 300 require review. The relative distance margin has no probability calibration.
- **705 / 705** is agreement between Python, C99 and JavaScript on the refit model, including review decisions. All three can agree on a wrong label. This checks implementations only.

## Two ways to break the original classifier

[**Give it an unfamiliar action**](https://weizechen020420-sketch.github.io/motion-relay/shift.html). The other seven activities in the same archive contribute 134 challenge trials. They never enter training. At the default margin, 21 get automatic labels, including 11 lie-down recordings labeled as sitting. A second distance check stops three false acceptances but sends nine additional correct predictions to review. [See the full tradeoff](OPEN_SET.md).

[**Rotate the coordinates**](https://weizechen020420-sketch.github.io/motion-relay/shift.html#orientation). A simulated 180° turn around Y drops correct classifications from 499 to 213. A magnitude-only variant stays at 473 in every tested frame. Its 232 errors are stable too. These are exact coordinate changes on existing right-wrist recordings. [See the six matrices](ROTATION.md).

</details>

<details>
<summary><strong>Model release, review workload and AI claims</strong></summary>

## Release review

[Open three further experiments](https://weizechen020420-sketch.github.io/motion-relay/review.html). These comparisons leave the original classifier and delivery counts above unchanged.

[Plan human review](https://weizechen020420-sketch.github.io/motion-relay/capacity.html) · [Reproduce the batch decision](CAPACITY.md). Of 12 tested settings, none can meet the example error limits with 424 review slots. One extra slot makes a guarded rule feasible.

[Change the walking share](https://weizechen020420-sketch.github.io/motion-relay/mix.html) · [Reproduce the calculation](MIX.md). The network wins by 26 trials on the observed mix. If walking accounts for 80% of clips and class-specific rates stay fixed, the centroid leads by an estimated 1.44 percentage points.

1. **Would a neural model help?** A 67 → 16 → 7 network correctly classifies 578/705 trials (81.99%). The cadence centroid gets 552 right. The network reduces pouring mistaken for drinking from 34 to 13, yet mistakes walking for stairs 21 times versus 15. [Compare the errors and storage budget](https://weizechen020420-sketch.github.io/motion-relay/review.html#neural). Packing weights into INT8 cuts the static array payload from 5,364 to 1,904 bytes. Zero class decisions change on these inputs. Arithmetic remains float32. [Design and limitations](NEURAL.md).
2. **Does the queue decision depend on order?** [Reorder the same predictions 64 ways](https://weizechen020420-sketch.github.io/motion-relay/review.html#orders). Simulated review priority always gets more review requests in on time, with fewer correct automatic labels on time. Set a review request to three points and a correct label to ten. With an outage, review priority wins 46 of 64 orderings. With limited storage it wins four, with one tie. This scoring example assigns zero points to all other outcomes. [Sensitivity study](SENSITIVITY.md).
3. **Can an AI report quote 100%?** [Judge the proposed facts](https://weizechen020420-sketch.github.io/motion-relay/review.html#claims). A small [Python tool](CLAIMS.md) verifies structured counts, source, metric and scope before rendering bilingual sentences. Ten handwritten examples pass and ten are rejected. The experiment measures these fixtures only. It makes no live model calls.

</details>

<details>
<summary><strong>Retries, restarts, missing events and incident handoffs</strong></summary>

## What the receiver actually does

The Python receiver persists a unique device, session and sequence key. A failure injector disconnects six responses after commit. The test reopens SQLite each time and retries with the same payload. **78 HTTP requests leave 72 unique rows** with the original timestamps. A conflicting payload under the same key returns 409. This test uses real HTTP/1.1 messages over local connected socket pairs. The separate delivery simulation uses an in-memory receiver so its clock and outages are deterministic.

## If the sender restarts too

[Move the sender without losing queued events](https://weizechen020420-sketch.github.io/motion-relay/backup.html) · [SQLite backup and recovery drill](BACKUP.md)

[Inspect nine forced exits](https://weizechen020420-sketch.github.io/motion-relay/restart.html). During a simulated outage, a fresh Python process recovers 20 pending events from SQLite. All 72 arrive, but **29 miss the five-second deadline**. Compare events 41 and 42. In a second run the sender exits after each of six lost replies. The receiver recognizes all six retries and keeps the original arrival times. A third run checks that a drained queue stays silent and the next ID survives.

The [durable outbox](outbox.py) and [reproduction guide](RESTART.md) cover a single active sender. Each restart reads two database files. Inputs and time are synthetic. These results are separate from the 705-trial model comparison.

## When two uploads leave an empty timeline

[Investigate a missing event](https://weizechen020420-sketch.github.io/motion-relay/gap.html). The receiver sees #3, then #2, then a retry of #3. At five simulated seconds the read-only report flags #1 as missing. Compare the New York and UTC clocks. After #1 arrives, all three appear in sequence. The timestamp of the first receipt survives the retry. [Reproduce the incident](GAP.md).

- **Device to server** · [Concurrent workers](LEASES.md) · [HTTP takeover](WIRE.md) · [Ordered events](ORDERED.md)
- **Remote operations** · [Reconciliation](RECONCILE.md) · [Time zones](HANDOFF.md) · [Live review](LIVE.md) · [AI triage](TRIAGE.md) · [Does case order matter?](ORDER.md)

**Which 01:30?** [Compare adjacent shifts](https://weizechen020420-sketch.github.io/motion-relay/brief.html) as New York clocks turn back. Two alerts pass to the next shift. A recovery one minute after the cutoff stays out of that report. [Reproduce the boundary test](BRIEF.md).

**Three alerts or two incidents?** [Read the shift journal](https://weizechen020420-sketch.github.io/motion-relay/incidents.html) and [replay a crash and concurrent checks](INCIDENTS.md). A retry after commit creates no duplicate. A later recurrence opens a separate incident.

**Can HTTP 200 hide a stalled upload?** [Compare three timeouts](https://weizechen020420-sketch.github.io/motion-relay/progress.html) on the same lost reply and out-of-order recovery. At ten seconds a retry succeeds while storage still holds one of three events. [Reproduce the failure](PROGRESS.md).

**Which scheduled recording never uploaded?** [Watch the first-upload deadline](https://weizechen020420-sketch.github.io/motion-relay/arrival.html) for four synthetic sessions. A previous recording and a final count alone cannot clear the alert. [Run the read-only check](ARRIVAL.md).

**Which device needs attention?** [Compare two handoffs](https://weizechen020420-sketch.github.io/motion-relay/fleet.html) one hour apart at the same New York clock time. The [read-only receiver scan](FLEET.md) finds a missing event even when the row count matches the declared total.

What if the final number also gets lost? [Replay the marker recovery](https://weizechen020420-sketch.github.io/motion-relay/marker.html) and [run the HTTP failure experiment](MARKER.md). Four sender processes show why a receipt for the total can arrive while the last event is still missing.

These labs use synthetic streams and local SQLite. An absent final event needs sender evidence. [Compare two idle receivers](https://weizechen020420-sketch.github.io/motion-relay/session.html) and [recreate the final event check](SESSION.md). An alert never authorizes a skip.

</details>

<details>
<summary><strong>Shared receivers, shift review and release checks</strong></summary>

- [Share a receiver](https://weizechen020420-sketch.github.io/motion-relay/fair.html). Can one device delay all the others? [Scheduling experiment](FAIR.md)
- [Move the sender](https://weizechen020420-sketch.github.io/motion-relay/backup.html). Compare a file copy with a consistent database snapshot. [Recovery drill](BACKUP.md)
- [Reorder the incident list](https://weizechen020420-sketch.github.io/motion-relay/order.html). Does the proposed handoff change? [Evaluation](ORDER.md)
- [Resume an interrupted release](https://weizechen020420-sketch.github.io/motion-relay/release.html). Check a source snapshot before continuing. [Reproduction steps](RELEASE.md)
- [Rebuild the bilingual tour](TOUR.md) and [explore the full lab](https://weizechen020420-sketch.github.io/motion-relay/).

</details>

## Run locally

Use Python 3.9+, Node.js 20+ and a C99 compiler named `cc` on Linux or macOS. The default experiments need no additional packages, account, device or API key. Optional neural training requires NumPy. The workflow runs the Python and JavaScript suites, checks the compiler and replays the report checks listed in `verify.py`. Allow child processes and IPv4 loopback ports. Install IANA time zone data if the host lacks it. The UI tests use a DOM stand-in.

```sh
python3 -B -m unittest discover
node --test test_edge.cjs test_lab.cjs test_mix.cjs test_capacity.cjs
python3 -B verify.py
# Optional static preview, then open http://127.0.0.1:8080/
python3 -m http.server 8080 --bind 127.0.0.1
```

To rebuild the **recorded-data** results, download [UCI dataset 283](https://archive.ics.uci.edu/dataset/283/dataset+for+adl+recognition+with+wrist+worn+accelerometer) separately. Keep the original ZIP outside this directory. Set `ADL` to its path. The loader validates the archive fingerprint. None of these commands uploads samples.

```sh
ADL=/path/to/adl.zip
python3 -B train.py --zip "$ADL" --check
python3 -B cadence.py --zip "$ADL" --check
python3 -B parity.py --zip "$ADL" --check
python3 -B pipeline.py --zip "$ADL" --check
python3 -B open_set.py --zip "$ADL" --check
python3 -B rotation.py --zip "$ADL" --check
```

The extensions add a small structured-report check and a traffic-order replay. The last command is optional and uses the Python 3.12 and NumPy 2.3.5 reference environment described in [NEURAL.md](NEURAL.md).

```sh
python3 -B claims.py --check
python3 -B sensitivity.py --zip "$ADL" --check
python3 -B neural.py --zip "$ADL" --check
```

## Scope and credit

The classifier uses right-wrist, pre-segmented actions. It does not locate action boundaries in a continuous stream or validate a medical use. The C runner targets a host compiler. Hardware timing, power consumption, network conditions and reviewer response times remain unmeasured. The lab uses local scripts, synthetic examples and aggregate model files.

Bruno, B., Mastrogiovanni, F., & Sgorbissa, A. (2012). [Dataset for ADL Recognition with Wrist-worn Accelerometer](https://doi.org/10.24432/C5PC99). UCI Machine Learning Repository. The UCI page lists [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The older archive README requests separate arrangements for redistribution or commercial applications. See [data handling](MODEL.md#data-credit). This project trains on seven activities, holds out the remaining seven for a challenge, computes features and publishes aggregate results and model centers. Original trial files, recording names, per-person scores and individual feature vectors are excluded.
