/* Motion Relay · deterministic inference on one already segmented wrist trial.
 * No dependencies, transport, storage or device permissions.
 */
(function (root) {
  "use strict";
  const MIN = 64, MAX = 16384, DIM = 60, CLASSES = 7;
  const countError = "Expected 64 to 16384 samples.";

  function validateRow(row, i) {
    if (!Array.isArray(row) || row.length !== 3) {
      throw new Error("Line " + (i + 1) + " needs three integer codes separated by spaces or commas.");
    }
    for (let axis = 0; axis < 3; axis++) {
      const v = row[axis];
      if (!Number.isInteger(v) || v < 0 || v > 63) {
        throw new Error("Line " + (i + 1) + ", column " + (axis + 1) + " needs an integer from 0 to 63.");
      }
    }
  }

  function checkRows(rows) {
    if (!Array.isArray(rows) || rows.length < MIN || rows.length > MAX) {
      throw new Error(countError);
    }
    for (let i = 0; i < rows.length; i++) validateRow(rows[i], i);
  }

  function parse(text) {
    if (typeof text !== "string" || text.length > 1048576) {
      throw new Error("Use plain text up to 1,048,576 characters.");
    }
    const lines = text.split(/\r\n?|\n/, MAX + 2);
    if (lines[lines.length - 1] === "") lines.pop();
    if (lines.length > MAX) throw new Error("Line 16385 exceeds the sample limit.");
    const rows = lines.map((line, i) => {
      line = line.trim();
      const fields = line.includes(",") ? line.split(",", 4) : line.split(/[ \t]+/, 4);
      const row = fields.map(x => /^\d+$/.test(x.trim()) ? Number(x) : NaN);
      validateRow(row, i);
      return row;
    });
    if (rows.length < MIN) throw new Error(countError);
    return rows;
  }

  // Keep scalar addition order aligned with the Python and C paths.
  function extract(rows) {
    checkRows(rows);
    const g = rows.map(([a, b, c]) => {
      const x = (a - 31.5) / 21, y = (b - 31.5) / 21, z = (c - 31.5) / 21;
      return [x, y, z, Math.sqrt(x * x + y * y + z * z)];
    });
    const result = [];
    function block(from, to) {
      const n = to - from;
      for (let a = 0; a < 4; a++) {
        let sum = 0, squared = 0, change = 0;
        for (let i = from; i < to; i++) {
          const v = g[i][a];
          sum += v;
          squared += v * v;
          if (i > from) change += Math.abs(v - g[i - 1][a]);
        }
        const mu = sum / n;
        result.push(mu, Math.sqrt(Math.max(0, squared / n - mu * mu)), change / (n - 1));
      }
    }
    block(0, rows.length);
    for (let k = 0; k < 4; k++) {
      block(Math.floor(rows.length * k / 4), Math.floor(rows.length * (k + 1) / 4));
    }
    return result;
  }

  function vector(v) {
    if (!Array.isArray(v) || v.length !== DIM) return false;
    for (const value of v) if (!Number.isFinite(value)) return false;
    return true;
  }

  function checkModel(m) {
    if (!m || !Array.isArray(m.classes) || m.classes.length !== CLASSES ||
        new Set(m.classes).size !== CLASSES ||
        !Array.isArray(m.centers) || m.centers.length !== CLASSES ||
        !vector(m.mean) || !vector(m.scale) || m.scale.includes(0) ||
        !Number.isFinite(m.threshold) || m.threshold < 0 || m.threshold > 1) {
      throw new Error("Invalid model metadata or feature scales.");
    }
    for (let i = 0; i < CLASSES; i++) {
      const group = m.centers[i];
      if (typeof m.classes[i] !== "string" || !m.classes[i].trim() ||
          !Array.isArray(group) || group.length < 1 || group.length > 3) {
        throw new Error("Invalid class or prototype count.");
      }
      for (const point of group) if (!vector(point)) throw new Error("Invalid prototype.");
    }
  }

  function predict(model, rows) {
    checkModel(model);
    const z = extract(rows).map((v, j) => (v - model.mean[j]) / model.scale[j]);
    const distances = model.centers.map(group => {
      let closest = Infinity;
      for (const point of group) {
        let distance = 0;
        for (let j = 0; j < DIM; j++) {
          const d = z[j] - point[j];
          distance += d * d;
        }
        if (!Number.isFinite(distance)) throw new Error("Distance outside numeric range.");
        closest = Math.min(closest, distance);
      }
      return closest;
    });
    // Compare distinct classes, even if the two nearest prototypes share a label.
    const [best, second] = distances.slice().sort((a, b) => a - b);
    const index = distances.indexOf(best);
    const margin = second > 0 ? 1 - best / second : 0;
    return { index, label: model.classes[index], margin, review: margin < model.threshold, distances };
  }

  // Input heuristics are independent of the classifier's distance margin.
  // A still device can be legitimate. These flags call for inspection only.
  function quality(rows) {
    checkRows(rows);
    const lo = [63, 63, 63], hi = [0, 0, 0];
    let rails = 0;
    for (const row of rows) {
      for (let a = 0; a < 3; a++) {
        lo[a] = Math.min(lo[a], row[a]);
        hi[a] = Math.max(hi[a], row[a]);
        if (row[a] === 0 || row[a] === 63) rails++;
      }
    }
    const clipped = rails / (3 * rows.length);
    if (clipped >= 0.05) return {bad: true, reason: "At least 5% of axis values hit a sensor limit.", clipped};
    if (hi.every((v, i) => v - lo[i] <= 1)) {
      return {bad: true, reason: "All three axes vary by one code or less.", clipped};
    }
    return {bad: false, reason: "No clipping or low-motion flag.", clipped};
  }

  // Synthetic inputs for exercising the interface. No recorded trials are embedded.
  function sample(type) {
    if (!["swing", "still", "clipped"].includes(type)) throw new Error("Unknown sample.");
    const code = x => Math.max(0, Math.min(63, Math.round(x)));
    return Array.from({length: 192}, (_, i) => {
      if (type === "still") return [32, 31, 52];
      const t = 2 * Math.PI * i / 32;
      const swing = Math.sin(1.5 * t);
      return [code(32 + (type === "clipped" ? 46 : 13) * swing),
              code(27 + 8 * Math.cos(1.5 * t)), code(49 + 5 * Math.sin(3 * t + 0.31))];
    });
  }

  const api = Object.freeze({parse, extract, predict, sample, quality});
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.Motion = api;
})(globalThis);
