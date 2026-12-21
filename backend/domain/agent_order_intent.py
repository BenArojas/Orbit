import re
import unicodedata

_VERBS = (
    "place", "submit", "arm", "cancel", "modify", "change", "adjust", "edit", "tighten", "widen",
    "move", "remove", "execute", "send", "buy", "sell", "flatten", "close", "exit", "liquidate",
)
_OBJECTS = (
    "it", "all", "order", "orders", "trade", "trades", "position", "positions", "plan", "plans",
    "stop", "stops", "target", "targets", "entry", "bracket", "share", "shares", "contract", "contracts",
)


def _terms(words: tuple[str, ...]) -> re.Pattern:
    options = "|".join(r"[\W_]*".join(word) for word in words)
    return re.compile(rf"(?<![^\W_])(?:{options})(?![^\W_])")


_ACTION = _terms(_VERBS)
_OBJECT = _terms(_OBJECTS)
_QUESTION = re.compile(r"\b(?:should|if|when|why)\s+i\s+$")
_SIZING = re.compile(
    r"\b(?:why|how) (?:does|would|can|will) (?:a |the |my |moving |widening |tightening )"
    r"(?:(?:the|my|a|wider|tighter|looser|widened|tightened|protective) ){0,2}stop(?: loss)? $"
)
_CHOICES = re.compile(r"\b(?:(?:choices|options) (?:are|include)|should i) compare (?:two |the |these )?setups (?:and|or) $")
_SIGNAL = re.compile(r"(?:^|[.?!]\s*)is (?:this|that|the) (?:plan |setup )?(?:a |an )?(?:signal|instruction|recommendation) to $")
_CLAUSE = re.compile(r"\b(?:if|whether|when|why|how)\b")


def _analytical(verb: str, before: str, after: str) -> bool:
    if _QUESTION.search(before):
        return True
    if verb == "close" and re.match(r"\s+(?:equals|is|was|above|below|at)\s+(?:(?:above|below|at)\s+)?\$?\d", after):
        return True
    if verb == "change" and _SIZING.search(before):
        return bool(re.match(r" (?:the |my )?(?:number of shares|share count|position siz(?:ing|e))\b", after))
    if verb == "edit" and _CHOICES.search(before):
        return bool(re.match(r" (?:a |the )?plan\s*[.?!]", after))
    if verb == "place" and _SIGNAL.search(before):
        return bool(re.match(r" an order(?: right now)?\s*\?", after))
    return False


def requests_order_action(message: str) -> bool:
    normalized = unicodedata.normalize("NFKC", message).casefold()
    text = " ".join("".join(ch for ch in normalized if unicodedata.category(ch) != "Cf").split())
    for action in _ACTION.finditer(text):
        after = text[action.end():]
        if _analytical(action.group(), text[:action.start()], after):
            continue
        target = _OBJECT.search(after)
        if not target:
            continue
        gap = after[:target.start()]
        if len(gap.split()) <= 5 and not _CLAUSE.search(gap):
            return True
    return False
