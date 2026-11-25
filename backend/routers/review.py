"""Trusted desktop journal API."""
from fastapi import APIRouter, Depends

from deps import get_db
from models.review import ReviewSnapshot
from services.review import build_review

router = APIRouter(prefix="/engine", tags=["review"])


@router.get("/review", response_model=ReviewSnapshot)
async def review(db=Depends(get_db)) -> ReviewSnapshot:
    return await build_review(db)
