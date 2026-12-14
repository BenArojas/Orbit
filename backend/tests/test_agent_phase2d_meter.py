from decimal import Decimal, localcontext

import pytest

from benchmarks.agent_phase2d_meter import UsageMeter


RESPONSES_USAGE = {"input_tokens": 10, "output_tokens": 5}
CHAT_USAGE = {"prompt_tokens": 10, "completion_tokens": 5}


def _meter(**overrides):
    config = {
        "budget_usd": "0.002",
        "input_usd_per_million": "2",
        "output_usd_per_million": "4",
        "max_requests": 10,
        "max_input_tokens": 100,
        "max_output_tokens": 100,
    }
    return UsageMeter(**(config | overrides))


def test_guards_worst_case_before_dispatch():
    meter = _meter(budget_usd="0.0006")
    assert meter.reserve()
    assert meter.summary()["guarded_usd"] == Decimal("0.0006")
    assert meter.record(RESPONSES_USAGE, latency_ms=100, provider="openai")
    assert not meter.reserve()
    assert meter.summary()["stop_reason"] == "budget_limit"
    assert meter.summary()["guarded_usd"] == Decimal("0.00004")


@pytest.mark.parametrize(
    ("usage", "options", "reason"),
    [
        (None, {}, "invalid_usage"),
        ({"input_tokens": True, "output_tokens": 0}, {}, "invalid_usage"),
        ({"input_tokens": 0, "output_tokens": -1}, {}, "invalid_usage"),
        ({"input_tokens": 0, "output_tokens": 0.0}, {}, "invalid_usage"),
        (RESPONSES_USAGE, {"provider": "vercel"}, "invalid_usage"),
        (RESPONSES_USAGE | CHAT_USAGE, {}, "invalid_usage"),
        (CHAT_USAGE, {"billed_usd": "NaN"}, "invalid_charge"),
        (CHAT_USAGE, {"billed_usd": -1}, "invalid_charge"),
        (CHAT_USAGE, {"billed_usd": False}, "invalid_charge"),
        (CHAT_USAGE, {"latency_ms": float("inf")}, "invalid_latency"),
    ],
)
def test_invalid_record_retains_reserve_and_stops(usage, options, reason):
    meter = _meter()
    assert meter.reserve()
    assert not meter.record(usage, **({"latency_ms": 12} | options))
    assert not meter.reserve()
    summary = meter.summary()
    assert summary["stop_reason"] == reason
    assert summary["guarded_usd"] == Decimal("0.0006")
    assert summary["requests"] == 1
    assert summary["responses"] == 0


@pytest.mark.parametrize(
    ("usage", "charge", "reason", "guarded"),
    [
        ({"input_tokens": 101, "output_tokens": 5}, None, "usage_limit", "0.000222"),
        (CHAT_USAGE, "0.00061", "charge_limit", "0.00061"),
    ],
)
def test_valid_overlimit_record_is_visible_and_stops(usage, charge, reason, guarded):
    meter = _meter()
    assert meter.reserve()
    assert not meter.record(usage, latency_ms=5, billed_usd=charge)
    assert not meter.reserve()
    summary = meter.summary()
    assert summary["responses"] == 1
    assert summary["stop_reason"] == reason
    assert summary["guarded_usd"] == Decimal(guarded)


def test_separates_billed_and_estimated_totals_and_reports_nearest_rank():
    meter = _meter(max_requests=3)
    for provider, latency, charge in [
        ("openrouter", 200, None),
        ("vercel", 10, "0.00001"),
        ("openrouter", 100, "0.00007"),
    ]:
        assert meter.reserve()
        assert meter.record(CHAT_USAGE, latency_ms=latency, billed_usd=charge, provider=provider)
    assert not meter.reserve()
    assert meter.summary() == {
        "stop_reason": "request_limit",
        "requests": 3,
        "responses": 3,
        "billed_responses": 2,
        "input_tokens": 30,
        "output_tokens": 15,
        "estimated_usd": Decimal("0.00012"),
        "billed_usd": Decimal("0.00008"),
        "guarded_usd": Decimal("0.00015"),
        "p50_latency_ms": Decimal("100"),
        "p95_latency_ms": Decimal("200"),
    }


def test_reservation_is_required_and_can_only_be_recorded_once():
    meter = _meter()
    with pytest.raises(RuntimeError):
        meter.record(CHAT_USAGE, latency_ms=1)
    assert meter.reserve()
    with pytest.raises(RuntimeError):
        meter.reserve()
    assert meter.record(CHAT_USAGE, latency_ms=1)
    with pytest.raises(RuntimeError):
        meter.record(CHAT_USAGE, latency_ms=1)


def test_cost_arithmetic_ignores_ambient_decimal_precision():
    with localcontext() as context:
        context.prec = 2
        meter = _meter(input_usd_per_million="1.23456789")
        assert meter.reserve()
        assert meter.record(RESPONSES_USAGE, latency_ms=1)
        assert meter.summary()["estimated_usd"] == Decimal("0.0000323456789")


@pytest.mark.parametrize(
    "config",
    [
        {"budget_usd": "Infinity"},
        {"input_usd_per_million": float("nan")},
        {"output_usd_per_million": -2},
        {"max_requests": True},
        {"max_input_tokens": -1},
        {"max_output_tokens": "10"},
    ],
)
def test_invalid_config_fails_before_any_reservation(config):
    with pytest.raises(ValueError):
        _meter(**config)
