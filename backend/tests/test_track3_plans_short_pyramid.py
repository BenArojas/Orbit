"""Track 3 tests: short-selling validation/packaging, tick 236 shortability, and request models."""
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from models.plan_engine import AdoptHoldingRequest, PartialTrimRequest, PlanDraft, TrailingStopRequest
from services.plan_packaging import package, sizing
from services.tws_shortable import classify_shortable_shares


def test_short_stock_draft_validation_and_packaging():
    draft = PlanDraft(
        conid=265598,
        instrument="stock",
        direction="short",
        entry=Decimal("100.00"),
        trigger=Decimal("100.50"),
        stop=Decimal("102.00"),
        targets=[Decimal("96.00"), Decimal("92.00")],
        risk_budget=Decimal("200.00"),
        horizon="swing",
    )
    size = sizing(draft, Decimal("0.01"))
    assert size["quantity"] == 100
    assert size["unit_risk"] == "2.00"

    legs = package(
        {"id": "p-short", "revision": 1, "draft": draft.model_dump(mode="json")},
        size,
        now=datetime(2026, 6, 15, 15, 0, tzinfo=timezone.utc),
    )
    entries = [l for l in legs if l["role"].endswith("_entry")]
    stops = [l for l in legs if l["role"].endswith("_stop")]
    targets = [l for l in legs if l["role"].endswith("_target")]
    assert len(entries) == 2
    assert all(l["action"] == "SELL" for l in entries)
    assert all(l["action"] == "BUY" for l in stops + targets)


def test_short_stock_rejects_stop_below_entry():
    with pytest.raises(ValidationError):
        PlanDraft(
            conid=265598,
            instrument="stock",
            direction="short",
            entry=Decimal("100.00"),
            stop=Decimal("98.00"),
            targets=[Decimal("95.00")],
            risk_budget=Decimal("100.00"),
        )


def test_classify_shortable_shares_tick_236():
    ok = classify_shortable_shares(50000, 100)
    assert ok["eligible"] is True
    assert ok["status"] == "shortable"

    htb = classify_shortable_shares(300, 100)
    assert htb["eligible"] is True
    assert htb["status"] == "hard_to_borrow"

    too_few = classify_shortable_shares(50, 100)
    assert too_few["eligible"] is False
    assert too_few["status"] == "unavailable"

    missing = classify_shortable_shares(None, 100)
    assert missing["eligible"] is False


def test_track3_live_request_models():
    req = TrailingStopRequest(order_type="TRAIL LIMIT", trail_percent=Decimal("2.5"), limit_offset=Decimal("0.10"))
    assert req.order_type == "TRAIL LIMIT"
    with pytest.raises(ValidationError):
        TrailingStopRequest(order_type="TRAIL", trail_amount=Decimal("1"), trail_percent=Decimal("2"))
    with pytest.raises(ValidationError):
        TrailingStopRequest(order_type="TRAIL LIMIT", trail_percent=Decimal("2"))

    trim = PartialTrimRequest(fraction="0.25")
    assert trim.fraction == "0.25"
    with pytest.raises(ValidationError):
        PartialTrimRequest(fraction="0.33")

    adopt = AdoptHoldingRequest(stop=Decimal("95.00"), targets=[Decimal("110.00")])
    assert adopt.horizon == "swing"
