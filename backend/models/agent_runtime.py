import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_serializer, model_validator

from models.agent_controls import ControlIds, validate_controls
from models.agent_inline_cards import AgentInlineCard, AgentStreamProgress
from models.agent_review import ReviewSelection, ReviewSnapshot

ProviderId = Literal["openai", "openrouter", "vercel"]
MemoryLevel = Literal[0, 1, 2]
DEFAULT_MODELS: dict[ProviderId, str] = {
    "openai": "gpt-6-luna", "openrouter": "openai/gpt-6-luna", "vercel": "openai/gpt-6-luna",
}
LEGACY_DEFAULT_MODELS: dict[ProviderId, str] = {
    "openai": "gpt-4.1-mini", "openrouter": "openai/gpt-4.1-mini", "vercel": "openai/gpt-4.1-mini",
}


ModelReadinessState = Literal["available", "retiring", "unavailable", "unknown"]
ProviderEndpoint = Literal["responses", "chat_completions"]
CapabilityTask = Literal["chat", "inspect", "critique", "debrief", "structured_review"]


class CatalogModel(BaseModel):
    id: str
    label: str
    compatibility: Literal["compatible", "incompatible", "unknown"]
    reason: str | None = None
    retirement_date: str | None = None


class ModelReadiness(BaseModel):
    effective_model: str
    state: ModelReadinessState
    retirement_date: str | None = None
    replacement_candidate: str | None = None


class CapabilityProfile(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    provider: ProviderId
    endpoint: ProviderEndpoint
    model: str
    task: CapabilityTask
    schema_version: str | None = None
    supports_text: bool = False
    supports_images: bool = False
    supports_tools: bool = False
    supports_strict_json: bool = False
    chat_completions_tools_require_reasoning_none: bool = False
    verified: bool = False


class AgentModelCatalog(BaseModel):
    provider: ProviderId
    items: list[CatalogModel]


class ProviderSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: ProviderId = "openai"
    model: str | None = Field(default=None, max_length=120, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:/-]*$")
    custom_images: bool = False
    custom_tools: bool = False

    @model_validator(mode="after")
    def check_model(self):
        if self.model is not None:
            parts = self.model.split("/")
            if self.provider == "openai" and len(parts) != 1:
                raise ValueError("Enter an OpenAI model ID without a provider prefix.")
            if self.provider != "openai" and (len(parts) != 2 or not all(parts) or self.model == "openrouter/auto"):
                raise ValueError("Enter a specific gateway model ID in publisher/model format.")
        return self

    @property
    def model_id(self):
        return self.model or DEFAULT_MODELS[self.provider]

    @property
    def supports_images(self):
        return self.model is None or self.model == LEGACY_DEFAULT_MODELS[self.provider] or self.custom_images

    @property
    def supports_tools(self):
        return self.model is None or self.model == LEGACY_DEFAULT_MODELS[self.provider] or self.custom_tools


class AgentSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    share_positions: bool = False
    memory_level: MemoryLevel = 1
    connection: ProviderSelection = Field(default_factory=ProviderSelection)


class StoredAgentSettings(AgentSettings):
    defaults_version: Literal[1, 2] = 1

    @classmethod
    def load(cls, raw: str) -> AgentSettings:
        stored = cls.model_validate_json(raw)
        connection = stored.connection
        if stored.defaults_version == 1 and connection.model is None:
            connection = connection.model_copy(update={"model": LEGACY_DEFAULT_MODELS[connection.provider]})
        return AgentSettings(connection=connection, memory_level=stored.memory_level, share_positions=stored.share_positions)

    @classmethod
    def encode(cls, settings: AgentSettings) -> str:
        return cls(**settings.model_dump(), defaults_version=2).model_dump_json()


class MemoryStat(BaseModel):
    playbook: str
    trades: int
    wins: int
    win_rate: str
    average_r: str


class PostureEdgeStat(BaseModel):
    playbook: str
    posture: Literal["healthy", "selective", "defensive", "unknown"]
    trades: int
    win_rate: str
    average_r: str


class SessionGuardrailStat(BaseModel):
    closed_today: int
    consecutive_losses_today: int
    net_realized_r_today: str | None = None
    opening_30m_average_r: str | None = None
    midday_average_r: str | None = None


class BehavioralMemoryPreview(BaseModel):
    posture_edges: list[PostureEdgeStat] = Field(default_factory=list)
    session_guardrails: SessionGuardrailStat


CredentialStatus = Literal["missing", "configured", "unavailable"]


class ModelPolicy(BaseModel):
    openai_retirements: dict[str, str]
    non_chat_prefixes: tuple[str, ...]


class AgentStatus(BaseModel):
    settings: AgentSettings
    credential: CredentialStatus
    credentials: dict[ProviderId, CredentialStatus]
    supports_images: bool
    supports_tools: bool
    memory: list[MemoryStat] | None
    behavioral_memory: BehavioralMemoryPreview | None = None
    cli_available: Literal[False] = False
    readiness: ModelReadiness | None = None
    model_policy: ModelPolicy | None = None

    @model_serializer(mode="wrap")
    def _serialize(self, nxt):
        payload = nxt(self)
        if self.behavioral_memory is None:
            payload.pop("behavioral_memory", None)
        return payload


class KeyInput(BaseModel):
    key: SecretStr = Field(min_length=8, max_length=512)


class ChatWorkspace(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(pattern=r"^[A-Z][A-Z0-9.]{0,9}$")

    @model_validator(mode="after")
    def exclude_accounts(self):
        if re.fullmatch(r"(?:D?[UF]|I)\d{5,}", self.symbol):
            raise ValueError("Expected a stock symbol")
        return self


class ChatPair(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=2800, pattern=r"\S")
    answer: str = Field(min_length=1, max_length=2800, pattern=r"\S")
    receipt: str = Field(pattern=r"^[0-9a-f]{64}$")


class AgentTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=4000, pattern=r"\S")
    checkin_id: str | None = Field(default=None, max_length=128)
    workspace: ChatWorkspace | None = None
    controls: ControlIds = Field(default_factory=list)
    history: list[ChatPair] | None = Field(default=None, max_length=6)
    review_history: list[ChatPair] | None = Field(default=None, max_length=6)
    connection: ProviderSelection | None = None
    selection: ReviewSelection | None = None
    review_id: str | None = Field(default=None, min_length=64, max_length=64, pattern=r"^[a-f0-9]+$")
    thread_id: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def review_scope(self):
        if self.controls:
            if self.connection is None or self.checkin_id is not None:
                raise ValueError("Controls require a workspace question and an explicit provider")
            validate_controls(self.controls, self.selection.kind if self.selection else None)
        if self.workspace or self.history is not None:
            if self.connection is None or self.checkin_id is not None or self.selection:
                raise ValueError("Workspace context requires a chat with an explicit provider")
        if self.review_history is not None and self.selection is None:
            raise ValueError("Review history requires a verified review")
        pairs = self.history or self.review_history or []
        if sum(len((pair.question + pair.answer).encode()) for pair in pairs) > 2800:
            raise ValueError("Chat history exceeds the text budget")
        if (self.selection is None) != (self.review_id is None):
            raise ValueError("Review selection and snapshot must match")
        if self.selection and (self.checkin_id is not None or self.connection is None):
            raise ValueError("Select one context and an explicit provider")
        return self


class AgentReply(BaseModel):
    action: str | None = None
    history_receipt: str | None = None
    review: ReviewSnapshot | None = None
    thread_id: str | None = None
    interrupt_id: str | None = None
    status: Literal["answered", "blocked", "unavailable", "awaiting_confirmation"]
    content: str


class AgentStreamChunk(BaseModel):
    type: Literal["delta", "progress", "card", "done", "error"]
    id: str | None = None
    delta: str | None = None
    progress: AgentStreamProgress | None = None
    card: AgentInlineCard | None = None
    reply: AgentReply | None = None
    message: str | None = None


Choice = Literal["keep_plan", "stop_to_entry", "exit_now", "cancel_remainder"]


class CheckIn(BaseModel):
    id: str
    plan_id: str
    symbol: str
    kind: Literal["fill", "target", "near_stop", "volume", "checkpoint"]
    use_live_fork: bool = False
    occurred_at: str
    expires_at: str
    choices: list[Choice]


class CheckInPage(BaseModel):
    items: list[CheckIn]


class CritiqueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: str | None = Field(default=None, min_length=1, max_length=64)
    scenario_tree_id: str | None = Field(default=None, min_length=1, max_length=64)
    selection: ReviewSelection | None = None
    connection: ProviderSelection | None = None

    @model_validator(mode="after")
    def check_target(self):
        if sum(map(bool, (self.plan_id, self.scenario_tree_id, self.selection))) != 1:
            raise ValueError("Provide either plan_id or scenario_tree_id")
        return self


class DebriefRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    include_ai: bool = True
    connection: ProviderSelection | None = None


class CoachingCheck(BaseModel):
    severity: Literal["info", "warn", "risk"]
    category: Literal["history", "earnings", "concentration", "discipline", "slippage", "unmatched", "overnight"]
    title: str
    detail: str


class CritiqueResponse(BaseModel):
    review: ReviewSnapshot | None = None
    status: Literal["answered", "local_only", "unavailable"]
    target_label: str
    content: str
    checks: list[CoachingCheck]
    shared_positions: bool
    used_memory: bool


class DebriefMetrics(BaseModel):
    session_date: str
    closed_trades: int
    open_trades: int
    net_realized_usd: str
    average_r: str | None
    avg_slippage_cents: str | None
    followed_plan_count: int
    deviated_count: int
    unmatched_count: int
    overnight_open_plans: int
    overnight_holdings_shared: int | None


class DebriefResponse(BaseModel):
    status: Literal["answered", "local_only", "unavailable"]
    metrics: DebriefMetrics
    content: str
    checks: list[CoachingCheck]
    shared_positions: bool
    used_memory: bool
