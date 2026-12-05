"""Pure structural stop-tightening and holding protection presets."""
from __future__ import annotations

from decimal import Decimal
from typing import Literal

from services.live_order_roles import qtick


def _fmt(value: Decimal, tick: Decimal) -> str:
    return f"{qtick(value, tick):.2f}"


def _tighten_eligible(
    candidate: Decimal,
    current_stop: Decimal | None,
    current_px: Decimal | None,
    direction: Literal["long", "short"],
) -> tuple[bool, str | None]:
    if current_stop is None:
        return False, "No active protective stop to tighten"
    if direction == "short":
        if candidate >= current_stop:
            return False, "Preset is not tighter than your current stop"
        if current_px is not None and candidate <= current_px:
            return False, "Preset is at or below current price"
        return True, None
    if candidate <= current_stop:
        return False, "Preset is not tighter than your current stop"
    if current_px is not None and candidate >= current_px:
        return False, "Preset is at or above current price"
    return True, None


def _preset_item(
    preset_id: str,
    label: str,
    pro_label: str,
    raw_price: Decimal | None,
    tick: Decimal,
    current_stop: Decimal | None,
    current_px: Decimal | None,
    direction: Literal["long", "short"],
) -> dict | None:
    if raw_price is None or raw_price <= 0:
        return None
    quantized = qtick(raw_price, tick)
    eligible, reason = _tighten_eligible(quantized, current_stop, current_px, direction)
    return {
        "id": preset_id,
        "label": label,
        "pro_label": pro_label,
        "price": f"{quantized:.2f}",
        "eligible": eligible,
        "reason": reason,
    }


def _r_target_price(
    avg_entry: Decimal | None,
    initial_stop: Decimal | None,
    r_mult: Decimal,
    direction: Literal["long", "short"],
) -> Decimal | None:
    if avg_entry is None or initial_stop is None:
        return None
    risk = abs(avg_entry - initial_stop)
    if risk <= 0:
        return None
    return avg_entry - risk * r_mult if direction == "short" else avg_entry + risk * r_mult


def compute_trade_stop_presets(
    *,
    direction: Literal["long", "short"],
    tick: Decimal,
    current_stop: Decimal | None,
    current_px: Decimal | None,
    avg_entry: Decimal | None,
    initial_stop: Decimal | None,
    prior_5m: Decimal | None = None,
    prior_15m: Decimal | None = None,
    prior_1d: Decimal | None = None,
    ema_9: Decimal | None = None,
    ema_21: Decimal | None = None,
    vwap: Decimal | None = None,
) -> list[dict]:
    """Build 1-click structural stop presets for an active Orbit stock trade."""
    side_word = "High" if direction == "short" else "Low"
    candidates = [
        ("prior_5m", f"Prior 5m {side_word}", f"Prior 5m Bar {side_word}", prior_5m),
        ("prior_15m", f"Prior 15m {side_word}", f"Prior 15m Bar {side_word}", prior_15m),
        ("prior_1d", f"Prior Day {side_word}", f"Prior 1d Bar {side_word}", prior_1d),
        ("ema_9", "9-bar trend line", "9 EMA", ema_9),
        ("ema_21", "21-bar trend line", "21 EMA", ema_21),
        ("vwap", "Session avg price", "VWAP", vwap),
        ("plus_0_5r", "Lock +0.5R profit", "+0.5R", _r_target_price(avg_entry, initial_stop, Decimal("0.5"), direction)),
        ("plus_1r", "Lock +1R profit", "+1R", _r_target_price(avg_entry, initial_stop, Decimal("1.0"), direction)),
    ]
    out: list[dict] = []
    for preset_id, label, pro_label, price in candidates:
        item = _preset_item(preset_id, label, pro_label, price, tick, current_stop, current_px, direction)
        if item is not None:
            out.append(item)
    return out


def compute_holding_protect_presets(
    *,
    market_price: Decimal | None,
    tick: Decimal = Decimal("0.01"),
    atr_14: Decimal | None = None,
    ema_21: Decimal | None = None,
    swing_low: Decimal | None = None,
) -> list[dict]:
    """Quick stop presets for unprotected external IBKR stock holdings."""
    if market_price is None or market_price <= 0:
        return []
    raw_items = [
        ("atr_1x", "-1 Normal Swing", "-1 ATR", (market_price - atr_14) if atr_14 and atr_14 > 0 else None),
        ("ema_21", "21-day trend", "21 EMA", ema_21),
        ("swing_low", "Recent Swing Low", "Swing Low", swing_low),
        ("pct_5", "-5% buffer", "-5%", market_price * Decimal("0.95")),
    ]
    presets: list[dict] = []
    for pid, label, pro_label, val in raw_items:
        if val is None or val <= 0 or val >= market_price:
            continue
        presets.append({
            "id": pid,
            "label": label,
            "pro_label": pro_label,
            "price": _fmt(val, tick),
            "eligible": True,
            "reason": None,
        })
    return presets
