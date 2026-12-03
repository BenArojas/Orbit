"""Selected TWS account scope and trading identity verification."""
from services.tws_field_values import PAPER_ACCOUNT_PATTERN


def verify_trading_identity(adapter) -> str:
    """Verify active paper or live single-account identity on real adapters and test fixtures."""
    check = getattr(adapter, "assert_trading_identity", None)
    return check() if callable(check) else adapter.assert_paper_identity()


async def selected_account_scope(data):
    selected = data.state.selected_account
    if not selected:
        return None
    accounts = await data.brokerage_accounts()
    row = next((row for row in accounts if (row.get("accountId") or row.get("id")) == selected), None)
    if row is None:
        return None
    paper = row.get("isPaper", bool(PAPER_ACCOUNT_PATTERN.fullmatch(selected))) is True
    return {"account_id": selected, "account_mode": "paper" if paper else "live"}
