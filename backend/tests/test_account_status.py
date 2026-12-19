from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException

from routers.product_data import account_status


@pytest.mark.asyncio
async def test_account_status_only_exposes_observation_metadata():
    adapter = Mock()
    adapter.get_status.return_value = SimpleNamespace(connected=True, connection_id="one")
    adapter.entry_account_snapshot = AsyncMock(return_value={
        "received_at": "2026-12-08T16:22:00Z", "summary": {"BuyingPower": {"value": "50"}},
    })
    assert await account_status("one", adapter) == {
        "checked_at": "2026-12-08T16:22:00Z", "account_summary": {"freshness": "unknown"},
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("initial", ["one", "two"])
async def test_account_status_rejects_changed_connection(initial):
    adapter = Mock()
    adapter.get_status.side_effect = [SimpleNamespace(connected=True, connection_id=x) for x in (initial, "two")]
    adapter.entry_account_snapshot = AsyncMock(return_value={})
    with pytest.raises(HTTPException) as exc:
        await account_status("one", adapter)
    assert exc.value.status_code == 409
    assert adapter.entry_account_snapshot.await_count == int(initial == "one")
