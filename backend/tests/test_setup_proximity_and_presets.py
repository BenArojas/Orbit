"""Unit tests for Track 4 near-miss setup proximity and custom playbook presets."""
from __future__ import annotations

import pytest

from domain.setup_proximity import enrich_playbook_proximity
from models.plan_engine import PlaybookSettings
from services.db import DatabaseService


def test_enrich_playbook_proximity_detects_exact_one_rule_away():
    eval_near = {
        "id": "bo",
        "match": False,
        "rules": [
            {"rule": "market_posture", "value": "healthy", "required": ["healthy"], "pass": True, "coverage": "known"},
            {"rule": "above_sma_50", "value": 100.0, "required": 95.0, "pass": True, "coverage": "known"},
            {"rule": "close_above_base_high", "value": 99.0, "required": 100.0, "pass": False, "coverage": "known"},
        ],
    }
    enriched = enrich_playbook_proximity(eval_near)
    assert enriched["near_miss"] is True
    assert enriched["failed_rules"] == ["close_above_base_high"]
    assert enriched["proximity_pct"] == 1.0
    assert "1.0% away" in enriched["missing_summary"]

    eval_two_failed = {
        "id": "bo",
        "match": False,
        "rules": [
            {"rule": "above_sma_50", "value": 90.0, "required": 95.0, "pass": False, "coverage": "known"},
            {"rule": "close_above_base_high", "value": 90.0, "required": 100.0, "pass": False, "coverage": "known"},
        ],
    }
    assert enrich_playbook_proximity(eval_two_failed)["near_miss"] is False


@pytest.mark.asyncio
async def test_playbook_presets_crud_in_sqlite():
    db = DatabaseService(db_path=":memory:")
    await db.initialize()
    settings = PlaybookSettings().model_dump()
    settings["bo"]["vol"] = 2.0

    created = await db.create_playbook_preset(name="Strict Breakouts", description="2x vol", settings=settings)
    assert created["name"] == "Strict Breakouts"
    assert created["settings"]["bo"]["vol"] == 2.0

    listed = await db.list_playbook_presets()
    assert len(listed) == 1

    updated = await db.update_playbook_preset(created["id"], name="Strict BO v2")
    assert updated["name"] == "Strict BO v2"

    assert await db.delete_playbook_preset(created["id"]) is True
    assert await db.list_playbook_presets() == []
    await db.close()
