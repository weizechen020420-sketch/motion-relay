// AI-assisted simulation using fixed group rates from 705 familiar and 134 unfamiliar clips.
function forecast(rows, low, high, slots, wrong, falseCap) {
  const known = 705, unknown = 134, size = known + unknown;
  const count = x => Number.isInteger(x) && x >= 0 && x <= size;
  if (![low, high, slots, wrong, falseCap].every(count) || low > high) {
    throw new RangeError("Use integers from 0 to 839 and an ordered interval");
  }
  const margins = [0, 0.05, 0.10, 0.15, 0.25, 0.40];
  if (!Array.isArray(rows) || rows.length !== 2 * margins.length) {
    throw new TypeError("Expected twelve policies");
  }

  // All projected counts share this denominator. Even the largest numerator
  // (839 * 705 * 134) is an exact integer in a JavaScript Number.
  const den = known * unknown;
  const seen = new Set();
  const fixed = [];
  const curve = Array(high - low + 1).fill(null);
  for (const row of rows) {
    if (!row || typeof row !== "object" || Array.isArray(row) ||
        Object.keys(row).length !== 6 ||
        !["rule", "threshold", "correct", "wrong", "false_accept", "reviews"]
          .every(k => Object.prototype.hasOwnProperty.call(row, k))) {
      throw new TypeError("Expected a complete policy record");
    }
    const {rule, threshold, correct, wrong: errors, false_accept: falseLabels, reviews} = row;
    if (!["margin", "guarded"].includes(rule) || !margins.includes(threshold) ||
        ![correct, errors, falseLabels, reviews].every(count) ||
        correct + errors > known || falseLabels > unknown ||
        correct + errors + falseLabels + reviews !== size) {
      throw new RangeError("Inconsistent policy or group counts");
    }
    const key = rule + "/" + threshold;
    if (seen.has(key)) throw new RangeError("Repeated policy");
    seen.add(key);

    const peak = {rule, threshold, correct: size * den, wrong: 0, false_accept: 0, reviews: 0};
    for (let n = low; n <= high; n++) {
      const a = (size - n) * unknown, b = n * known;
      const hits = correct * a, misses = errors * a, falseHits = falseLabels * b;
      const held = size * den - hits - misses - falseHits;
      // Distinct worst cases can occur in different batches.
      peak.correct = Math.min(peak.correct, hits);
      peak.wrong = Math.max(peak.wrong, misses);
      peak.false_accept = Math.max(peak.false_accept, falseHits);
      peak.reviews = Math.max(peak.reviews, held);
      if (misses <= wrong * den && falseHits <= falseCap * den) {
        const needed = Math.ceil(held / den);
        curve[n - low] = Math.min(curve[n - low] ?? Infinity, needed);
      }
    }
    if (peak.wrong <= wrong * den && peak.false_accept <= falseCap * den) fixed.push(peak);
  }

  function rank(a, b) {
    return b.correct - a.correct || a.reviews - b.reviews ||
      a.false_accept - b.false_accept || a.wrong - b.wrong ||
      Number(a.rule === "guarded") - Number(b.rule === "guarded") || a.threshold - b.threshold;
  }
  function display(row) {
    if (!row) return null;
    return {rule: row.rule, threshold: row.threshold, reviews: row.reviews / den,
            correct: row.correct / den, wrong: row.wrong / den, false_accept: row.false_accept / den};
  }

  const choice = fixed.sort(rank).find(r => r.reviews <= slots * den);
  const leanest = fixed.sort((a, b) => a.reviews - b.reviews || rank(a, b))[0];
  const minimum = leanest ? Math.ceil(leanest.reviews / den) : null;
  const informed = curve.includes(null) ? null : Math.max(...curve);
  return {
    minimum,
    shortfall: minimum === null ? null : Math.max(0, minimum - slots),
    informed,
    extra: minimum === null ? null : minimum - informed,
    choice: display(choice),
    leanest: display(leanest),
    curve
  };
}

// Only the upper endpoint moves. Extending the interval can eliminate fixed
// policies but cannot add one, even if individual mixes get easier to review.
function reviewBoundary(rows, low, slots, wrong, falseCap) {
  const evaluate = high => forecast(rows, low, high, slots, wrong, falseCap);
  // Validate all inputs before computing endpoints, including for low = 839.
  const start = evaluate(low);
  if (!start.choice) {
    return {end: null, firstFail: low, policy: null,
            needed: start.minimum, shortfall: start.shortfall};
  }

  let end = low, policy = start.leanest;
  let upper = 840, failed = null; // Sentinel beyond the last possible mix.
  while (upper - end > 1) {
    const mid = Math.floor((end + upper) / 2);
    const result = evaluate(mid);
    if (result.choice) {
      end = mid;
      policy = result.leanest;
    } else {
      upper = mid;
      failed = result;
    }
  }
  return {end, firstFail: failed ? upper : null, policy,
          needed: failed?.minimum ?? null, shortfall: failed?.shortfall ?? null};
}
