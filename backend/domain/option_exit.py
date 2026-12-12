from models.live_options import OptionExitScope


def exit_block(scope: OptionExitScope, conid: int, plan_id: str | None) -> str | None:
    if conid in scope.spread_contracts and plan_id not in scope.spread_plans:
        return scope.blocked_contracts[conid]
    if plan_id is not None and plan_id in scope.blocked_plans:
        return scope.blocked_plans[plan_id]
    if conid in scope.blocked_contracts:
        return scope.blocked_contracts[conid]
    if conid in scope.option_contracts:
        if scope.option_scope_reason:
            return scope.option_scope_reason
        if not scope.account:
            return "Verify the broker account before closing an option position."
        if plan_id is None and conid not in scope.verified_position_accounts:
            return "The option position could not be verified for this broker account."
        if plan_id is None and conid in scope.option_owners:
            return "This option belongs to an Orbit trade. Use its Orbit exit."
    return None
