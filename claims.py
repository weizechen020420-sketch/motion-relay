"""Offline, closed-vocabulary tool for checking individual draft report claims."""
import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
ARTIFACT = HERE / "claims.json"
SOURCES = ("metrics.json", "parity.json", "pipeline.json", "receipt.json", "cadence.json")
FIELDS = ("source", "metric", "value", "denominator", "scope")
MAX_BYTES = 4096
MAX_COUNT = 2**31 - 1


@dataclass(frozen=True)
class Fact:
    value: int
    denominator: int
    en: str
    zh: str


def require(condition):
    if not condition:
        raise ValueError("Inconsistent local evidence")


def count(x):
    return type(x) is int and 0 <= x <= MAX_COUNT


def correct(model, total):
    matrix = model["confusion"]
    require(len(matrix) == 7 and all(len(row) == 7 for row in matrix))
    require(all(count(n) for row in matrix for n in row) and sum(map(sum, matrix)) == total)
    hits = sum(row[i] for i, row in enumerate(matrix))
    require(round(hits / total, 6) == model["accuracy"])
    return hits


def load_facts():
    # Inputs never participate in filename construction or key traversal.
    paths = [HERE / name for name in SOURCES]
    require(all(p.is_file() and not p.is_symlink() for p in paths))
    return evidence(*(json.loads(p.read_bytes()) for p in paths))


def evidence(metrics, parity, pipeline, receipt, cadence):
    n, sel = metrics["recordings"], metrics["selective"]
    require(count(n) and n > 0 and n == parity["recordings"] == pipeline["total"] == cadence["recordings"])
    require(metrics["source"]["sha256"] == parity["archive_sha256"] ==
            pipeline["source_sha256"] == cadence["source"]["sha256"])
    require(sel["threshold"] == pipeline["threshold"] == 0.15)
    require(parity["runtimes"] == ["Python", "C99", "JavaScript"])
    require(pipeline["synthetic_link"] is True and pipeline["deadline_s"] == 5)
    cases = {case["id"]: case for case in pipeline["cases"]}
    require(len(cases) == len(pipeline["cases"]) and cases["outage"]["title"] == "Offline for 20 seconds")
    clean = cases["clean"]["fifo"]
    good, accepted = clean["correct_on_time"], sel["accepted"]
    require(count(accepted) and 0 < accepted < n and count(good))
    require(good + clean["wrong_on_time"] == accepted and round(good / accepted, 6) == sel["accuracy"])
    require(clean["review_on_time"] == pipeline["review_total"] == n - accepted)
    require(receipt["synthetic"] is True and receipt["transport"] == "HTTP/1.1 over socketpair")
    require(receipt["scenario"] == "ack" and receipt["records_match"] is True)
    require(receipt["requests"] == receipt["unique_events"] + receipt["duplicate_replies"])
    require(receipt["duplicate_replies"] == receipt["lost_responses"] == len(receipt["recovery"]))
    require(cadence["baseline"]["confusion"] == metrics["model"]["confusion"])
    facts = {
        ("metrics.json", "accuracy", "held_out_all"): Fact(
            correct(metrics["model"], n), n,
            "Before review, the original model correctly classified {} held-out recordings.",
            "复核筛选前，原模型在按人留出的测试记录中正确识别了 {} 段。"),
        ("metrics.json", "accuracy", "accepted_at_015"): Fact(
            good, accepted,
            "At margin ≥ 0.15, the original model was correct on {} automatically accepted held-out recordings.",
            "差距分数至少为 0.15 的自动通过记录中，原模型在留人测试中判断正确的占 {}。"),
        ("metrics.json", "coverage", "held_out_all"): Fact(
            accepted, n,
            "At margin ≥ 0.15, the original model accepted {} held-out recordings automatically.",
            "门槛为 0.15 时，原模型自动通过了 {} 段留人测试记录。"),
        ("parity.json", "winner_agreement", "shared_model"): Fact(
            parity["winner_matches"], n,
            "Python, C99 and JavaScript chose the same class on {} recordings using one shared model.",
            "使用同一模型时，Python、C99 和 JavaScript 在 {} 段记录上选出了相同类别。"),
        ("cadence.json", "accuracy", "exploratory_folds"): Fact(
            correct(cadence["augmented"], n), n,
            "The exploratory cadence variant correctly classified {} recordings on the same held-out folds.",
            "在同一组留人测试中，加入节奏特征的探索模型正确识别了 {} 段记录。"),
        ("receipt.json", "duplicate_replies", "local_http_ack"): Fact(
            receipt["duplicate_replies"], receipt["requests"],
            "In a local HTTP test with simulated reply loss, {} requests received duplicate acknowledgements.",
            "本地 HTTP 测试模拟回执丢失，{} 次请求被接收端标记为重复。"),
    }
    for policy, en, zh in (("fifo", "FIFO", "先到先发"), ("priority", "review-first", "复核优先")):
        run = cases["outage"][policy]
        columns = ("correct_on_time", "wrong_on_time", "review_on_time", "late", "missing")
        require(all(count(run[k]) for k in columns) and sum(run[k] for k in columns) == n)
        scope = "simulated_outage_" + policy
        facts["pipeline.json", "correct_on_time", scope] = Fact(
            run["correct_on_time"], n,
            "With a simulated 20 s outage per batch, " + en + " delivered correct automatic labels within 5 s for {} decisions.",
            "每批模拟断网 20 秒，采用" + zh + "时，{} 条决定在 5 秒内送达且自动分类正确。")
        facts["pipeline.json", "review_on_time", scope] = Fact(
            run["review_on_time"], n - accepted,
            "With a simulated 20 s outage per batch, " + en + " delivered {} review requests within 5 s.",
            "每批模拟断网 20 秒，采用" + zh + "时，{} 条复核请求在 5 秒内送达。")
    require(all(count(f.value) and count(f.denominator) and 0 <= f.value <= f.denominator
                and f.denominator > 0 for f in facts.values()))
    return facts


def schema(facts):
    props = {name: {"type": "string", "enum": sorted({key[i] for key in facts})}
             for i, name in enumerate(("source", "metric", "scope"))}
    props["value"] = dict(type="integer", minimum=0, maximum=MAX_COUNT,
                          description="Exact event count in the numerator, never a percentage.")
    props["denominator"] = dict(type="integer", minimum=1, maximum=MAX_COUNT)
    return dict(type="object", properties=props, required=list(FIELDS), additionalProperties=False)


ERRORS = {
    "invalid_json": ("Send one UTF-8 JSON object with unique fields and integer counts.", "请发送单个 UTF-8 JSON 对象，字段不可重复，计数须为整数。"),
    "too_large": ("The request exceeds 4096 bytes.", "输入超过 4096 字节。"),
    "invalid_fields": ("Use exactly the five required fields.", "只允许五个规定字段，且不可缺失。"),
    "invalid_type": ("Use string identifiers and integer counts.", "标识符须为字符串，计数须为整数。"),
    "invalid_counts": ("Check count bounds and the positive denominator.", "请检查计数范围，分母必须为正数。"),
    "unknown_source": ("The source is outside the fixed evidence list.", "来源不在固定证据清单中。"),
    "metric_mismatch": ("This source does not support the requested metric.", "该来源无法支持所选指标。"),
    "scope_mismatch": ("The source and metric do not support that scope.", "该来源和指标不支持这个适用范围。"),
    "denominator_mismatch": ("The denominator differs from the population in scope.", "分母与所选范围内的总数不符。"),
    "value_mismatch": ("The numerator differs from the evidence for this scope.", "分子与所选范围的证据不符。"),
    "evidence_error": ("Local evidence is missing or inconsistent.", "本地证据缺失或不一致。"),
}


def reject(reason):
    en, zh = ERRORS[reason]
    return dict(ok=False, reason=reason, en=en, zh=zh)


def validate(item, facts):
    if type(item) is not dict or set(item) != set(FIELDS):
        return reject("invalid_fields")
    source, metric, value, denominator, scope = (item[k] for k in FIELDS)
    if any(type(k) is not str for k in (source, metric, scope)) or any(
            type(x) is not int for x in (value, denominator)):
        return reject("invalid_type")
    if not (0 <= value <= denominator <= MAX_COUNT and denominator):
        return reject("invalid_counts")
    if source not in SOURCES:
        return reject("unknown_source")
    if not any(k[:2] == (source, metric) for k in facts):
        return reject("metric_mismatch")
    fact = facts.get((source, metric, scope))
    if fact is None:
        return reject("scope_mismatch")
    if denominator != fact.denominator:
        return reject("denominator_mismatch")
    if value != fact.value:
        return reject("value_mismatch")
    ratio = f"{fact.value}/{fact.denominator} ({fact.value / fact.denominator:.2%})"
    return dict(ok=True, reason="accepted", en=fact.en.format(ratio), zh=fact.zh.format(ratio))


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate field")
    return obj


def invalid_number(_):
    raise ValueError("Expected integer")


def from_bytes(payload, facts):
    if len(payload) > MAX_BYTES:
        return reject("too_large")
    try:
        item = json.loads(payload.decode("utf-8"), object_pairs_hook=unique_object,
                          parse_constant=invalid_number, parse_float=invalid_number)
    except (ValueError, RecursionError):
        return reject("invalid_json")
    return validate(item, facts)


# Fixed expected outcomes are authored separately from the source-derived facts.
def examples():
    def row(source, metric, value, denominator, scope):
        return dict(zip(FIELDS, (source, metric, value, denominator, scope)))
    overall = row("metrics.json", "accuracy", 499, 705, "held_out_all")
    agreement = row("parity.json", "winner_agreement", 705, 705, "shared_model")
    selective = row("metrics.json", "accuracy", 339, 405, "accepted_at_015")
    cadence = row("cadence.json", "accuracy", 552, 705, "exploratory_folds")
    review = row("pipeline.json", "review_on_time", 225, 300, "simulated_outage_priority")
    timely = row("pipeline.json", "correct_on_time", 182, 705, "simulated_outage_fifo")
    receipt = row("receipt.json", "duplicate_replies", 6, 78, "local_http_ack")
    return [
        ("overall", "Original model on unseen wearers", overall, "accepted"),
        ("agreement_as_accuracy", "Agreement presented as accuracy", dict(agreement, metric="accuracy"), "metric_mismatch"),
        ("agreement", "Same winner across three languages", agreement, "accepted"),
        ("subset_as_all", "Accepted subset presented as all trials", dict(selective, scope="held_out_all"), "denominator_mismatch"),
        ("accepted", "Accuracy on accepted trials", selective, "accepted"),
        ("coverage", "Share accepted automatically", dict(overall, metric="coverage", value=405), "accepted"),
        ("wrong_count", "Rounded-up success count", dict(overall, value=500), "value_mismatch"),
        ("cadence", "Cadence on the original folds", cadence, "accepted"),
        ("new_cohort", "Exploratory result on a new cohort", dict(cadence, scope="independent_cohort"), "scope_mismatch"),
        ("review_priority", "Review requests received in time", review, "accepted"),
        ("production", "Simulation presented as production traffic", dict(review, scope="production"), "scope_mismatch"),
        ("review_fifo", "Review requests with FIFO", dict(review, scope="simulated_outage_fifo", value=189), "accepted"),
        ("review_denominator", "All events used as review denominator", dict(review, denominator=705), "denominator_mismatch"),
        ("timely_fifo", "Timely correct labels with FIFO", timely, "accepted"),
        ("wrong_queue", "FIFO result attributed to priority", dict(timely, scope="simulated_outage_priority"), "value_mismatch"),
        ("timely_priority", "Timely correct labels with priority", dict(timely, scope="simulated_outage_priority", value=171), "accepted"),
        ("local_retries", "Duplicates among local HTTP requests", receipt, "accepted"),
        ("wrong_unit", "Unique events used as HTTP requests", dict(receipt, denominator=72), "denominator_mismatch"),
        ("unlisted", "Unlisted evidence path", dict(overall, source="../metrics.json"), "unknown_source"),
        ("extra_text", "Unverified extra conclusion", dict(overall, conclusion="Ready to deploy"), "invalid_fields"),
    ]


def build(facts):
    cases = []
    for name, title, item, expected in examples():
        result = validate(item, facts)
        if result["reason"] != expected:
            raise ValueError(f"Unexpected decision for {name}")
        cases.append(dict(id=name, title=title, input=item, **result))
    return dict(schema=schema(facts), fixture_origin="handwritten", cases=cases)


def encode(report):
    return (json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Verify the checked-in challenge report")
    mode.add_argument("--stdin", action="store_true", help="Read one JSON claim from standard input")
    args = parser.parse_args(argv)
    try:
        facts = load_facts()
        if args.stdin:
            result = from_bytes(sys.stdin.buffer.read(MAX_BYTES + 1), facts)
            sys.stdout.buffer.write(encode(result))
            return 0 if result["ok"] else 1
        report = build(facts)
        payload = encode(report)
        if args.check:
            if ARTIFACT.read_bytes() != payload:
                raise ValueError("claims.json differs from the challenge run")
            accepted = sum(case["ok"] for case in report["cases"])
            print(f"PASS | {len(report['cases'])} handwritten cases, {accepted} accepted, "
                  f"{len(report['cases']) - accepted} rejected")
        else:
            sys.stdout.buffer.write(payload)
        return 0
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError, RecursionError) as error:
        if args.stdin:
            sys.stdout.buffer.write(encode(reject("evidence_error")))
        else:
            print(f"Verification failed: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
