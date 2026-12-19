# How many correct predictions reach the receiver in five seconds?

On a connected link, 339 of 705 recordings yield a correct automatic label on time. With a simulated 20-second outage in each batch, that number drops to 182 under first-in, first-out scheduling (FIFO). Serving reviews first brings 36 more review requests in on time at the cost of 11 timely correct labels.

## Compare the outcomes

Each row covers the same 705 held-out predictions. The first three counts track unique first arrivals within five virtual seconds of emission. **Review** means the receiver got a request. The simulation ends before any person acts on it. **Late** includes every delivery past the deadline, regardless of prediction. **Missing** combines buffer evictions and timeouts.

| Link | Order | Correct on time | Wrong on time | Review on time | Late | Missing |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Connected | FIFO | 339 | 66 | 300 | 0 | 0 |
| Connected | Review first | 339 | 66 | 300 | 0 | 0 |
| Offline 20 s | FIFO | 182 | 44 | 189 | 290 | 0 |
| Offline 20 s | Review first | 171 | 39 | 225 | 270 | 0 |
| Lost acknowledgements | FIFO | 339 | 66 | 300 | 0 | 0 |
| Lost acknowledgements | Review first | 339 | 66 | 300 | 0 | 0 |
| Limited storage | FIFO | 248 | 55 | 232 | 50 | 120 |
| Limited storage | Review first | 246 | 54 | 239 | 35 | 131 |

- **Different denominators answer different questions.** The classifier accepts 405 events. It gets 339 of them right (83.70%). Across the full workload, 339/705 (48.09%) earn a timely correct automatic label on a connected link.
- **Retries consume capacity.** Lost acknowledgements cause 58 duplicate arrivals, six in each full batch and four in the final batch. The receiver counts only the first arrival in the table.
- **Check loss alongside latency.** Under limited storage, review priority gets seven extra requests in on time. Both policies evict 80 events. Expirations rise from 40 to 51 when older ordinary labels have to wait. The number of wrong labels arriving on time can fall simply because some messages arrive late or disappear.

## How the two experiments connect

1. [Train and evaluate](MODEL.md) the single-centroid model on the seven selected UCI #283 activities. For each of 16 participants, fit the scaler and class centers on the other 15. Predict each held-out recording exactly once. The full-data deployment model plays no role in scoring.
2. Replace each prediction with margin below 0.15 by `review`. Send only the label or review token plus synthetic session and sequence metadata. The local evaluator keeps correctness separate. The scheduler cannot see the true class or correctness.
3. Mix the results once in a fixed order. Number the predictions from zero in fold traversal order. Sort by the SHA-256 digest of the ASCII string `motion-relay-v1:` followed by that decimal index. All eight runs reuse this same order.
4. Split into nine batches of 72 and one of 57. Start each with a new session, empty queue and a clock at zero. Emit one decision per second, then drain pending messages. [Link settings](NETWORK.md) apply to every batch. This workload replaces the periodic synthetic review requests in the standalone network example.
5. Join each receiver outcome back to its local batch by sequence number. Publish [aggregate counts](pipeline.json) only. Participant keys, waveforms, features and individual decisions stay out of the report.

The recordings are real benchmark inputs. The emission times, ordering, batches and failures are synthetic. The deadline starts after classification. These results describe one permutation of a pooled workload. Alternative traffic patterns, classifier selection on the same folds, unequal participant contributions and human review capacity all limit generalization.

## Reproduce

Run from this directory with Python 3.9 or newer. The tests work offline without the archive. For the full experiment, use the original ZIP described in [the source and data credit notes](MODEL.md#data-credit). Replace the example path with its local location.

```sh
python3 -B -m unittest -v test_pipeline
python3 -B pipeline.py --zip /path/to/adl.zip --check
python3 -B pipeline.py --zip /path/to/adl.zip
```

The check refits the folds and compares the resulting bytes with the saved report. The last command writes aggregate JSON to standard output.
