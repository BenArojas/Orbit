import argparse
import asyncio
import json
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from benchmarks.agent_phase2d import CANDIDATES, run_benchmark
from benchmarks.agent_phase2d_probe import probe
from services.agent_keychain import KeychainUnavailable


def main():
    parser = argparse.ArgumentParser(description="Offline by default. Preview a synthetic route before any paid probe.",
                                     allow_abbrev=False)
    parser.add_argument("--route", choices=dict(CANDIDATES), help="Preview unique synthetic requests, without Keychain access.")
    parser.add_argument("--limit", type=int, help="Maximum requests for this invocation.")
    parser.add_argument("--paid", action="store_true", help="Only after owner approval and route, pricing and retention checks.")
    parser.add_argument("--approved-plan", help="Exact plan_id from the approved preview.")
    parser.add_argument("--budget-usd", help="Approved token spend ceiling for this invocation.")
    args = parser.parse_args()
    if args.paid:
        if not all((args.route, args.limit, args.approved_plan, args.budget_usd)):
            parser.error("Paid probes require --route, --limit, --approved-plan and --budget-usd.")
    elif args.approved_plan is not None or args.budget_usd is not None or (args.limit is not None and not args.route):
        parser.error("Preview accepts only --route and optionally --limit.")
    try:
        if args.route:
            budget = Decimal(args.budget_usd) if args.paid else None
            result = asyncio.run(probe(args.route, args.limit, approved_id=args.approved_plan, budget=budget))
        else:
            result = asyncio.run(run_benchmark())
    except (InvalidOperation, ValueError, KeychainUnavailable):
        parser.error("Benchmark stopped. Check reviewed scope, budget, synthetic inputs and key availability.")
    print(json.dumps(result, indent=2, default=str, allow_nan=False))
    return 0 if result.get("offline_regressions_passed", result.get("completed", result.get("mode") == "preview")) else 1


if __name__ == "__main__":
    raise SystemExit(main())
