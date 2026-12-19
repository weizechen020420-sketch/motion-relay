# Does the queue decision depend on event order?

**Across all 64 tested orders on both links, serving reviews first delivered more review requests on time and fewer correct automatic labels on time.** When storage was limited, the overall number arriving on time rose in 28 orders, stayed the same in six and fell in 30. A team that cares about manual triage and a team that needs timely automatic decisions may therefore choose different policies.

## Read the paired differences

Each number below is a count per 705 events. Subtract FIFO from review first **within one order**, then summarize those 64 differences. The middle value is the average of the two central differences after sorting. An increase in missing events means worse coverage.

| Simulated link | Outcome | Minimum | Median | Maximum | Higher / tied / lower |
| --- | --- | ---: | ---: | ---: | ---: |
| Offline 20 s | Timely review requests | +31 | +41.5 | +57 | 64 / 0 / 0 |
| Offline 20 s | Timely correct labels | −18 | −11 | −4 | 0 / 0 / 64 |
| Offline 20 s | Timely wrong labels | −5 | −2 | 0 | 0 / 8 / 56 |
| Offline 20 s | All timely arrivals | +20 | +28 | +43 | 64 / 0 / 0 |
| Offline 20 s | Missing | 0 | 0 | 0 | 0 / 64 / 0 |
| Limited storage | Timely review requests | +1 | +7 | +13 | 64 / 0 / 0 |
| Limited storage | Timely correct labels | −11 | −6 | −2 | 0 / 0 / 64 |
| Limited storage | Timely wrong labels | −5 | −1 | +1 | 1 / 16 / 47 |
| Limited storage | All timely arrivals | −11 | 0 | +7 | 28 / 6 / 30 |
| Limited storage | Missing | +5 | +10 | +16 | 64 / 0 / 0 |

All timely arrivals include correct labels, wrong labels and review requests. Compute the sum separately for each policy in each run before taking differences. Adding the three separate medians can give a different answer. Each review counts when the request arrives. Human review time remains unknown.

**Inspect run 28 with limited storage.** The priority queue gains one timely review request (234 to 235). It also delivers ten fewer correct labels on time (255 to 245) and loses ten additional messages (120 to 130). Run 17 on the same link gains 13 timely review requests and loses three timely correct labels. The classifier makes exactly the same decisions in both runs.

## What varied

1. Compute the [705 held-out decisions](PIPELINE.md) once with 16 participants and the original margin threshold of 0.15. There are 339 correct automatic labels, 66 wrong ones and 300 review requests.
2. Run 1 uses the existing pipeline order. For runs 2 through 64, sort the zero-based positions in that original order by the SHA-256 digest of `motion-relay-sensitivity-v1:{run}:{i}`, substituting decimal run and position numbers in ASCII. Each order uses every position exactly once.
3. Use identical inputs within each order for both [simulated links](NETWORK.md) and both policies. Reset the link at the start of each of nine batches of 72 and a final batch of 57. Count first arrivals within five virtual seconds as timely. A loss includes either eviction or expiry.
4. Keep only aggregate counts in [sensitivity.json](sensitivity.json). Run 1 is `trials[0]`. Each trial contains the two sets of counts. The `delta` object summarizes each stored field across trials. The three timely categories plus late and missing always total 705.

This is a check of ordering sensitivity under fixed synthetic failures. The same recordings and people recur throughout. The ranges describe the 64 tested orders only. They provide no population confidence interval or guarantee for other workloads. Real timing, correlated activity sequences and reviewer capacity could change the tradeoff.

## Reproduce

Use Python 3.9+ and the standard library from this directory. The tests use the saved aggregate files. For a full rebuild, use the original archive described in [MODEL.md](MODEL.md) and replace the path below. The final command prints aggregate JSON.

```sh
python3 -B -m unittest -v test_sensitivity
python3 -B sensitivity.py --zip /path/to/adl.zip --check
python3 -B sensitivity.py --zip /path/to/adl.zip
```
