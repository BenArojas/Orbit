"""Authenticated Scenario Trees API (Primary Plan + Ready Sub-Plans)."""
from __future__ import annotations

import json
from contextlib import aclosing

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse

from deps import get_db, get_tws_adapter
from exceptions import IBKRError
from models.scenarios import ScenarioBranchCreate, ScenarioTreeCreate
from services.plan_engine import PlanEngine
from services.scenario_trees import ScenarioTreeService

router = APIRouter(prefix="/engine/scenarios", tags=["scenarios"])


def _service(db=Depends(get_db), adapter=Depends(get_tws_adapter)) -> ScenarioTreeService:
    return ScenarioTreeService(PlanEngine(db, adapter))


@router.post("")
async def create_scenario_tree(req: ScenarioTreeCreate, service: ScenarioTreeService = Depends(_service)):
    try:
        return await service.create(req)
    except KeyError as exc:
        raise HTTPException(404, detail={"message": str(exc)}) from None
    except ValueError as exc:
        raise HTTPException(422, detail={"message": str(exc)}) from None


@router.get("")
async def list_scenario_trees(service: ScenarioTreeService = Depends(_service)):
    return {"items": await service.list_trees()}


@router.get("/{tree_id}")
async def get_scenario_tree(tree_id: str, service: ScenarioTreeService = Depends(_service)):
    try:
        return await service.get_tree(tree_id)
    except KeyError:
        raise HTTPException(404, detail={"message": "Scenario tree not found"}) from None


@router.post("/{tree_id}/branches")
async def add_scenario_branch(
    tree_id: str,
    branch: ScenarioBranchCreate,
    service: ScenarioTreeService = Depends(_service),
):
    try:
        return await service.add_branch(tree_id, branch)
    except KeyError as exc:
        raise HTTPException(404, detail={"message": str(exc)}) from None
    except ValueError as exc:
        raise HTTPException(422, detail={"message": str(exc)}) from None


@router.delete("/{tree_id}")
async def delete_scenario_tree(tree_id: str, service: ScenarioTreeService = Depends(_service)):
    try:
        await service.delete_tree(tree_id)
        return {"deleted": True}
    except KeyError:
        raise HTTPException(404, detail={"message": "Scenario tree not found"}) from None


@router.get("/{tree_id}/status")
async def scenario_tree_status(tree_id: str, service: ScenarioTreeService = Depends(_service)):
    try:
        return await service.status(tree_id)
    except KeyError:
        raise HTTPException(404, detail={"message": "Scenario tree not found"}) from None
    except (IBKRError, RuntimeError, TimeoutError):
        raise HTTPException(503, detail={"message": "Live scenario quotes unavailable."}) from None


async def _scenario_lines(service: ScenarioTreeService, tree_id: str):
    try:
        async with aclosing(service.watch_stream(tree_id)) as updates:
            async for update in updates:
                yield json.dumps(jsonable_encoder(update), separators=(",", ":")) + "\n"
    except (KeyError, IBKRError, RuntimeError, TimeoutError, OSError):
        return


@router.get("/{tree_id}/watch-stream")
async def scenario_watch_stream(tree_id: str, service: ScenarioTreeService = Depends(_service)):
    try:
        await service.get_tree(tree_id)
    except KeyError:
        raise HTTPException(404, detail={"message": "Scenario tree not found"}) from None
    return StreamingResponse(
        _scenario_lines(service, tree_id),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store"},
    )
