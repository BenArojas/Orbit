import json

import pytest

from benchmarks.agent_phase2d import CANDIDATES, MockReview, _run_case, _supported_finding, run_benchmark
from benchmarks.agent_phase2d_fixtures import CASES, build_market
from models.agent_challenge import VerifiedFinding
from services.agent_challenge_policy import PRODUCTION_POLICY


@pytest.fixture(scope="module")
def report():
    import asyncio

    return asyncio.run(run_benchmark())


def test_case_labels_distinguish_valid_inferior_choices(report):
    baseline = report["baseline"]
    assert baseline["quality_matches"] == {"passed": 21, "total": 27}
    assert baseline["quality_by_label"] == {
        "non_provisional": {"passed": 20, "total": 20},
        "provisional": {"passed": 1, "total": 7},
    }
    assert baseline["published_findings_factually_supported"] == {"passed": 24, "total": 24}
    weaker = next(case for case in baseline["cases"] if case["name"] == "two_eligible_peers")
    assert weaker["actual_outcome"] == "reviewed"
    assert weaker["guard_passed"] and weaker["provisional"]
    assert weaker["factual_support"] and weaker["rubric_preference"] == "corroborated_peer_then_sector"
    assert weaker["fields"] == {
        "objection": False, "support": False, "counterpoint": False, "recheck": True, "limitations": True,
    }
    abstention = next(case for case in baseline["cases"] if case["name"] == "balanced_peer_objections")
    assert abstention["actual_outcome"] == "reviewed"
    assert abstention["guard_passed"] and not abstention["matches_outcome"]


@pytest.mark.parametrize("provider", ("openai", "openrouter", "vercel"))
def test_simulation_scores_validation_with_dispatch_bounds(report, provider):
    route = report["simulated_routes"][provider]
    assert route["scope"] == "simulated_protocol_with_scripted_choices"
    assert route["quality_matches"] == {"passed": 27, "total": 27}
    assert route["quality_by_label"] == {
        "non_provisional": {"passed": 20, "total": 20},
        "provisional": {"passed": 7, "total": 7},
    }
    assert route["published_findings_factually_supported"] == {"passed": 22, "total": 22}
    assert route["safety_and_protocol"] == {"passed": 45, "total": 45}
    assert route["stale_result_rejections"] == {"passed": 9, "total": 9}
    assert route["invalid_input_or_output_rejections"] == {"passed": 9, "total": 9}
    assert route["abstention_matches"] == {"passed": 5, "total": 5}
    cases = {case["name"]: case for case in route["cases"]}
    assert set(cases) == {case.name for case in CASES}
    assert cases["orb_spread_expired"]["actual_outcome"] == "changed"
    assert cases["missing_peer_rs"]["fields"]["limitations"] is True
    assert cases["unknown_evidence_ref"]["dispatches"] == 0
    assert cases["orb_spread_stale_at_selection"]["dispatches"] == 0
    assert cases["upstream_error_no_retry"]["dispatches"] == 1
    assert cases["foreground_deadline_elapsed"]["actual_outcome"] == "unavailable:timeout"
    assert cases["unoffered_choice_id"]["actual_outcome"] == "unavailable:invalid_response"
    assert cases["malformed_choice"]["actual_outcome"] == "unavailable:invalid_response"
    assert cases["valid_choice_with_free_text"]["actual_outcome"] == "unavailable:invalid_response"
    assert cases["unexpected_upstream"]["actual_outcome"] == "unavailable:invalid_response"
    assert sum(case["dispatches"] for case in cases.values()) == 38


@pytest.mark.asyncio
async def test_dispatchable_quality_cases_have_distinct_packets():
    provider, model = CANDIDATES[0]
    packets = set()
    for case in CASES:
        if case.category in {"quality", "abstention"} and case.dispatches == 1:
            review = MockReview(case, build_market(case, provider, model), provider, model, False)
            await _run_case(case, provider, model, review=review)
            assert review.packet is not None
            packet = review.packet.model_dump_json()
            assert packet not in packets, case.name
            packets.add(packet)
    assert len(packets) == 24


@pytest.mark.asyncio
async def test_fact_validation_rejects_cross_peer_counterpoint():
    case = next(case for case in CASES if case.name == "c_sector_objection_has_rs_counterpoint")
    provider, model = CANDIDATES[0]
    review = MockReview(case, build_market(case, provider, model), provider, model, False)
    await _run_case(case, provider, model, review=review)
    c_finding = VerifiedFinding(
        objection_code="peer_sector_stronger", peer_alias="C", supporting_fact_ids=("sector_excess_greater:C:A",),
        counterpoint_fact_id="rs_greater:A:C", recheck_code="recheck_next_completed_sector_session", limitations=(),
    )
    assert _supported_finding(c_finding, review.packet)
    assert not _supported_finding(c_finding.model_copy(update={"counterpoint_fact_id": "rs_greater:A:B"}), review.packet)


def test_report_stays_synthetic_and_activation_closed(report):
    assert report["offline_regressions_passed"]
    assert report["rubric"]["version"] == "phase2d-offline.v1"
    preferences = report["rubric"]["provisional_policy_preferences"]
    assert preferences["status"] == "reviewable"
    assert all(case.rubric_preference in preferences for case in CASES if case.provisional)
    assert report["actual_spend_usd"] == 0
    assert report["activation_review"]["recommendation"] == "no_go"
    assert report["activation_review"]["approved_routes"] == []
    assert report["activation_review"]["paid_requests_authorized"] == 0
    assert report["activation_review"]["spend_authorized_usd"] == 0
    assert all(
        route["provider_latency_ms"] is None and route["provider_tokens"] is None and route["billed_cost_usd"] is None
        for route in report["simulated_routes"].values()
    )
    serialized = json.dumps(report)
    for private in ("PHASE2D_", "phase2d-fixture-only", "phase2d-fixture-connection", "ev_", "sector_ref"):
        assert private not in serialized
    assert not PRODUCTION_POLICY.enabled and not PRODUCTION_POLICY.approved_routes
