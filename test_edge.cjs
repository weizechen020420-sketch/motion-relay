"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const Motion = require("./edge.js");
const swing = Motion.sample("swing");

function near(a, b, tolerance = 1e-12) {
  assert.ok(Math.abs(a - b) <= tolerance, a + " differs from " + b);
}

test("browser entry point works without CommonJS or DOM", () => {
  const box = {};
  const source = require("node:fs").readFileSync(require.resolve("./edge.js"), "utf8");
  require("node:vm").runInNewContext(source, box);
  assert.deepEqual(Object.keys(box.Motion), Object.keys(Motion));
  assert.deepEqual(Array.from(box.Motion.extract(swing)), Motion.extract(swing));
});

test("round-trip spaces, tabs, comma-separated rows, BOM and CRLF", () => {
  const mixed = swing.map((row, i) => row.join(i % 2 ? ", " : " \t ")).join("\r\n");
  assert.deepEqual(Motion.parse("\uFEFF" + mixed + "\r\n"), swing);
  assert.deepEqual(Motion.parse(mixed), swing);
});

test("invalid records report their original line", () => {
  for (const bad of ["", " ", "1", "1,2,3,4", "2,,3", "1 2 3 4", "1 2 -3",
                     "3 4 64", "0 1 1.2", "2 1e1 3", "0x1,2,3", "1 2,3"]) {
    assert.throws(() => Motion.parse("1 2 3\n".repeat(8) + bad + "\n" + "0,0,0\n".repeat(56)), /Line 9\b/);
  }
  assert.throws(() => Motion.extract(new Array(64)), /Line 1\b/);
  assert.throws(() => Motion.quality([...swing, [0, NaN, 1]]), /Line 193, column 2/);
});

test("trial length limits, including oversized pasted input", () => {
  const lines = n => "0 1 63\n".repeat(n);
  assert.throws(() => Motion.parse(lines(63)), /64/);
  for (const n of [64, 16384]) assert.equal(Motion.parse(lines(n)).length, n);
  assert.throws(() => Motion.parse(lines(16385)), /16385/);
  assert.throws(() => Motion.parse(" ".repeat(1048577)), /characters/);
});

test("alternating signed acceleration has population std 1.5 g and step 3 g", () => {
  const rows = Array.from({length: 64}, (_, i) => [i % 2 * 63, 0, 63]);
  const vector = Motion.extract(rows);
  assert.equal(vector.length, 60);
  for (let j = 0; j < vector.length; j += 12) {
    assert.deepEqual(vector.slice(j, j + 9), [0, 1.5, 3, -1.5, 0, 0, 1.5, 0, 0]);
    near(vector[j + 9], Math.sqrt(6.75));
    near(vector[j + 10], 0, 1e-7);
    assert.equal(vector[j + 11], 0);
  }
});

test("67 rows split as 16, 17, 17, 17 with no step across quarter boundaries", () => {
  const rows = [10, 20, 30, 40].flatMap((x, i) => Array(i ? 17 : 16).fill([x, 32, 32]));
  const vector = Motion.extract(rows);
  near(vector[2], 30 / 21 / 66);
  for (let i = 1; i <= 4; i++) {
    near(vector[12 * i], (10 * i - 31.5) / 21);
    assert.equal(vector[12 * i + 2], 0);
  }
});

function fixture() {
  return {
    classes: Array.from("abcdefg"), mean: Motion.extract(swing), scale: Array(60).fill(1),
    centers: [4, 2, 3, 5, 6, 7, 8].map(x => [point(x)]), threshold: 0.15
  };
}

function point(x) {
  return [x, ...Array(59).fill(0)];
}

test("standardization covers every coordinate and margin compares distinct classes", () => {
  const m = fixture();
  m.mean[59] -= 6;
  m.scale[59] = 2;
  m.centers[0].push(point(1), point(1.01));
  const result = Motion.predict(m, swing);
  assert.deepEqual(result.distances, [10, 13, 18, 34, 45, 58, 73]);
  assert.equal(result.index, 0);
  assert.equal(result.label, "a");
  near(result.margin, 1 - 10 / 13);
  assert.equal(result.review, false);
  m.threshold = result.margin;
  assert.equal(Motion.predict(m, swing).review, false);
  m.threshold += 0.001;
  assert.equal(Motion.predict(m, swing).review, true);
});

test("ties resolve to first class, including zero-distance ties", () => {
  for (const d of [0, 1]) {
    const m = fixture();
    m.centers[2] = [point(-d)];
    m.centers[5] = [point(d)];
    const result = Motion.predict(m, swing);
    assert.equal(result.index, 2);
    assert.equal(result.margin, 0);
    assert.equal(result.review, true);
  }
});

test("bad model metadata and invalid distances fail explicitly", () => {
  for (const damage of [
    m => m.classes[0] = "b", m => m.scale[1] = 0, m => m.mean.pop(),
    m => m.centers[1] = [], m => m.centers[1] = Array(4).fill(point(1)),
    m => m.centers[1][0][1] = NaN, m => m.centers[1][0][1] = 1e300
  ]) {
    const m = fixture();
    damage(m);
    assert.throws(() => Motion.predict(m, swing), /Invalid|numeric/);
  }
});

test("quality uses fraction of axis readings, with an inclusive 5% boundary", () => {
  const rows = swing.slice(0, 80).map(row => row.slice());
  for (let i = 0; i < 11; i++) rows[i][0] = i % 2 ? 63 : 0;
  assert.equal(Motion.quality(rows).bad, false);
  rows[0][1] = 63;
  assert.equal(Motion.quality(rows).clipped, 0.05);
  assert.equal(Motion.quality(rows).bad, true);
});

test("all synthetic samples run through the exported model", () => {
  const model = require("./model.json");
  for (const type of ["still", "swing", "clipped"]) {
    const rows = Motion.sample(type);
    assert.equal(rows.length, 192);
    const q = Motion.quality(rows);
    assert.equal(q.bad, type !== "swing");
    assert.equal(q.clipped > 0, type === "clipped");
    const r = Motion.predict(model, rows);
    assert.equal(r.distances.length, 7);
    assert.equal(r.label, model.classes[r.index]);
    assert.ok(r.margin >= 0 && r.margin <= 1);
    assert.equal(r.review, r.margin < model.threshold);
  }
  assert.throws(() => Motion.sample("unknown"), /Unknown/);
});
