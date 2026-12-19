"use strict";

const scenarios = {
  outage: {
    name: "Offline exit",
    title: "The link went down before the sender stopped.",
    hint: "Compare #41 and #42. New messages can still miss the deadline while the queue drains.",
    finding: p => `Events #${p.pending[0]}–#${p.pending.at(-1)} were still in SQLite. The sender resumed in order at 32 s, with two uploads per second and one new reading per second.`
  },
  ack: {
    name: "Lost reply",
    title: "The receiver saved a message. The sender never heard back.",
    hint: "Switch checkpoints to inspect each retry. The waiting and stored counts overlap by one.",
    finding: p => `Event #${p.pending[0]} appeared in both databases. Retrying with the original ID let the receiver confirm the earlier write without adding a row.`
  },
  drained: {
    name: "After delivery",
    title: "Every reply arrived before the sender stopped.",
    hint: "Compare #72 with #73. The counter survives even after the sender removes every pending row.",
    finding: (p, i) => i === 0
      ? "The queue reopened empty. The sender had a chance to upload, sent nothing and exited again."
      : `Still empty after the second exit. The next reading used #${p.next_seq} and the receiver stored it once.`
  }
};

function startRecovery(data) {
  if (data.schema !== 1 || data.synthetic !== true || data.cases.length !== 3)
    throw Error("Unexpected report");
  const $ = id => document.getElementById(id);
  const put = (id, value) => { $(id).textContent = value; };
  function add(parent, tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    $(parent).append(node);
    return node;
  }
  const cases = Object.keys(scenarios).map(id => data.cases.find(c => c.id === id));
  for (const c of cases) {
    if (!c || c.unique !== c.events.length || c.requests !== c.unique + c.retries ||
        c.late + c.on_time !== c.unique || !c.exits || c.exits !== c.checkpoints.length ||
        c.late !== c.events.filter(e => e.status === "late").length ||
        c.retries !== c.events.filter(e => e.attempts === 2).length ||
        c.events.some((e, i) => e.seq !== i + 1 || e.first < e.at ||
          e.attempts !== e.responses.length ||
          !["[201]", "[null,200]"].includes(JSON.stringify(e.responses)) ||
          e.status !== (e.first - e.at > 5 ? "late" : "on_time")) ||
        c.checkpoints.some(p => p.pending.some(seq => !c.events[seq - 1])))
      throw Error("Inconsistent delivery evidence");
  }

  function select(c) {
    const scenario = scenarios[c.id];
    cases.forEach((item, i) => $("choices").children[i].setAttribute("aria-pressed", item === c));
    put("cause", scenario.title);
    put("hint", scenario.hint);
    put("tally", `${c.requests} requests · ${c.unique} unique · ${c.late} late`);
    put("remaining", `${c.remaining} pending at end`);
    $("checkpoint").replaceChildren();
    c.checkpoints.forEach((p, i) => {
      add("checkpoint", "option", `${i + 1} / ${c.exits} · exit at ${p.at} s`).value = String(i);
    });

    function inspect(e) {
      const delay = e.first - e.at;
      const late = e.status === "late";
      for (const button of $("grid").children) button.setAttribute("aria-pressed", false);
      $("grid").children[e.seq - 1].setAttribute("aria-pressed", true);
      put("eventTitle", `#${e.seq} · ${e.label.replaceAll("_", " ")}`);
      put("delay", `${delay} s to storage`);
      put("status", late ? "Late" : "On time");
      $("status").classList.toggle("warn", late);
      put("timing", `Created at ${e.at} s · first stored at ${e.first} s`);
      put("reply", e.responses.map(code => code === null ? "No reply" : "HTTP " + code).join(" → "));
      put("explain", e.attempts > 1
        ? "HTTP 200 confirms an identical event already existed. The first write counts for the deadline."
        : late ? `HTTP 201 confirms a new row. It arrived ${delay - 5} s past the deadline.`
        : "HTTP 201 confirms a new row within the five-second deadline.");
    }
    $("grid").replaceChildren();
    for (const e of c.events) {
      const button = add("grid", "button", e.seq);
      const retry = e.attempts > 1;
      button.className = retry ? "retry" : e.status;
      button.setAttribute("aria-label", `Event ${e.seq}, ${e.status.replace("_", " ")}${retry ? ", retried" : ""}`);
      button.onclick = () => inspect(e);
    }
    const picker = $("checkpoint");
    picker.onchange = () => {
      const i = Number(picker.value);
      const p = c.checkpoints[i];
      put("pending", p.pending.length);
      put("stored", p.stored);
      put("next", "#" + p.next_seq);
      put("finding", scenario.finding(p, i));
      inspect(c.events[(p.pending[0] || (i === 0 ? p.stored : p.next_seq)) - 1]);
    };
    picker.value = "0";
    picker.onchange();
  }

  $("choices").replaceChildren();
  for (const c of cases)
    add("choices", "button", scenarios[c.id].name).onclick = () => select(c);
  select(cases[0]);
  $("evidence").hidden = false;
}

if (typeof module !== "undefined") module.exports = {startRecovery};
else fetch("restart.json")
  .then(response => {
    if (!response.ok) throw Error("Missing evidence");
    return response.json();
  })
  .then(startRecovery)
  .catch(() => {
    const alert = document.getElementById("failure");
    alert.textContent = "The recovery report could not be loaded or verified. Open Run data below or serve the repository over HTTP.";
    alert.hidden = false;
  });
