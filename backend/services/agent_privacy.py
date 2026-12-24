"""Build outbound context from explicit allowlists, never a raw API response."""
import json

from pydantic import ValidationError

from domain.agent_controls import control_context
from models.agent_runtime import AgentSettings, StoredAgentSettings
from services.agent_market_context import peek_public_ticker_context
from services.agent_memory import behavioral_memory_preview, memory_preview
from services.agent_provider import ProviderUnavailable

SETTING_KEY = "orbit.agent.privacy"


async def load_settings(db):
    raw = await db.get_setting(SETTING_KEY)
    try:
        return StoredAgentSettings.load(raw) if raw else AgentSettings()
    except ValidationError:
        return AgentSettings()


async def save_settings(db, settings):
    previous = await load_settings(db)
    if settings.connection != previous.connection:
        settings = settings.model_copy(update={"share_positions": False})
    await db.set_setting(SETTING_KEY, StoredAgentSettings.encode(settings))
    return settings


def review_payload(kind, snapshot, question, controls=()):
    if kind in {"setup", "chart"}:
        from domain.agent_setup_review import REVIEW_CODES, REVIEW_FACTS
    else:
        from domain.agent_review import REVIEW_CODES, REVIEW_FACTS

    aliases = {}
    categories = []
    for finding in snapshot.findings:
        if finding.code not in REVIEW_CODES or not set(finding.facts).issubset(REVIEW_FACTS):
            return None
        item = {"code": finding.code, "severity": finding.severity, "facts": finding.facts}
        if finding.node_id:
            item["branch"] = aliases.setdefault(finding.node_id, chr(65 + len(aliases)))
        categories.append(item)
    if not categories:
        return None
    packet = {"view": kind, "findings": categories, "question": question}
    if controls and (ui := control_context(controls, snapshot)):
        packet["controls"] = ui
    return json.dumps(packet, separators=(",", ":"))


async def build_model_context(db, holdings, checkin=None, *, connection, workspace=None, controls=(), state=None):
    settings = await load_settings(db)
    context = {"controls": control_context(controls)} if controls else {}
    if workspace is not None:
        context["workspace"] = {"symbol": workspace.symbol}
        pub = peek_public_ticker_context(workspace.symbol, adapter=getattr(state, "tws_adapter", None)) if state else None
        if pub is not None:
            context["public_market"] = pub
    if settings.share_positions:
        positions = await holdings()
        if positions is not None and (await load_settings(db)).share_positions:
            context["positions"] = [
                {key: row[key] for key in ("symbol", "quantity", "unrealized_pnl", "realized_pnl")
                 if key in row}
                for row in positions[:50]
            ]
    memory_level = (await load_settings(db)).memory_level
    memory = await memory_preview(db, memory_level)
    behavioral = await behavioral_memory_preview(db, memory_level)
    latest = await load_settings(db)
    if latest.connection != connection:
        raise ProviderUnavailable
    if not latest.share_positions:
        context.pop("positions", None)
    if memory is not None and latest.memory_level >= 1:
        context["closed_trade_statistics"] = [stat.model_dump() for stat in memory]
    if behavioral is not None and latest.memory_level == 2:
        context["behavioral_guardrails"] = behavioral.model_dump()
    if checkin is not None:
        context["check_in"] = {"event": checkin.kind, "available_choices": checkin.choices}
    return json.dumps(context, default=str)
