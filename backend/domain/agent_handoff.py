import json

from domain.agent_controls import control_context

ACTION_GUIDANCE = (
    'The entire response must be a single JSON object, no surrounding prose or markdown. Return {"answer":"short explanation","action":null}. '
    'Replace null with one exact key from controls.actions when a next step helps. '
    'Choose based on the latest request, even when a different rule failed. '
    'For watchlists choose openWatchlists. For an alert at the verified level choose prepareAlert. '
    'For drafting a plan from the setup choose draftSetupPlan. '
    'Use null if no listed action fits. Never invent an action or include arguments. '
    'The app renders your choice below the answer. Do not name competing buttons or repeat the action. '
    'For requests to open or change something, answer directly in one sentence. Skip unrelated findings. '
    'A saved plan always has a risk budget. Its value stays private. Never call it missing or unspecified. '
    'Opening a plan prepares an editable draft. A requested budget is only proposed if shown on the button. '
    'Preparing an alert uses the verified level. Saving or creating requires separate confirmation. '
)


def review_answer(text, controls, snapshot):
    actions = control_context(controls, snapshot).get("actions", {})
    if not actions:
        return text, None
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        if "{" in text or text.lstrip().startswith(("[", "`")):
            return "I couldn't read the proposed step. Please ask again.", None
        return text, None
    if not isinstance(data, dict) or not isinstance(data.get("answer"), str) or not data["answer"].strip():
        return "I couldn't read the proposed step. Please ask again.", None
    choice = data.get("action")
    valid = isinstance(choice, str) and choice in actions and set(data) == {"action", "answer"}
    return data["answer"].strip(), choice if valid else None


def action_format(actions):
    return {"type": "json_schema", "json_schema": {
        "name": "orbit_handoff", "strict": True,
        "schema": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "answer": {"type": "string"},
                "action": {"type": ["string", "null"], "enum": [*actions, None]},
            },
            "required": ["answer", "action"],
        },
    }}
