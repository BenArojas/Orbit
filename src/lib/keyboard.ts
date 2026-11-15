/** WebKit may report composition as ended before the confirming Enter keydown. */
export function isComposingKey(event: KeyboardEvent): boolean {
  return event.isComposing || event.keyCode === 229;
}
