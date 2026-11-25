"""Trusted desktop access to the single TWS paper connection."""
from fastapi import APIRouter, Depends

from deps import get_tws_adapter
from models.broker_connection import BrokerConnect, BrokerStatus

router = APIRouter(prefix="/broker", tags=["broker"])


@router.get("/status")
async def status(adapter=Depends(get_tws_adapter)) -> BrokerStatus:
    return adapter.get_status(await adapter.check_api_server())


@router.post("/connect")
async def connect(value: BrokerConnect, adapter=Depends(get_tws_adapter)) -> BrokerStatus:
    await adapter.connect("127.0.0.1", value.port, 1)
    return await status(adapter)


@router.post("/disconnect")
async def disconnect(adapter=Depends(get_tws_adapter)) -> BrokerStatus:
    await adapter.disconnect()
    return await status(adapter)
