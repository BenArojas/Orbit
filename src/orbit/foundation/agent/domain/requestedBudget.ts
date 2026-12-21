const request = /\b(?:set|change|update|adjust|reduce|raise|lower|increase|pre-?fill)\s+(?:(?:my|the|this)\s+)?risk budget\s+(?:to|at|of)\s*\$?([0-9]{1,9}(?:\.[0-9]{1,2})?)(?=\s*(?:$|[.?!,](?:\s|$)|(?:please|without|in the draft)\b))/i;

export function requestedBudget(question: string) {
  if (/\b(?:not|never|instead|or|if|unless|example|hypothetical)\b|n['’]t\b|%/i.test(question)) return;
  const amount = question.match(request)?.[1];
  if (!amount || Number(amount) <= 0 || question.match(/\d+(?:\.\d+)?/g)?.length !== 1) return;
  return amount;
}
