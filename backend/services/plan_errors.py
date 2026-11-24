"""Plan guardrail and interrupted-submission errors."""


class PlanBlockedError(ValueError):
    def __init__(self, blocks: list[str], preview: dict) -> None:
        super().__init__("Plan blocked by send-time guardrails")
        self.blocks = blocks
        self.preview = preview


class PlanSubmissionInterruptedError(RuntimeError):
    def __init__(self, message: str, *, order_state: dict) -> None:
        super().__init__(message)
        self.order_state = order_state
