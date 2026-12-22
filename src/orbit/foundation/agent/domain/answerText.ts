const findingLabels = new Map([
  ["quote_unknown", "quote unavailable"],
  ["quote_observed", "observed quote"],
  ["price_unknown", "price unavailable"],
  ["price_trigger", "price trigger"],
  ["planned_risk", "planned risk"],
  ["risk_budget", "risk budget"],
  ["stop_risk", "risk at the stop"],
  ["size_unverified", "unverified position size"],
  ["size_below_minimum", "position below the minimum size"],
  ["plan_mechanics", "plan details"],
  ["earnings_unknown", "earnings date unavailable"],
  ["earnings_near", "upcoming earnings"],
  ["scenario_branch", "scenario outcome"],
  ["rs_missing", "relative strength unavailable"],
  ["setup_rules_failed", "unmet setup rules"],
  ["setup_rules_missing", "missing setup rules"],
  ["setup_rules_passed", "met setup rules"],
  ["setup_market_context", "market conditions"],
  ["setup_scanner_filtered", "outside scanner filters"],
  ["scanner_filtered", "outside scanner filters"],
  ["chart_close_above_open", "bar closed above its open"],
  ["chart_close_at_open", "bar closed at its open"],
  ["chart_close_below_open", "bar closed below its open"],
  ["setup_chart_observation", "chart reading"],
  ["setup_price_distance", "distance from the setup level"],
  ["setup_evidence_changed", "updated setup data"],
  ["setup_evidence_missing", "missing setup data"],
  ["setup_evidence_unavailable", "setup data unavailable"],
]);

export function answerParts(text: string) {
  return text
    .replace(/\[([^\]\n]+)\]\([^()\n]*\)/g, "$1")
    .replace(/\b[a-z]+(?:_[a-z]+)+\b/g, word => findingLabels.get(word) ?? word)
    .split(/(\*\*[^*]+\*\*|\b__[^_]+__\b|`[^`]+`|(?<![\w*])\*[^*\s][^*]*\*(?![\w*])|\b_[^_\s][^_]*_\b)/g)
    .map((part, index) => {
      if (index % 2 === 0) return { text: part };
      if (part.startsWith("`")) return { text: part.slice(1, -1) };
      if (part.startsWith("**") || part.startsWith("__")) return { text: part.slice(2, -2), tag: "strong" as const };
      return { text: part.slice(1, -1), tag: "em" as const };
    });
}

export function answerBlocks(content: string) {
  const blocks: { tag: "p" | "ul" | "ol" | "strong"; lines: string[]; start?: number }[] = [];
  let separated = false;
  for (const line of content.split(/\r?\n/)) {
    const text = line.trim();
    if (!text) {
      separated = true;
      continue;
    }
    const marker = /^(?:([-*•])|(\d{1,4})[.)]|(#{1,6}))\s+/.exec(text);
    const tag = marker?.[1] ? "ul" : marker?.[2] ? "ol" : marker?.[3] ? "strong" : "p";
    const start = marker?.[2] ? Number(marker[2]) : undefined;
    const previous = blocks[blocks.length - 1];
    const body = text.slice(marker?.[0].length ?? 0);
    if (previous?.tag === tag && tag !== "strong" && !(tag === "p" && separated)
      && (start === undefined || start === (previous.start ?? 1) + previous.lines.length)) {
      previous.lines.push(body);
    } else {
      blocks.push({ tag, lines: [body], start });
    }
    separated = false;
  }
  return blocks;
}
