from collections.abc import Mapping
from decimal import Decimal, InvalidOperation, localcontext
from fractions import Fraction
from math import ceil


_USAGE_KEYS = {
    "openai": ("input_tokens", "output_tokens"),
    "openrouter": ("prompt_tokens", "completion_tokens"),
    "vercel": ("prompt_tokens", "completion_tokens"),
}


def _number(value: object) -> Fraction:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise ValueError("expected a finite nonnegative number")
    try:
        decimal = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("expected a finite nonnegative number") from exc
    if not decimal.is_finite() or decimal < 0:
        raise ValueError("expected a finite nonnegative number")
    return Fraction(decimal)


def _count(value: object) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("expected a nonnegative integer")
    return value


def _usage_counts(usage: object, provider: str | None) -> tuple[int, int]:
    if not isinstance(usage, Mapping):
        raise ValueError("expected usage mapping")
    if provider is None:
        responses = any(key in usage for key in _USAGE_KEYS["openai"])
        chat = any(key in usage for key in _USAGE_KEYS["openrouter"])
        if responses == chat:
            raise ValueError("missing or ambiguous usage format")
        provider = "openai" if responses else "openrouter"
    if not isinstance(provider, str) or provider not in _USAGE_KEYS:
        raise ValueError("unknown usage provider")
    input_key, output_key = _USAGE_KEYS[provider]
    return _count(usage.get(input_key)), _count(usage.get(output_key))


def _decimal(value: Fraction) -> Decimal:
    with localcontext() as context:
        context.prec = len(str(abs(value.numerator))) + len(str(value.denominator)) * 4
        return Decimal(value.numerator) / Decimal(value.denominator)


class UsageMeter:
    def __init__(
        self,
        *,
        budget_usd: object,
        input_usd_per_million: object,
        output_usd_per_million: object,
        max_requests: int,
        max_input_tokens: int,
        max_output_tokens: int,
    ) -> None:
        self._budget = _number(budget_usd)
        self._input_price = _number(input_usd_per_million) / 1_000_000
        self._output_price = _number(output_usd_per_million) / 1_000_000
        self._max_requests = _count(max_requests)
        self._max_input = _count(max_input_tokens)
        self._max_output = _count(max_output_tokens)
        self._worst_case = self._price(self._max_input, self._max_output)
        self._pending = False
        self._requests = self._input_tokens = self._output_tokens = 0
        self._billed_responses = 0
        self._estimated = self._billed = self._guarded = Fraction(0)
        self._latencies: list[Fraction] = []
        self.stop_reason: str | None = None

    def _price(self, input_tokens: int, output_tokens: int) -> Fraction:
        return input_tokens * self._input_price + output_tokens * self._output_price

    def _stop(self, reason: str) -> bool:
        self.stop_reason = reason
        return False

    def reserve(self) -> bool:
        if self.stop_reason is not None:
            return False
        if self._pending:
            raise RuntimeError("a request already has a reservation")
        if self._requests >= self._max_requests:
            return self._stop("request_limit")
        if self._guarded + self._worst_case > self._budget:
            return self._stop("budget_limit")
        self._pending = True
        self._requests += 1
        return True

    def record(
        self,
        usage: object,
        *,
        latency_ms: object,
        billed_usd: object = None,
        provider: str | None = None,
    ) -> bool:
        if self.stop_reason is not None or not self._pending:
            raise RuntimeError("there is no open reservation")
        try:
            input_tokens, output_tokens = _usage_counts(usage, provider)
        except ValueError:
            return self._stop("invalid_usage")
        try:
            billed = None if billed_usd is None else _number(billed_usd)
        except ValueError:
            return self._stop("invalid_charge")
        try:
            latency = _number(latency_ms)
        except ValueError:
            return self._stop("invalid_latency")
        estimated = self._price(input_tokens, output_tokens)
        guarded = max(estimated, billed) if billed is not None else estimated
        self._pending = False
        self._input_tokens += input_tokens
        self._output_tokens += output_tokens
        self._estimated += estimated
        self._guarded += guarded
        self._latencies.append(latency)
        if billed is not None:
            self._billed += billed
            self._billed_responses += 1
        if input_tokens > self._max_input or output_tokens > self._max_output:
            return self._stop("usage_limit")
        if guarded > self._worst_case:
            return self._stop("charge_limit")
        return True

    def summary(self) -> dict[str, str | int | Decimal | None]:
        latencies = sorted(self._latencies)
        count = len(latencies)
        return {
            "stop_reason": self.stop_reason,
            "requests": self._requests,
            "responses": count,
            "billed_responses": self._billed_responses,
            "input_tokens": self._input_tokens,
            "output_tokens": self._output_tokens,
            "estimated_usd": _decimal(self._estimated),
            "billed_usd": _decimal(self._billed) if self._billed_responses else None,
            "guarded_usd": _decimal(self._guarded + self._worst_case * self._pending),
            "p50_latency_ms": _decimal(latencies[ceil(Fraction(count, 2)) - 1]) if count else None,
            "p95_latency_ms": _decimal(latencies[ceil(Fraction(95 * count, 100)) - 1]) if count else None,
        }
