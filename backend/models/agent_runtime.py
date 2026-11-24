from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

ProviderId = Literal["openai", "openrouter", "vercel"]
DEFAULT_MODELS: dict[ProviderId, str] = {
    "openai": "gpt-4.1-mini", "openrouter": "openai/gpt-4.1-mini", "vercel": "openai/gpt-4.1-mini",
}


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
        return self.model_id == DEFAULT_MODELS[self.provider] or self.custom_images

    @property
    def supports_tools(self):
        return self.model_id == DEFAULT_MODELS[self.provider] or self.custom_tools


class AgentSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    share_positions: bool = False
    memory_level: Literal[0, 1] = 1
    connection: ProviderSelection = Field(default_factory=ProviderSelection)


class MemoryStat(BaseModel):
    playbook: str
    trades: int
    wins: int
    win_rate: str
    average_r: str


CredentialStatus = Literal["missing", "configured", "unavailable"]


class AgentStatus(BaseModel):
    settings: AgentSettings
    credential: CredentialStatus
    credentials: dict[ProviderId, CredentialStatus]
    supports_images: bool
    supports_tools: bool
    memory: list[MemoryStat] | None
    cli_available: Literal[False] = False


class KeyInput(BaseModel):
    key: SecretStr = Field(min_length=8, max_length=512)


class AgentTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=4000, pattern=r"\S")
    checkin_id: str | None = Field(default=None, max_length=128)
    connection: ProviderSelection | None = None


class AgentReply(BaseModel):
    status: Literal["answered", "blocked", "unavailable"]
    content: str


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
