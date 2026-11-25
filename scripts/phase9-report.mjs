export function summarizeMs(samples) {
  const sorted = samples.filter(Number.isFinite).sort((a, b) => a - b);
  if (!sorted.length) return { count: 0 };
  const percentile = (p) => sorted[Math.ceil(sorted.length * p) - 1];
  return { count: sorted.length, first: samples[0], p50: percentile(0.50),
    p95: percentile(0.95), max: sorted.at(-1) };
}

export function quoteReport(marks, offset) {
  const samples = [];
  const available = [];
  let gaps = 0;
  for (const [index, { detail, startTime }] of marks.entries()) {
    const prior = marks[index - 1]?.detail.sequence ?? detail.sequence;
    if (detail.sequence > prior) gaps += detail.sequence - prior - 1;
    samples.push(startTime + offset - detail.callbackMs);
    if (detail.available) available.push(samples.at(-1));
  }
  return { latency_ms: summarizeMs(samples), available_latency_ms: summarizeMs(available), sequence_gaps: gaps };
}

export function submitReport(rows, offset) {
  return {
    ui_to_sidecar_ms: summarizeMs(rows.map(({ mark, trace }) => trace.received_ms - (mark + offset))),
    sidecar_to_place_order_ms: summarizeMs(rows.map(({ trace }) => trace.to_place_ms)),
    sqlite_guards_and_other_local_ms: summarizeMs(rows.map(({ trace }) => trace.local_ms)),
    ibkr_read_union_ms: summarizeMs(rows.map(({ trace }) => trace.read_union_ms)),
    reads_ms: readReport(rows.map(({ trace }) => trace.read_ms)),
  };
}

export function readReport(reads) {
  return Object.fromEntries(["contract_metadata", "get_quote", "entry_account_snapshot"]
    .map((name) => [name, summarizeMs(reads.map((row) => row[name]))]));
}
