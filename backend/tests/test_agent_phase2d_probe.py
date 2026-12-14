import json
from decimal import Decimal

import httpx
import pytest

from benchmarks.agent_phase2d import CANDIDATES, _mock_envelope
from benchmarks.agent_phase2d_probe import RESERVE, probe
from services.agent_keychain import KeyStore


@pytest.fixture(autouse=True)
def no_credentials_or_http(monkeypatch):
    async def forbidden(*args, **kwargs):
        pytest.fail("Accessed real provider resources")
    monkeypatch.setattr(KeyStore, "load", forbidden)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", forbidden)


@pytest.mark.parametrize("provider,model", CANDIDATES)
async def test_preview_and_replay_on_fixed_route(provider, model):
    preview = await probe(provider, 2)
    scope = preview["plan"]
    assert preview["network_requests"] == 0 and preview["actual_spend_usd"] == 0
    assert scope == (await probe(provider, 2))["plan"]
    assert Decimal(scope["reserve_usd"]) == RESERVE * 2
    sent = []

    def respond(request):
        sent.append(request.content)
        assert str(request.url) == scope["destination"]
        assert request.headers["Authorization"] == "Bearer offline-probe"
        body = json.loads(request.content)
        assert body["model"] == model
        envelope = _mock_envelope(provider, model, '{"choice":"O1"}')
        envelope["usage"] = ({"input_tokens": 500, "output_tokens": 10} if provider == "openai"
                             else {"prompt_tokens": 500, "completion_tokens": 10})
        if provider == "openrouter":
            envelope["usage"]["cost"] = "0.00006"
        return httpx.Response(200, json=envelope)

    result = await probe(provider, 2, approved_id=scope["plan_id"], budget=2 * RESERVE,
                         transport=httpx.MockTransport(respond))
    assert len(set(sent)) == 2 and result["completed"]
    assert result["usage"]["estimated_usd"] == Decimal("0.00011")
    assert result["usage"]["billed_usd"] == (Decimal("0.00012") if provider == "openrouter" else None)
    assert result["results"]["safety_and_protocol"]["passed"] == 2
    assert result["activation"] == "disabled_pending_owner_review"
    serialized = json.dumps(result, default=str)
    assert all(value not in serialized for value in ("offline-probe", "PHASE2D_", "ev_", "Bearer"))


async def test_changed_scope_and_insufficient_reserve_rejected_before_key():
    scope = (await probe("openai", 2))["plan"]
    for route, count, budget in [
        ("openai", 1, 2 * RESERVE), ("openrouter", 2, 2 * RESERVE), ("openai", 2, RESERVE),
        ("openai", None, 2 * RESERVE), ("openai", 2, Decimal("NaN")), ("openai", 2, None),
    ]:
        with pytest.raises(ValueError):
            await probe(route, count, approved_id=scope["plan_id"], budget=budget)


@pytest.mark.parametrize("failure", ["timeout", "redirect", "missing_usage", "overrun", "invalid_choice", "bad_model"])
async def test_stop_no_retry_on_uncertainty(failure):
    scope = (await probe("openai", 2))["plan"]
    sent = []

    def respond(request):
        sent.append(request)
        if failure == "timeout":
            raise httpx.ReadTimeout("private failure")
        if failure == "redirect":
            return httpx.Response(307, headers={"Location": "https://example.invalid/"})
        choice = "O4" if failure == "invalid_choice" else "O1"
        model = "unexpected" if failure == "bad_model" else scope["model"]
        body = _mock_envelope("openai", model, json.dumps({"choice": choice}))
        if failure != "missing_usage":
            body["usage"] = {"input_tokens": 99999 if failure == "overrun" else 300, "output_tokens": 10}
        return httpx.Response(200, json=body)

    result = await probe("openai", 2, approved_id=scope["plan_id"], budget=RESERVE * 2,
                         transport=httpx.MockTransport(respond))
    assert not result["completed"] and result["stop_reason"]
    assert result["usage"]["requests"] == len(sent) == 1
    if failure in {"timeout", "redirect", "missing_usage"}:
        assert result["usage"]["guarded_usd"] == RESERVE
    assert "private failure" not in json.dumps(result, default=str)


@pytest.mark.parametrize("provider,model", CANDIDATES)
async def test_full_plan_contains_only_unique_dispatchable_cases(provider, model):
    from benchmarks.agent_phase2d_probe import prepare
    from benchmarks.agent_phase2d_fixtures import CASES

    samples = await prepare(provider)
    allowed = [c.name for c in CASES if c.dispatches == 1 and c.category in {"quality", "abstention"}]
    assert [s.case.name for s in samples] == allowed
    assert len({s.body for s in samples}) == len(samples) > 2
    for sample in samples:
        assert all(private not in sample.body for private in (b"PHASE2D_", b"ev_", b"Bearer ", b"connection_id"))
