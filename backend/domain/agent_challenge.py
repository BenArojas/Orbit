"""Pure domain logic for Phase 2B challenge options, categorical packets, and choice verification."""
from __future__ import annotations

from dataclasses import dataclass

from domain.agent_comparison import build_facts, build_limitations
from models.agent_challenge import (
    CHALLENGE_SCHEMA_VERSION,
    ChallengeOption,
    ModelChoice,
    OptionId,
    ReviewPacket,
    ReviewPacketOption,
    VerifiedFinding,
)
from models.agent_comparison import (
    CandidateAlias,
    ComparisonFact,
    ComparisonLimitation,
    ComparisonReadyResult,
)

_OPTION_IDS: tuple[OptionId, ...] = ("O1", "O2", "O3", "O4")
_PEER_ALIASES: tuple[CandidateAlias, ...] = ("B", "C")


class InvalidChoiceError(ValueError):
    """Raised when the model returns an option ID not offered or structurally invalid."""


class ChoiceChangedError(ValueError):
    """Raised when revalidated evidence no longer supports the exact offered option."""


@dataclass(frozen=True)
class PacketBuildContext:
    """Explicit permissions and local ready result for outbound packet assembly."""

    ready: ComparisonReadyResult
    include_playbook: bool = False
    include_posture: bool = False


def _verified_aliases(ready: ComparisonReadyResult) -> tuple[CandidateAlias, ...]:
    aliases = tuple(c.alias for c in ready.snapshot.candidates)
    if not aliases or aliases[0] != "A":
        return ()
    playbook_id = ready.snapshot.scope.playbook_id
    if any(c.verified_playbook.playbook_id != playbook_id for c in ready.snapshot.candidates):
        return ()
    fact_ids = {f.fact_id for f in ready.facts}
    if any(f"playbook_verified:{alias}" not in fact_ids for alias in aliases):
        return ()
    return aliases


def _peer_options(peer: CandidateAlias, fact_ids: set[str]) -> list[dict]:
    items: list[dict] = []
    sec_id = f"sector_excess_greater:{peer}:A"
    rs_id = f"rs_greater:{peer}:A"
    if sec_id in fact_ids:
        cp = f"rs_greater:A:{peer}" if f"rs_greater:A:{peer}" in fact_ids else None
        items.append({
            "objection_code": "peer_sector_stronger",
            "peer_alias": peer,
            "supporting_fact_ids": (sec_id,),
            "counterpoint_fact_id": cp,
            "recheck_code": "recheck_next_completed_sector_session",
        })
    if rs_id in fact_ids:
        cp = f"sector_excess_greater:A:{peer}" if f"sector_excess_greater:A:{peer}" in fact_ids else None
        items.append({
            "objection_code": "peer_rs_stronger",
            "peer_alias": peer,
            "supporting_fact_ids": (rs_id,),
            "counterpoint_fact_id": cp,
            "recheck_code": "recheck_next_published_rs_update",
        })
    return items


def build_options(ready: ComparisonReadyResult) -> tuple[ChallengeOption, ...]:
    """Derive deterministic permitted objections (O1-O4) solely from peer-over-A verified facts."""
    aliases = _verified_aliases(ready)
    if len(aliases) < 2:
        return ()
    fact_ids = {f.fact_id for f in ready.facts}
    raw_items: list[dict] = []
    for peer in _PEER_ALIASES:
        if peer in aliases:
            raw_items.extend(_peer_options(peer, fact_ids))
    return tuple(
        ChallengeOption(option_id=oid, **item)
        for oid, item in zip(_OPTION_IDS, raw_items)
    )


def _wire_fact(fact: ComparisonFact, aliases: set[CandidateAlias]) -> ComparisonFact:
    if fact.subject not in aliases or (fact.peer is not None and fact.peer not in aliases):
        raise ValueError("Fact references unknown alias")
    expected_id = f"{fact.relation}:{fact.subject}" + (f":{fact.peer}" if fact.peer else "")
    if fact.fact_id != expected_id:
        raise ValueError("Malformed fact_id")
    return ComparisonFact(
        fact_id=expected_id,
        relation=fact.relation,
        subject=fact.subject,
        peer=fact.peer,
    )


def _wire_limitation(lim: ComparisonLimitation, aliases: set[CandidateAlias]) -> ComparisonLimitation:
    if lim.alias is not None and lim.alias not in aliases:
        raise ValueError("Limitation references unknown alias")
    return ComparisonLimitation(code=lim.code, alias=lim.alias)


def _wire_option(opt: ChallengeOption) -> ReviewPacketOption:
    cp_rel = None
    if opt.counterpoint_fact_id is not None:
        cp_rel = "rs_greater" if opt.counterpoint_fact_id.startswith("rs_greater:") else "sector_excess_greater"
    return ReviewPacketOption(
        id=opt.option_id,
        objection=opt.objection_code,
        peer=opt.peer_alias,
        has_counterpoint=opt.counterpoint_fact_id is not None,
        counterpoint_relation=cp_rel,
        recheck=opt.recheck_code,
    )


def build_packet(
    options: tuple[ChallengeOption, ...],
    context: PacketBuildContext,
) -> ReviewPacket:
    """Reconstruct a minimal categorical ReviewPacket; never serializes local snapshots or source."""
    if not options or len(options) > 4:
        raise ValueError("ReviewPacket requires 1 to 4 permitted options")
    ready = context.ready
    if (ready.facts != build_facts(ready.snapshot)
            or ready.limitations != build_limitations(ready.snapshot)
            or options != build_options(ready)):
        raise ValueError("Comparison facts and options must match the verified snapshot")
    aliases = _verified_aliases(ready)
    alias_set = set(aliases)
    if len(aliases) < 2:
        raise ValueError("Ready result lacks verified aliases")
    wire_facts = tuple(_wire_fact(f, alias_set) for f in ready.facts)
    wire_lims = tuple(_wire_limitation(lim, alias_set) for lim in ready.limitations)
    wire_opts = tuple(_wire_option(opt) for opt in options)
    return ReviewPacket(
        schema_version=CHALLENGE_SCHEMA_VERSION,
        candidate_aliases=aliases,
        facts=wire_facts,
        limitations=wire_lims,
        options=wire_opts,
        playbook_id=ready.snapshot.scope.playbook_id if context.include_playbook else None,
        posture=ready.snapshot.scope.posture if context.include_posture else None,
    )


def validate_choice(
    choice: ModelChoice,
    options: tuple[ChallengeOption, ...],
    ready: ComparisonReadyResult,
) -> VerifiedFinding | None:
    """Verify the model's choice against both the offered menu and revalidated 2A facts."""
    if choice.choice == "abstain":
        return None
    offered = next((opt for opt in options if opt.option_id == choice.choice), None)
    if offered is None:
        raise InvalidChoiceError("Choice ID was not in the offered option menu")
    rebuilt = build_options(ready)
    current = next((opt for opt in rebuilt if opt.option_id == offered.option_id), None)
    if current is None or current != offered:
        raise ChoiceChangedError("Selected option is no longer identically supported after revalidation")
    return VerifiedFinding(
        objection_code=current.objection_code,
        selected_alias=current.selected_alias,
        peer_alias=current.peer_alias,
        supporting_fact_ids=current.supporting_fact_ids,
        counterpoint_fact_id=current.counterpoint_fact_id,
        recheck_code=current.recheck_code,
        limitations=ready.limitations,
    )
