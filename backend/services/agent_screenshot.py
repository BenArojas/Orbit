"""Transcribe evidence remotely; verify age, instrument, and price locally."""
import base64
import binascii
import re
from datetime import datetime, timezone
from decimal import Decimal

from pydantic import ValidationError

from exceptions import IBKRError
from models.agent_thesis import ScreenshotCheck, ScreenshotEvidence
from services.agent_keychain import KeychainUnavailable
from services.agent_privacy import load_settings
from services.agent_provider import ProviderUnavailable


def verify_screenshot(evidence, quote, symbol, *, now, tick):
    if evidence.symbol and evidence.symbol != symbol:
        return ScreenshotCheck(status="mismatch", message="The screenshot shows a different ticker.")
    if not all((evidence.symbol, evidence.candle_at, evidence.timeframe_minutes, evidence.price)):
        return ScreenshotCheck(status="unverified", message="Could not read the ticker, timestamp, timeframe, or price.")
    age = (now - evidence.candle_at).total_seconds()
    if age < 0:
        return ScreenshotCheck(status="unverified", message="The screenshot timestamp is in the future.")
    if age > evidence.timeframe_minutes * 60:
        return ScreenshotCheck(status="stale", message="The screenshot is older than one chart interval.", candle_at=evidence.candle_at)
    if not quote["entry_data_eligible"] or quote["market_data_type"] != "live":
        return ScreenshotCheck(status="unverified", message="A fresh live quote is required to verify the screenshot.")
    bid, ask = Decimal(str(quote["bid"])), Decimal(str(quote["ask"]))
    if not bid - tick <= evidence.price <= ask + tick:
        return ScreenshotCheck(status="mismatch", message="The chart price does not match the fresh bid and ask.")
    return ScreenshotCheck(status="fresh", message="The chart timestamp and price match a fresh live quote.", candle_at=evidence.candle_at)


async def inspect_screenshot(state, value):
    try:
        _validate_image(value)
    except (ValueError, binascii.Error):
        return ScreenshotCheck(status="unverified", message="Attach a valid PNG or JPEG under 3 MB.")
    try:
        connection = (await load_settings(state.db)).connection
        if value.connection is not None and value.connection != connection:
            return ScreenshotCheck(status="unavailable", message="The agent connection changed. Review it and send again.")
        if not connection.supports_images:
            return ScreenshotCheck(status="unavailable", message="The selected model is not enabled for screenshots.")
        key = await state.agent_keys[connection.provider].load()
        if not key or (await load_settings(state.db)).connection != connection:
            raise ProviderUnavailable
        evidence = await _transcribe(state.agent_provider, key, value, connection)
    except (ProviderUnavailable, KeychainUnavailable):
        return ScreenshotCheck(status="unavailable", message="Screenshot reading is unavailable. Continue with market data only.")
    except ValidationError:
        return ScreenshotCheck(status="unverified", message="The image did not provide readable chart evidence.")
    try:
        conid, meta = await state.agent_market.stock(value.symbol)
        quote = await state.agent_market.quote_for(conid, meta)
        return verify_screenshot(evidence, quote, value.symbol, now=datetime.now(timezone.utc),
                                 tick=Decimal(str(meta["min_tick"])))
    except (IBKRError, ValueError, KeyError):
        return ScreenshotCheck(status="unverified", message="Market data is unavailable for screenshot verification.")


def _validate_image(value):
    raw = base64.b64decode(value.image, validate=True)
    expected = b"\x89PNG\r\n\x1a\n" if value.mime == "image/png" else b"\xff\xd8\xff"
    if len(raw) > 3_000_000 or not raw.startswith(expected):
        raise ValueError


def _unwrap_json(text: str) -> str:
    stripped = text.strip()
    match = re.fullmatch(r"```(?:json)?\s*(\{.*\})\s*```", stripped, re.DOTALL)
    return match.group(1) if match else stripped


async def _transcribe(provider, key, value, connection):
    result = await provider.run("inspect", {"input": [{"role": "user", "content": [
        {"type": "input_image", "image_url": f"data:{value.mime};base64,{value.image}"},
    ]}]}, key=key, connection=connection)
    return ScreenshotEvidence.model_validate_json(_unwrap_json(result.text))
