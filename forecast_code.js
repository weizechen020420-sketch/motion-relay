// AI-assisted offline handoff. The two check digits catch typos, not forgery.
function encodeCase(values) {
  if (!Array.isArray(values) || values.length !== 6) {
    throw new TypeError("Expected six forecast values");
  }
  const fields = [];
  for (let i = 0; i < 6; i++) {
    const value = values[i];
    if (!Number.isInteger(value) || value < 0 || value > 839) {
      throw new RangeError("Use whole numbers from 0 to 839");
    }
    fields.push(value);
  }
  const [low, high, , , , mix] = fields;
  if (mix < low || mix > high) {
    throw new RangeError("The inspected mix must lie within the forecast");
  }
  const body = "MR1-" + fields.join("-");
  let remainder = 0;
  for (const char of body) {
    remainder = (remainder * 31 + char.charCodeAt(0)) % 97;
  }
  return body + "-" + String(remainder).padStart(2, "0");
}

function decodeCase(code) {
  if (typeof code !== "string" || !/^MR1(?:-[0-9]{1,3}){6}-[0-9]{2}$/.test(code)) {
    throw new TypeError("Invalid forecast code format");
  }
  const fields = code.split("-").slice(1, 7).map(Number);
  // Exact round trip also rejects noncanonical spellings such as 01.
  if (encodeCase(fields) !== code) {
    throw new RangeError("Forecast code mismatch");
  }
  return fields;
}

// Compare fixed-rule capacity before applying a handoff. Only the first five
// fields affect capacity. The sixth tracks the inspected position on the chart.
function compareCase(rows, localCode, incomingCode) {
  function summarize(values) {
    const {minimum, shortfall} = forecast(rows, ...values.slice(0, 5));
    return {values, minimum, shortfall};
  }

  const incoming = summarize(decodeCase(incomingCode));
  if (localCode === "") {
    return {local: null, incoming, held: null, changed: [], relaxed: []};
  }

  const local = summarize(decodeCase(localCode));
  const changed = [];
  incoming.values.forEach((value, i) => {
    if (value !== local.values[i]) changed.push(i);
  });
  // Keep the incoming workload and budget, but enforce both local error caps.
  const caps = [3, 4];
  const relaxed = caps.filter(i => incoming.values[i] > local.values[i]);
  const heldValues = incoming.values.slice();
  for (const i of caps) heldValues[i] = local.values[i];
  const held = summarize(heldValues);
  return {local, incoming, held, changed, relaxed};
}
