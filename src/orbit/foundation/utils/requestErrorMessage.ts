export function requestErrorMessage(error: unknown, fallback: string): string {
  if (!(error instanceof Error) || !error.message) return fallback;
  if (/^(failed to fetch|fetch failed|load failed|networkerror|network request failed)\b/i.test(error.message)) {
    return "Orbit couldn’t reach its data service. Check the current status before trying again.";
  }
  return error.message;
}
