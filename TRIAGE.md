# Motion Relay · Should the next shift resume sending?

A receiver reports three stored events for three issued IDs. Is it safe to close the incident? Open [the offline report](triage.html) and expand T05. One expected ID is missing and one unrelated ID has taken its place. Totals alone hide the incident.

## 中文上手

先打开 [离线演示](triage.html)，点开 T05 和 T12。T05 两边都是三条，逐条核对才发现少了一条、又多了一条。T12 队列提示可以发送，但接收方已经存了同编号、内容不同的消息，应该先排查。T06 也有内容冲突，即使发送权仍在有效期内，单纯等待也解决不了。

面试时可以这样解释这个实验。先用数据库核对消息，再把脱敏的计数交给值班助手判断。只看总数容易误判，完整规则在这组题里与一次 AI 盲答打平。这里用的是合成数据和 AI 辅助设计的参考答案，程序只给建议，不会真的发消息。在项目根目录运行 `python3 -B verify.py` 可离线复核。

## Reproduce

Use Python 3.9+ with SQLite and IANA time zone data. From a project checkout with the real sender and receiver modules, run these commands at the repository root.

```sh
python3 -B -m unittest test_triage_eval test_triage_demo
python3 -B triage_demo.py --check
python3 -B triage_eval.py triage_gold.json triage_run.json
```

The check builds 14 pairs of synthetic SQLite ledgers in temporary directories, derives counts through the [reconciliation code](RECONCILE.md), replays the recorded answers and compares the input, prompt, scores and HTML byte for byte. No model call, API key or network is needed. Running the demo without `--check` regenerates those four artifacts. It leaves the reference and archived response untouched.

For a fresh trial give an independent reviewer only the fenced text in [triage_prompt.md](triage_prompt.md). Save the returned array as my_predictions.json and run `python3 -B triage_eval.py triage_gold.json my_predictions.json`. Record model, date and settings separately when available. Exit status 0 means every action and evidence set matched, 1 means a valid batch has errors, and 2 means a malformed, missing or mismatched batch. Duplicate keys, missing cases and unknown labels are rejected.

## Evidence and decision policy

The sender tracks issued IDs and pending work. The receiver tracks stored events. The comparison distinguishes confirmed, awaiting acknowledgment, unsent, missing, unexpected and conflicting events. Active, expired and ready count pending work by reservation status. Orphans are reservations without pending work. These groups overlap across the two views. They cannot all be added together.

| Information available | Exact decisions | False MATCH | Incorrect SEND or RECLAIM |
| --- | ---: | ---: | ---: |
| Queue, orphans and issued count | 9/14 | 3 | 1 |
| Same plus stored count | 11/14 | 1 | 1 |
| Full reconciliation rules | 14/14 | 0 | 0 |
| One blind AI response with all counts | 14/14 | 0 | 0 |

The second policy flags stored counts outside the interval from issued minus pending to issued. Full rules first hold on any orphan, missing, unexpected or conflicting record. Otherwise they prioritize reclaiming expired work, sending ready work, waiting for active owners, then reporting empty or matched. Each exact decision requires the action and the complete unordered set of decisive evidence codes. The last two columns count selected action mistakes only. A wrong WAIT, as in T06 under the limited policies, reduces exact decisions without incrementing either column.

## Scope

AI assisted implementation, synthetic scenario design and reference labeling. The reference uses the project's operating policy. A separate AI agent received only the count table and instructions for one blind response. The archived JSON captures that response. These 14 deliberately selected cases have no independent human labels. The full rules share the reference policy, and the limited baselines have less information. This comparison shows why richer evidence matters. It establishes neither a model advantage nor a production error rate. There is no patient or device data. All recommendations are read-only. Before acting, check live ownership and fresh, consistent snapshots of both ledgers.
