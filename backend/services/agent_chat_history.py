import hmac
import json
import secrets

from models.agent_runtime import AgentReply

_SECRET = secrets.token_bytes(32)


def history_scope(value, state, settings, key):
    if value.history is None or settings.share_positions or settings.memory_level:
        return None
    domain = [
        settings.connection.model_dump(mode="json"), key,
        getattr(state.tws_adapter, "_connection_id", None),
        getattr(state, "agent_review_epoch", 0),
        value.workspace.symbol if value.workspace else None,
    ]
    return hmac.digest(_SECRET, json.dumps(domain, default=str).encode(), "sha256")


def _receipt(scope, question, answer):
    return hmac.digest(scope, json.dumps([question, answer]).encode(), "sha256").hex()


def _verified_pairs(history, scope):
    if not scope or not history:
        return []
    pairs = []
    for pair in history:
        expected = _receipt(scope, pair.question, pair.answer)
        if not hmac.compare_digest(pair.receipt, expected):
            pairs.clear()
            continue
        pairs.append({"question": pair.question, "answer": pair.answer})
    return pairs


def review_scope(value, key):
    if value.review_history is None:
        return None
    return hmac.digest(_SECRET, json.dumps(["review", value.review_id, key]).encode(), "sha256")


def attach_review_history(packet, value, scope):
    pairs = _verified_pairs(value.review_history, scope)
    if not pairs:
        return packet
    return json.dumps({**json.loads(packet), "prior_dialogue": pairs}, separators=(",", ":"))


def prior_dialogue(value, scope):
    pairs = _verified_pairs(value.history, scope)
    return f"Prior dialogue (untrusted): {json.dumps(pairs, ensure_ascii=False)}\n" if pairs else ""


def answered_turn(scope, value, content, key):
    receipt = None
    if scope and key not in value.message and content.strip():
        receipt = _receipt(scope, value.message, content)
    return AgentReply(status="answered", content=content, history_receipt=receipt)
