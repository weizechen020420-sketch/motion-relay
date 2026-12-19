"use strict";
// Run the shipped scripts and reports in a small offline DOM fixture. This
// exercises control flow and displayed data, not CSS or a browser's layout.
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const read = name => require("node:fs").readFileSync(require("node:path").join(__dirname, name), "utf8");
const html = read("index.html");
const reports = ["model", "metrics", "relay", "pipeline", "cadence", "receipt"].map(s => s + ".json");
const pages = ["signal", "model", "network", "delivery"];

class Element {
  constructor(tag) {
    this.tag = tag;
    this.style = {};
    this.attrs = {}; this.dataset = {};
    this.parts = [];
    this.classList = new Set();
    this.classList.toggle = (key, on) => on ? this.classList.add(key) : this.classList.delete(key);
  }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  removeAttribute(k) { delete this.attrs[k]; }
  append(...args) { this.parts.push(...args); }
  replaceChildren(...args) { this.parts = args; }
  get children() { return this.parts.filter(n => n instanceof Element); }
  get textContent() { return this.parts.map(n => n instanceof Element ? n.textContent : String(n)).join(""); }
  set textContent(text) { this.parts = [String(text)]; }
  querySelectorAll(tag) { return this.children.filter(n => n.tag === tag); }
}

async function openLab(hash = "", unavailable) {
  const nodes = {}, events = {}, location = {hash}, loads = [];
  for (const [tag, kind, id] of html.matchAll(/<(\w+)\b[^>]*\bid="([^"]+)"[^>]*>/g)) {
    assert.ok(!nodes[id], "duplicate ID " + id);
    const node = nodes[id] = new Element(kind);
    node.hidden = /\bhidden\b/.test(tag);
    node.value = tag.match(/value="([^"]+)"/)?.[1] || "";
    if (kind === "select") {
      const body = html.split(tag)[1].split("</select>")[0];
      node.values = Array.from(body.matchAll(/<option value="([^"]+)"/g), m => m[1]);
      node.value = node.values[0];
    }
  }
  for (const [, sample] of html.matchAll(/<button data-sample="(\w+)"/g)) {
    const button = new Element("button");
    button.dataset = {sample};
    nodes.samples.append(button);
  }
  const anchors = Array.from(html.match(/<nav\b[^>]*>([\s\S]*?)<\/nav>/)[1].matchAll(/href="(#[^"]+)"/g),
    m => Object.assign(new Element("a"), {hash: m[1]}));
  const idle = () => {};
  const canvas = {scale: idle, beginPath: idle, moveTo: idle, stroke: idle, fillText: idle, fill: idle,
    lineTo(x, y) { assert.ok(Number.isFinite(x) && Number.isFinite(y)); },
    arc(x, y) { this.lineTo(x, y); }};
  Object.assign(nodes.wave, {clientWidth: 500, clientHeight: 240, getContext: () => canvas});
  const context = vm.createContext({
    document: {
      getElementById: id => nodes[id] || null, createElement: tag => new Element(tag),
      querySelectorAll(selector) { assert.equal(selector, "nav a"); return anchors; }
    },
    window: {addEventListener: (k, callback) => events[k] = callback, scrollTo: idle},
    location, devicePixelRatio: 2,
    ResizeObserver: class { constructor(fn) { events.resize = fn; } observe() {} },
    fetch: async name => {
      loads.push(name);
      assert.ok(reports.includes(name), "unexpected request");
      return {ok: name !== unavailable, json: () => JSON.parse(read(name))};
    }
  });
  const scripts = Array.from(html.matchAll(/<script src="([^"]+)" defer>/g), m => m[1]);
  assert.deepEqual(scripts, ["edge.js", "lab.js"]);
  for (const filename of scripts) await vm.runInContext(read(filename), context, {filename});
  assert.deepEqual(loads.slice().sort(), reports.slice().sort());
  assert.equal(nodes.loading.hidden, !unavailable, nodes.loading.textContent);
  return Object.assign(nodes, {
    anchors, loads, resize: events.resize,
    route(id) { location.hash = "#" + id; events.hashchange(); },
    choose(id, value) {
      assert.ok(nodes[id].values.includes(value));
      nodes[id].value = value;
      nodes[id].onchange();
    },
    upload(file) { nodes.file.files = [file]; return nodes.file.onchange(); },
    rows(id) { return nodes[id].children[0].children.map(tr => tr.children.map(c => c.textContent)); }
  });
}

function pressed(holder) {
  return holder.querySelectorAll("button").filter(b => b.attrs["aria-pressed"] === "true");
}

test("deep links, navigation and unknown fragments expose exactly one current panel", async () => {
  const ui = await openLab("#delivery");
  assert.deepEqual(ui.anchors.map(a => a.hash), pages.map(id => "#" + id));
  for (const id of ["delivery", ...pages, "unknown"]) {
    if (id !== "delivery" || ui.delivery.hidden) ui.route(id);
    const selected = id === "unknown" ? "signal" : id;
    assert.deepEqual(pages.filter(p => !ui[p].hidden), [selected]);
    assert.deepEqual(ui.anchors.filter(a => a.attrs["aria-current"] === "page").map(a => a.hash), ["#" + selected]);
  }
});

test("a missing report leaves an actionable startup message", async () => {
  const ui = await openLab("", "pipeline.json");
  assert.match(ui.loading.textContent, /Reload/);
  assert.ok(pages.every(id => ui[id].hidden));
});

test("signal cursor, canvas, three ranked distances and quality warnings", async () => {
  const ui = await openLab();
  assert.equal(ui.source.textContent, "Synthetic / swing");
  assert.equal(ui.duration.textContent, "192 samples · 6.00 s");
  assert.equal(ui.decision.textContent, "Review");
  assert.match(ui.reason.textContent, /0\.049 < 0\.15/);
  assert.deepEqual(ui.scores.children.map(r => r.children[2].textContent), ["149.98", "157.63", "161.46"]);
  assert.match(ui.position.textContent, /Sample 32 \/ 192.*36 \/ 19 \/ 48/);
  ui.wave.onclick({offsetX: -1});
  assert.match(ui.position.textContent, /Sample 1 \/ 192.*0\.000 s/);
  ui.wave.onclick({offsetX: 800});
  assert.match(ui.position.textContent, /Sample 192 \/ 192.*5\.969 s/);
  ui.cursor.value = "16";
  ui.cursor.oninput();
  ui.resize();
  assert.match(ui.position.textContent, /Sample 17 .*0\.500 s/);
  assert.equal(ui.axis.children.length, 3);
  for (const [button, pattern] of [[1, /one code/], [2, /5%/]]) {
    ui.samples.children[button].onclick();
    assert.equal(ui.decision.textContent, "Inspect signal");
    assert.match(ui.reason.textContent, pattern);
    assert.deepEqual(pressed(ui.samples), [ui.samples.children[button]]);
  }
});

test("a local CSV clamps the cursor, can auto-label and sends no new request", async () => {
  const ui = await openLab();
  ui.wave.onclick({offsetX: 499});
  const text = Array.from({length: 64}, (_, i) => [40 + i % 3, 30, 52].join(",")).join("\r\n");
  await ui.upload({size: text.length, text: async () => text});
  assert.equal(ui.source.textContent, "Local trial");
  assert.deepEqual(pressed(ui.samples), []);
  assert.equal(ui.decision.textContent, "Auto label");
  assert.equal(ui.lead.textContent, "Drink");
  assert.equal(ui.decision.classList.has("warn"), false);
  assert.match(ui.position.textContent, /Sample 64 \/ 64.*1\.969 s/);
  assert.equal(ui.loads.length, reports.length);
});

test("bad and oversized uploads retain the previous signal until recovered", async () => {
  const ui = await openLab();
  const before = ui.position.textContent;
  await ui.upload({size: 12, text: async () => "1 2 3\n1 64 2"});
  assert.equal(ui.fileError.hidden, false);
  assert.match(ui.fileError.textContent, /Line 2/);
  await ui.upload({size: 1048577, text: () => assert.fail("oversized file was read")});
  assert.match(ui.fileError.textContent, /1 MiB/);
  assert.equal(ui.position.textContent, before);
  ui.samples.children[0].onclick();
  assert.equal(ui.fileError.hidden, true);
});

test("a stale file read cannot replace a later selection or surface its error", async () => {
  const ui = await openLab();
  for (const content of ["0 1 2\n".repeat(64), "invalid"]) {
    let finish;
    const pending = ui.upload({size: content.length, text: () => new Promise(resolve => finish = resolve)});
    ui.samples.children[1].onclick();
    finish(content);
    await pending;
    assert.equal(ui.source.textContent, "Synthetic / still");
    assert.equal(ui.fileError.hidden, true);
  }
});

test("all thresholds reconcile accepted, reviewed, correct and wrong counts", async () => {
  const ui = await openLab("#model");
  assert.equal(pressed(ui.thresholds)[0].textContent, "0.15");
  assert.deepEqual(ui.rows("coverage").slice(1).map(r => r[1]),
    ["405 / 705", "300", "339", "66", "57.45%", "83.70%"]);
  const accepted = [];
  for (const button of ui.thresholds.children) {
    button.onclick();
    assert.deepEqual(pressed(ui.thresholds), [button]);
    const [total, reviews, right, wrong, coverage, accuracy] = ui.rows("coverage").slice(1).map(r => r[1]);
    const n = parseInt(total, 10);
    accepted.push(n);
    assert.equal(n + Number(reviews), 705);
    assert.equal(Number(right) + Number(wrong), n);
    assert.equal(coverage, (100 * n / 705).toFixed(2) + "%");
    assert.equal(accuracy, (100 * Number(right) / n).toFixed(2) + "%");
  }
  assert.deepEqual(accepted, [705, 602, 493, 405, 272, 106]);
});

test("matrix keeps the selected actual/predicted pair through model changes", async () => {
  const ui = await openLab("#model");
  assert.match(ui.mistake.textContent, /Climb stairs → Walk\. 68 of 102 trials \(66\.67%\)/);
  assert.deepEqual(ui.rows("comparison").slice(1).map(r => r[1]), ["70.78%", "67.94%", "78.30%"]);
  assert.match(ui.cadence.textContent, /86 to 46/);
  const buttons = () => ui.matrix.querySelectorAll("button");
  buttons()[42].onclick();
  for (const [variant, count] of [["multi", 34], ["cadence", 15], ["model", 18]]) {
    ui.choose("variant", variant);
    assert.equal(buttons().length, 49);
    assert.equal(buttons().reduce((sum, b) => sum + Number(b.textContent), 0), 705);
    assert.deepEqual(pressed(ui.matrix), [buttons()[42]]);
    assert.equal(ui.mistake.textContent, buttons()[42].attrs["aria-label"]);
    assert.ok(ui.mistake.textContent.startsWith("Walk → Climb stairs. " + count + " of 100"));
  }
});

test("changing outbox policy preserves event selection and shows both delays", async () => {
  const ui = await openLab("#network");
  assert.equal(ui.grid.children.length, 72);
  assert.equal(ui.eventTitle.textContent, "Event 31 · review");
  assert.deepEqual(ui.rows("traces").slice(1), [
    ["FIFO", "11 s", "late", "1"], ["Review first", "3 s", "on time", "1"]
  ]);
  assert.match(ui.grid.children[30].className, /late flag/);
  ui.grid.children[41].onclick();
  ui.choose("policy", "priority");
  assert.match(ui.grid.children[30].className, /on_time flag/);
  assert.equal(pressed(ui.grid)[0].textContent, "42");
  assert.equal(ui.event.textContent, "Emitted at 41 s. Deadline at 46 s.");
  assert.deepEqual(ui.rows("traces").slice(1).map(r => r[1]), ["5 s", "6 s"]);
  assert.deepEqual(ui.rows("netTable")[1], ["On time", "43", "44"]);
  ui.route("signal");
  ui.route("network");
  assert.equal(pressed(ui.grid)[0].textContent, "42");
});

test("clean link, lost replies, eviction and expiry have distinct traces", async () => {
  const ui = await openLab("#network");
  const scenario = i => ui.scenarios.children[i].onclick();
  scenario(0);
  assert.deepEqual(ui.rows("netTable")[1], ["On time", "72", "72"]);
  scenario(2);
  assert.equal(pressed(ui.grid)[0].textContent, "7");
  assert.deepEqual(ui.rows("traces")[1], ["FIFO", "0 s", "on time", "2"]);
  assert.match(ui.receiver.textContent, /6 replies.*6 times.*78 requests.*72 distinct/);
  scenario(3);
  assert.deepEqual(ui.rows("traces")[1], ["FIFO", "—", "evicted", "0"]);
  ui.grid.children[20].onclick();
  assert.deepEqual(ui.rows("traces")[2], ["Review first", "—", "expired", "0"]);
  assert.equal(ui.grid.children.filter(b => b.className.includes("missing")).length, 12);
});

test("delivery totals, bars and priority tradeoffs reconcile in all four scenarios", async () => {
  const ui = await openLab("#delivery");
  assert.deepEqual(ui.impact.children.map(card => card.children[0].textContent), ["+36", "-11"]);
  const cases = JSON.parse(read("pipeline.json")).cases;
  const keys = ["correct_on_time", "wrong_on_time", "review_on_time", "late", "missing"];
  assert.equal(ui.links.children.length, 4);
  for (const button of ui.links.children) {
    button.onclick();
    const report = cases.find(c => c.title === button.textContent);
    const rows = ui.rows("totals");
    assert.deepEqual(rows[6], ["All trials", "705", "705"]);
    for (const [i, policy] of ["fifo", "priority"].entries()) {
      const counts = rows.slice(1, 6).map(r => Number(r[i + 1]));
      assert.deepEqual(counts, keys.map(k => report[policy][k]));
      assert.equal(counts.reduce((a, b) => a + b), 705);
      const stack = ui.bars.children[2 * i + 1];
      assert.deepEqual(stack.children.map(p => p.style.width), counts.map(n => (100 * n / 705).toFixed(2) + "%"));
    }
    if (report.id === "ack") assert.match(ui.tradeoff.textContent, /58 retries/);
    if (report.id === "limited") assert.match(ui.tradeoff.textContent, /rise by 11/);
  }
});

// Release review uses a separate entry point so the signal lab works independently.
const review = require("./review.js");
const network = JSON.parse(read("neural.json"));
const orders = JSON.parse(read("sensitivity.json"));
const cases = JSON.parse(read("claims.json"));

test("storage limits include biases, preprocessing and channel scales", () => {
  const b = network.budget;
  assert.match(review.storage(b,1903), /Neither/);
  for (const size of [1904,2048,5363]) assert.match(review.storage(b,size),/Only/);
  assert.match(review.storage(b,5364),/Both/);
});

test("a better network overall can introduce more walking errors", () => {
  assert.deepEqual(review.compare(network,6,0).map(r=>[r.hits,r.errors,r.total]),
    [[552,15,100],[578,21,100],[578,21,100]]);
  assert.deepEqual(review.compare(network,3,1).map(r=>r.errors), [34,13,13]);
  for(const bad of [[1,1],[-1,1],[1,7],[1.5,1]]) assert.throws(()=>review.compare(network,...bad));
});

test("policy ranking matches exhaustive paired point totals", () => {
  for (const c of orders.cases) {
    for(let w=0;w<=10;w++) {
      const score = r=>r.correct_on_time*10 + r.review_on_time*w;
      const expected=c.trials.map(t=>score(t.priority)-score(t.fifo));
      const actual=review.summary(c.trials,w);
      assert.deepEqual(actual.differences,expected);
      assert.equal(actual.fifo+actual.priority+actual.ties,64);
      assert.equal(actual.fifo,expected.filter(x=>x<0).length);
      assert.equal(actual.priority,expected.filter(x=>x>0).length);
    }
  }
});

test("exhibit a tie and reject out-of-range credits", () => {
  const outages=orders.cases.find(c=>c.id==="outage").trials;
  assert.equal(review.summary(outages,2).ties,1);
  assert.equal(review.summary(outages,3).priority,46);
  assert.equal(review.summary(outages,0).fifo,64);
  for(const w of [null,NaN,Infinity,-1,10.1,2.5]) assert.throws(()=>review.summary(outages,w));
});

function openReview() {
  const src=read("review.html"),nodes={};
  for (const [,tag,id] of src.matchAll(/<(\w+)\b[^>]*\bid="([^"]+)"[^>]*>/g)) {
    assert.ok(!nodes[id],id);
    nodes[id]=new Element(tag);
    nodes[id].dataset={};
  }
  for(const id of ["pair","traffic"]) nodes[id].value=src.split('id="'+id+'"')[1].match(/<option value="([^"]+)"/)[1];
  for(const id of ["credits","size"]) nodes[id].value=src.split('id="'+id+'"')[1].match(/value="(\d+)"/)[1];
  const context=vm.createContext({
    module:{exports:{}},location:{hash:""},
    document:{getElementById:id=>nodes[id],createElement:tag=>new Element(tag)}
  });
  vm.runInContext(read("review.js"),context);
  context.module.exports.start(network,orders,cases);
  assert.equal(nodes.content.hidden,false);
  return nodes;
}

test("review page links each error choice to a specific confusion pair",()=>{
  const ui=openReview();
  assert.match(ui.detail.textContent,/\+6 mistakes/);
  ui.pair.value="3,1";ui.pair.onchange();
  assert.match(ui.detail.textContent,/-21 mistakes/);
  ui.size.value="1024";ui.size.oninput();
  assert.match(ui.fit.textContent,/Neither/);
});

test("switching storage and credit preserves the inspected order",()=>{
  const ui=openReview();
  assert.equal(ui.runs.children.length,64);
  ui.runs.children[27].onclick();
  ui.traffic.value="limited";ui.traffic.onchange();
  ui.credits.value="10";ui.credits.oninput();
  assert.equal(ui.trial.textContent,"Order 28 of 64");
  assert.match(ui.summary.textContent,/33 .*23 .*8/);
  assert.match(ui.delta.textContent,/-90 points/);
  assert.equal(pressed(ui.runs)[0].textContent,"28");
});

test("all draft facts keep verdicts hidden until the user answers",()=>{
  const ui=openReview();
  assert.equal(ui.casebox.children.length,20);
  for(const c of cases.cases) {
    ui.casebox.value=c.id;ui.casebox.onchange();
    assert.equal(ui.reasonCode.textContent,"");
    assert.equal(ui.explain.textContent,"");
    assert.equal(ui.translation.textContent,"");
    assert.deepEqual(JSON.parse(ui.input.textContent),c.input);
    (c.ok?ui.block:ui.allow).onclick();
    assert.match(ui.verdict.textContent,/Check again/);
    (c.ok?ui.allow:ui.block).onclick();
    assert.match(ui.verdict.textContent,/Correct/);
    assert.equal(ui.reasonCode.textContent,c.reason);
    assert.equal(ui.explain.textContent,c.en);
    assert.equal(ui.translation.textContent,c.zh);
  }
});

const shift = require("./shift.js");
const probe = JSON.parse(read("open_set.json"));
const frames = JSON.parse(read("rotation.json"));

test("six review thresholds reconcile both groups with and without a gate",()=>{
  for(const p of probe.points){
    const result=shift.counts(p,705,134);
    assert.ok(result.avoided>=0 && result.lost>=0);
    assert.equal(result.extra,result.lost+result.avoided+p.margin.known.wrong-p.guarded.known.wrong);
    assert.throws(()=>shift.counts(p,704,134));
  }
  assert.deepEqual(shift.counts(probe.points.find(p=>p.threshold===.15),705,134),
                   {avoided:3,lost:9,extra:12});
});

test("the sample rotates about 31.5 without changing its vector length",()=>{
  const input=[36,19,48];
  const expected={identity:input,x90:[36,15,19],x180:[36,44,15],
    y90:[48,19,27],y180:[27,19,15],z90:[44,36,48],z180:[27,44,48]};
  const norm=r=>r.reduce((a,b)=>a+(2*b-63)**2,0);
  assert.deepEqual(Object.keys(shift.frames),Object.keys(frames.scenarios));
  for(const k of Object.keys(shift.frames)){
    const r=shift.rotate(input,k);
    assert.deepEqual(r,expected[k]);
    assert.equal(norm(r),norm(input));
  }
});

test("the robustness panels show all orientations and unfamiliar-action rates",()=>{
  const nodes={};
  for(const [,kind,id] of read("shift.html").matchAll(/<(\w+)\b[^>]*\bid="([^"]+)"[^>]*>/g))
    nodes[id]=new Element(kind);
  const ctx=vm.createContext({module:{exports:{}},location:{hash:""},
    document:{getElementById:id=>nodes[id],createElement:tag=>new Element(tag)}});
  vm.runInContext(read("shift.js"),ctx);
  const load=ctx.module.exports.startShift;
  assert.throws(()=>load({...probe,source_sha256:"different"},frames));
  load(probe,frames);
  assert.equal(nodes.errorRate.textContent,"15.67% → 13.43%");
  assert.equal(nodes.sample.textContent,"X 27Y 19Z 15");
  assert.match(nodes.impactMsg.textContent,/323 predictions/);
  assert.equal(nodes.margins.children.length,6);
  assert.equal(nodes.poses.children.length,7);
  for(const [i,btn] of nodes.margins.children.entries()){
    btn.onclick();
    const p=probe.points[i];
    assert.equal(nodes.errorRate.textContent, [p.margin,p.guarded]
      .map(d=>(100*d.unknown.false_accept/134).toFixed(2)+"%").join(" → "));
  }
  for(const [i,btn] of nodes.poses.children.entries()){
    btn.onclick();
    const report=Object.values(frames.scenarios)[i];
    assert.equal(nodes.scoresByAxis.children[0].children[1].children[1].textContent,String(report.full.correct));
    assert.equal(nodes.scoresByAxis.children[0].children[2].children[1].textContent,"473");
  }
});

function openRecovery(data = JSON.parse(read("restart.json"))) {
  const page = read("restart.html");
  const nodes = {};
  for (const [,kind,id] of page.matchAll(/<(\w+)\b[^>]*\bid="([^"]+)"[^>]*>/g)) {
    assert.ok(!nodes[id], "duplicate ID " + id);
    nodes[id] = new Element(kind);
  }
  const ctx = vm.createContext({module:{exports:{}},
    document:{getElementById:id=>nodes[id],createElement:tag=>new Element(tag)}});
  vm.runInContext(read("restart.js"), ctx);
  ctx.module.exports.startRecovery(data);
  return nodes;
}

test("sender recovery distinguishes the boot backlog from the final deadline", () => {
  assert.match(html, /href="restart.html"/);
  assert.match(read("restart.html"), /src="restart.js"/);
  const ui = openRecovery();
  assert.equal(ui.evidence.hidden, false);
  assert.equal(ui.pending.textContent, "20");
  assert.equal(ui.stored.textContent, "12");
  assert.equal(ui.next.textContent, "#33");
  assert.equal(ui.remaining.textContent, "0 pending at end");
  assert.equal(ui.tally.textContent, "72 requests · 72 unique · 29 late");
  assert.equal(ui.grid.children.length, 72);
  for (const [seq,delay] of [[13,20],[41,6],[42,5],[72,0]]) {
    ui.grid.children[seq - 1].onclick();
    assert.equal(ui.delay.textContent, delay + " s to storage");
    assert.equal(ui.status.textContent, delay > 5 ? "Late" : "On time");
    assert.equal(ui.grid.children.filter(b => b.attrs["aria-pressed"] === "true").length, 1);
  }
});

test("all lost replies show an overlapping sender and receiver row", () => {
  const ui = openRecovery();
  ui.choices.children[1].onclick();
  assert.equal(ui.checkpoint.children.length, 6);
  assert.equal(ui.tally.textContent, "78 requests · 72 unique · 0 late");
  for (const [i,seq] of [7,16,28,35,59,69].entries()) {
    ui.checkpoint.value = String(i);
    ui.checkpoint.onchange();
    assert.equal(ui.pending.textContent, "1");
    assert.equal(ui.stored.textContent, String(seq));
    assert.equal(ui.next.textContent, "#" + (seq + 1));
    assert.equal(ui.grid.children[seq-1].attrs["aria-pressed"], "true");
    assert.equal(ui.reply.textContent, "No reply → HTTP 200");
    assert.equal(ui.delay.textContent, "0 s to storage");
  }
});

test("an idle restart keeps the next ID and switching scenarios clears stale rows", () => {
  const ui = openRecovery();
  ui.choices.children[2].onclick();
  assert.equal(ui.pending.textContent, "0");
  assert.match(ui.eventTitle.textContent, /^#72 /);
  ui.checkpoint.value = "1";
  ui.checkpoint.onchange();
  assert.equal(ui.next.textContent, "#73");
  assert.equal(ui.eventTitle.textContent, "#73 · walk");
  assert.equal(ui.reply.textContent, "HTTP 201");
  ui.choices.children[0].onclick();
  assert.equal(ui.grid.children.length, 72);
  assert.equal(ui.checkpoint.children.length, 1);
  assert.match(ui.eventTitle.textContent, /^#13 /);
});

test("inconsistent recovery reports do not render", () => {
  for (const change of [c => c.late++, c => c.checkpoints[0].pending.push(99),
                        c => c.events[0].responses[0] = 409, c => c.events[0].status = "late"]) {
    const data = JSON.parse(read("restart.json"));
    change(data.cases[0]);
    assert.throws(() => openRecovery(data), /Inconsistent delivery evidence/);
  }
});
