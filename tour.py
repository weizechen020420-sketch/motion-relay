"""Build a portable English and Chinese tour from four checked reports."""
import argparse
from novelty import project
from range_demo import example
from html import escape
from pathlib import Path
from string import Template

from tour_evidence import evidence_and_report

ROOT = Path(__file__).resolve().parent
# Every tuple is English followed by simplified Chinese.
CASES = {
    "mix": (
        ("Model choice", "模型选择"),
        ("Does the neural network always win?", "神经网络总是更准吗？"),
        ("On 705 clips, the network got 26 more right. On the 100 walking clips alone it got three fewer right. Change only how often walking occurs.",
         "705 段动作里，神经网络多答对 26 段。单看 100 段走路，它反而少答对 3 段。现在只改变走路的占比。"),
        (("Clip mix", "片段构成"), ("Centroid", "最近中心模型"), ("Network", "神经网络"), ("Gap (pp)", "相差百分点")),
        (("Observed", "原始测试"), ("80% walking", "模拟走路占 80%")),
        ("The ranking reverses. Keep per-class hit rates and the relative mix of other actions fixed, and walking gets more weight. Verify the intended user mix on new labeled data before choosing a model.",
         "领先的一方换了。这里假设各类动作的识别率不变，其他六类的相对比例也不变。选模型前，先用目标用户的新标注数据验证。"),
        ("Held-out users and a hypothetical mix · neural.json", "按人留出测试与模拟占比 · neural.json")),
    "capacity": (
        ("Review limits", "复核名额"),
        ("Can one extra review change the decision?", "多一个复核名额有用吗？"),
        ("Compare 12 settings on 839 clips. Allow at most 66 errors on familiar actions and 18 automatic labels on unfamiliar ones. Each deferred clip takes one slot.",
         "用 839 段动作对比 12 种设置。已知动作最多错判 66 段，陌生动作最多被误认 18 段。每段人工复核占一个名额。"),
        (("Plan", "方案"), ("Available", "可用名额"), ("Minimum", "最少需要"), ("Shortfall", "还差")),
        (("Original budget", "初始名额"), ("One extra slot", "增加一个")),
        ("At 425 slots the 0.15 margin with a distance check fits. It automatically gets 330 right. The plain rule needs only 413 reviews but accepts 21 unfamiliar clips. Review outcomes are unknown.",
         "425 个名额时，门槛 0.15 加距离检查可达标，自动判对 330 段。普通规则只需复核 413 段，但误收了 21 段陌生动作。人工最终能否判对未知。"),
        ("Observed counts and simulated limits · open_set.json", "公开测试计数与模拟上限 · open_set.json")),
    "wire": (
        ("Delivery", "断网补发"),
        ("No reply. Was the first event saved?", "没有回执，第 1 条到底存了吗？"),
        ("A sender stops after trying to deliver event 1 of 2. Compare the receiver at the crash, total HTTP requests it saw, and the first time it saved event 1.",
         "发送端尝试上传两条消息中的第 1 条后退出。对比退出时接收端存了几条、最终收到几次 HTTP 请求，以及第 1 条首次入库时间。"),
        (("Fault", "故障"), ("Saved at exit", "退出时已存"), ("Total POSTs", "总请求"), ("First save", "首次入库")),
        (("Refused", "拒绝连接"), ("Lost reply", "回执丢失")),
        ("The lost reply came after a successful write. A retry with the same key confirmed it. Both runs ended with exactly two unique rows and no pending events. The original arrival time survived.",
         "丢回执发生在写入成功之后。用相同编号重试，接收端能认出旧消息。两次实验最终都只存了两条，发件队列清空，首次入库时间也保留了。"),
        ("Synthetic events · local HTTP and SQLite · wire_results.json", "模拟事件 · 本机 HTTP 与 SQLite · wire_results.json")),
    "incidents": (
        ("Handoff", "故障交接"),
        ("The upload resumed. Is the recording complete?", "恢复上传，数据就收齐了吗？"),
        ("In a separate three-event replay, an alert clears twice. Compare the number of missing events when each alert clears.",
         "另一次实验有三条消息，先后出现两次上传停滞。对比两次解除告警时还缺几条消息。"),
        (("Recovery", "解除告警"), ("Elapsed", "经过时间"), ("Missing", "缺失条数"), ("Incident", "故障编号")),
        (("Active again", "恢复上传"), ("Complete", "全部收齐")),
        ("Event 3 arrived before event 2. Keep the gap on the handoff until the missing event arrives. Three alerting checks produced two incidents, even after a restart and concurrent checks.",
         "第 3 条先于第 2 条到达。交班时要保留缺号，直到第 2 条补到。即使遇到重启和并发检查，三次报警也只记为两次故障。"),
        ("Synthetic clock and events · local journal · incident_results.json", "模拟时钟和事件 · 本地日志 · incident_results.json")),
}


def pair(words):
    en, zh = map(escape, words)
    return f'<span lang="en">{en}</span><span lang="zh-CN">{zh}</span>'


def format_cell(key, column, number):
    if key == "mix":
        return f"{number:.2f}%" if column < 2 else f"{number:+.2f}"
    if (key, column) in {("wire", 2), ("incidents", 0)}:
        return f"{number} s"
    return str(number)


def stress(report):
    """Show why a change in one clip can disqualify a threshold."""
    controls, panels = [], []
    for n, expected in ((133, 558), (134, 425), (135, 559), (604, None)):
        plan = project(report, n, 425, 66, 18)
        if plan["minimum"] != expected:
            raise ValueError("Recheck the unfamiliar clip scenarios")
        selected = " checked" if n == 134 else ""
        controls.append(f'<input type="radio" name="novel" id="n{n}"{selected} aria-controls="p{n}">'
                        f'<label for="n{n}">{n}</label>')
        rule = plan["leanest"]
        if rule is None:
            title = ("No setting fits", "没有达标设置")
            note = ("Even the lowest expected number of false accepts exceeds 18. More reviewers alone cannot fix this within the tested settings.",
                    "即使选误收最少的设置，预计误收也超过 18 段。只增加复核名额，现有设置仍无法达标。")
        elif plan["choice"] is not None:
            title = (f'{expected} slots · exact fit', f'{expected} 个名额 · 刚好够用')
            note = ("The original distance check at 0.15 uses both error allowances in full. It has no room for a shift in either direction.",
                    "原始数据中，门槛 0.15 加距离检查，错判 66 段、误收 18 段，两项都卡在上限。")
        else:
            gap = plan["shortfall"]
            title = (f'{expected} slots · short by {gap}', f'需要 {expected} 个名额 · 还差 {gap} 个')
            if rule["rule"] != "margin" or rule["threshold"] != .25:
                raise ValueError("Review the replacement policy")
            note = (("One more familiar clip pushes expected wrong labels to 66.09, above 66.",
                     "已知动作多一段，原方案预计错判 66.09 段，超过 66 段。") if n == 133 else
                    ("One more unfamiliar clip pushes expected false accepts to 18.13, above 18.",
                     "陌生动作多一段，原方案预计误收 18.13 段，超过 18 段。"))
            note = (note[0] + " Margin 0.25 alone needs the fewest reviews among eligible settings.",
                    note[1] + "达标方案里，单用 0.25 门槛最省复核名额。")
        panels.append(f'<div class="outcome" id="p{n}"><strong>{pair(title)}</strong><p>{pair(note)}</p></div>')
    prompt = pair(("Try a shift · unfamiliar clips out of 839", "切换情景 · 839 段中有多少段陌生动作？"))
    caveat = pair(("425 slots. Hold group rates fixed and compare expected errors before rounding. Only review demand rounds up. A change of setting causes the jump. Actual demand may differ.",
                   "固定 425 个名额，假设两组识别率各自不变。先按未取整的预计错误数筛选，再将复核需求向上取整。名额跳升源于切换设置，实际工作量可能不同。"))
    return (f'<fieldset><legend>{prompt}</legend>{"".join(controls)}'
            f'<div aria-live="polite">{"".join(panels)}</div><small>{caveat}</small></fieldset>')


def advance(report):
    case = example(report)
    informed = case["informed_minimum"]
    fixed = case["fixed_minimum"]
    gap = case["extra"]
    heading = pair(("Can you choose the rule before the shift?", "交班前就得定好规则，名额够吗？"))
    context = pair(("Separate simulation · 839 clips, 100–200 unfamiliar. Allow 66 wrong familiar labels and 30 false accepts. Budget 558 reviews.",
                    "独立模拟 · 共 839 段，陌生动作可能有 100 到 200 段。错判上限 66 段，误收上限改为 30 段。预算 558 个复核名额。"))
    toggle = pair(("Lock one rule in advance", "提前锁定同一套规则"))
    flexible = pair((f"{informed} slots · fits with perfect information",
                     f"{informed} 个名额 · 事先知道准确构成时够用"))
    locked = pair((f"{fixed} slots · short by {gap}", f"{fixed} 个名额 · 还差 {gap} 个"))
    why = pair(("If you knew the exact count, you could pick a different threshold for each of the 101 mixes. Try locking the rule before the batch arrives.",
                "如果提前知道准确数量，101 种构成可以分别选门槛。点上方开关，看看事先固定规则的结果。"))
    action = pair((f"Reserve {gap} more reviews for margin 0.25. It needs the fewest slots among settings that meet both expected error caps across the range.",
                   f"单用 0.25 门槛，再预留 {gap} 个名额。它在整个区间内满足两项预计错误上限的方案中，所需复核名额最少。"))
    return f"""<section class="advance" id="advance"><h3>{heading}</h3><p>{context}</p>
<input type="checkbox" id="freeze" aria-controls="decision"><label for="freeze">{toggle}</label>
<div aria-live="polite" id="decision">
<div class="free"><strong>{flexible}</strong><p>{why}</p></div>
<div class="fixed"><strong>{locked}</strong><p>{action}</p></div></div></section>"""


def build(root=ROOT):
    values, report = evidence_and_report(root)
    links, cards = [], []
    for i, (key, case) in enumerate(CASES.items(), 1):
        topic, question, body, headers, labels, takeaway, source = case
        links.append(f'<a href="#{key}">0{i}　{pair(topic)}</a>')
        head = "".join(f'<th scope="col">{pair(h)}</th>' for h in headers)
        lines = []
        for label, row in zip(labels, values[key]):
            cells = "".join(f'<td>{escape(format_cell(key,j,v))}</td>' for j,v in enumerate(row))
            lines.append(f'<tr><th scope="row">{pair(label)}</th>{cells}</tr>')
        cards.append(f'''<article id="{key}" tabindex="-1">
<div class="tag">0{i}　{pair(topic)}</div>
<h2 id="q{i}">{pair(question)}</h2>
<p>{pair(body)}</p>
<div class="scroll" tabindex="0" role="region" aria-labelledby="q{i}">
<table aria-labelledby="q{i}"><thead><tr>{head}</tr></thead><tbody>{''.join(lines)}</tbody></table></div>
<details><summary>{pair(("What would you do?", "该怎么做？"))}</summary><p>{pair(takeaway)}</p></details>
{stress(report) + advance(report) if key == "capacity" else ""}
<small>{pair(source)}</small></article>''')
    return Template((root / "tour.template").read_text(encoding="utf-8")).substitute(
        links="".join(links), cards="\n".join(cards))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    path = ROOT / "tour.html"
    data = build().encode("utf-8")
    if args.check:
        if path.read_bytes() != data:
            raise SystemExit("Stale tour.html. Regenerate and review the evidence.")
    else:
        path.write_bytes(data)
    print("PASS | four checked comparisons in one bilingual file")


if __name__ == "__main__":
    main()
