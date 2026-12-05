"""
Background scanner service — periodic trigger evaluation (multi-condition edition).

Startup behaviour
-----------------
The scanner does NOT start immediately. It waits until IBKR is authenticated
(polling ibkr.state.authenticated every 5 s), then waits an additional 15 s
to let the session fully settle before making any market-data calls.

Per-rule scan intervals
-----------------------
Each trigger rule carries a scan_interval_seconds field. On every heartbeat
tick the scanner checks which rules are due (next-eval time has elapsed)
and evaluates only those.

Rule evaluation
---------------
A rule has 1+ conditions, evaluated against the latest bar of OHLCV data.
A rule fires only when EVERY condition passes. Each condition compares an
indicator value against a threshold using one of:
  above | below | crosses_above | crosses_below | fires

Scope: a rule either targets a single conid (per-stock) OR expands to the
members of an IBKR watchlist (watchlist-scoped). The scanner fans out
per-target inside `_evaluate_one`.

Indicator value semantics (what we feed into the bar dict):
  - rsi, atr, adx, obv          → raw indicator value
  - stoch                       → %K value (0–100)
  - macd                        → histogram (MACD_line − signal); threshold=0 → cross
  - ema_*                       → last_close − EMA value; threshold=0 → "price at EMA"
  - vwap                        → last_close − VWAP value; threshold=0 → "price at VWAP"
  - bbands                      → Bollinger %B = (close − lower) / (upper − lower)
  - volume                      → last volume / avg(previous 20 volumes)
  - news_candle                 → 1.0 if the chosen detection method fires for the bar

For crosses_above / crosses_below we also stash the previous-bar value under
`bar[f"{indicator}_prev"]`. If the series is too short the cross conditions
return False (insufficient history).
"""

import asyncio
import logging
import math
import sqlite3
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from constants.ibkr_history import TIMEFRAME_SPEC
from exceptions import IBKRAuthError, IBKRConnectionError, IBKRRateLimitError, IBKRRequestError
from models import CandleData
from services.db import DatabaseService
from services.scanner_alert_delivery import ScannerAlertDelivery
from domain.alert_conditions import _NEWS_CANDLE_LOOKBACK, _evaluate_news_candle_metric, _passes, _scalar_pair
from services.tws_data import TwsDataService
from services.indicators import IndicatorService
from services.tws_account_scope import selected_account_scope
from services.rs_leaders import _is_verified_us_stock
from services.setup_evidence import US_EXTENDED, US_RTH, evidence_is_current

log = logging.getLogger("parallax.scanner")

_indicator_svc = IndicatorService()

# Fixed heartbeat — the loop wakes up every 60 s and checks which rules are due.
_HEARTBEAT = 60  # seconds

# How long to wait after IBKR auth before making the first scan.
_POST_AUTH_DELAY = 15.0  # seconds

# How often to poll for IBKR auth while waiting.
_AUTH_POLL_INTERVAL = 5.0  # seconds

# Absolute minimum per-rule interval to avoid hammering IBKR.
_MIN_RULE_INTERVAL = 60  # seconds

# Default per-rule interval when both the rule field and global setting are absent.
_DEFAULT_INTERVAL = 300  # 5 minutes

# News candle detection — fixed 20-bar lookback for all averages.


# Indicators that are derived from raw OHLCV directly without IndicatorService.
_RAW_BAR_FIELDS = {"close", "open", "high", "low", "volume"}


class ScannerService(ScannerAlertDelivery):
    """
    Background trigger scanner — the heartbeat of the Parallax alert system.

    Lifecycle::

        scanner = ScannerService(ibkr, db)
        scanner.start()       # called in FastAPI lifespan startup
        ...
        await scanner.stop()  # called in FastAPI lifespan shutdown

    Callback::

        async def cb(hit_id: int, rule: dict, target: dict,
                     condition_values: list[dict]) -> None: ...
        scanner.on_trigger_fired = cb
    """

    def __init__(self, ibkr: TwsDataService, db: DatabaseService) -> None:
        self.ibkr = ibkr
        self.db = db
        self._task: asyncio.Task | None = None
        self._stop_event = asyncio.Event()
        self._global_interval: int = _DEFAULT_INTERVAL

        # rule_id → unix-time (time.time) when this rule next becomes due.
        # Missing key = always due.
        self._rule_state: dict[int, float] = {}

        self._last_run_at: str | None = None
        self._last_hit_count: int = 0
        self._ibkr_wait_started: bool = False

        # Optional async callback — set externally to avoid circular imports.
        # New signature: async (hit_id, rule, target, condition_values).
        self.on_trigger_fired: Callable[..., Awaitable[None]] | None = None
        self.stream_alerts: Any | None = None

    # ── Lifecycle ────────────────────────────────────────────

    def start(self) -> None:
        """Start the background task. Called once from FastAPI lifespan."""
        if self._task and not self._task.done():
            log.warning("Scanner already running — ignoring duplicate start()")
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._run_loop(), name="parallax-scanner")
        log.info("Background scanner started — waiting for IBKR authentication")

    async def stop(self) -> None:
        """Signal the loop to stop and wait for clean shutdown."""
        self._stop_event.set()
        if self._task and not self._task.done():
            try:
                await asyncio.wait_for(self._task, timeout=10.0)
            except asyncio.TimeoutError:
                self._task.cancel()
                log.warning("Scanner task did not stop cleanly — cancelled")
        log.info("Background scanner stopped")

    def status(self) -> dict[str, Any]:
        """Current scanner state — exposed via GET /triggers/scanner/status."""
        running = bool(self._task and not self._task.done())
        return {
            "running": running,
            "heartbeat_seconds": _HEARTBEAT,
            "default_interval_seconds": self._global_interval,
            "last_run_at": self._last_run_at,
            "last_hit_count": self._last_hit_count,
            "waiting_for_auth": self._ibkr_wait_started and not self.ibkr.state.authenticated,
            "stream_alerts": self.stream_alerts.status() if self.stream_alerts is not None else None,
        }

    # ── Main loop ────────────────────────────────────────────

    async def _run_loop(self) -> None:
        """
        Outer loop:
          1. Poll until IBKR is authenticated.
          2. Wait 15 s post-auth to let the session settle.
          3. Run a 60-second heartbeat loop, evaluating only "due" rules each tick.
        """
        self._ibkr_wait_started = True
        authenticated = await self._wait_for_ibkr_auth()
        if not authenticated:
            return

        log.info("Scanner: IBKR authenticated — first scan in %.0fs", _POST_AUTH_DELAY)

        try:
            await asyncio.wait_for(self._stop_event.wait(), timeout=_POST_AUTH_DELAY)
            return
        except asyncio.TimeoutError:
            pass

        while not self._stop_event.is_set():
            try:
                stored = await self.db.get_setting("scan_interval_seconds")
                if stored:
                    self._global_interval = max(_MIN_RULE_INTERVAL, int(stored))
            except (ValueError, TypeError):
                pass

            await self._return_expired_hits()
            await self._evaluate_due_rules()

            try:
                await asyncio.wait_for(
                    self._stop_event.wait(), timeout=float(_HEARTBEAT)
                )
                break
            except asyncio.TimeoutError:
                pass

    async def _wait_for_ibkr_auth(self) -> bool:
        """Poll ibkr.state.authenticated until live or stop() is called."""
        while not self._stop_event.is_set():
            if self.ibkr.state.authenticated:
                log.info("Scanner: IBKR session confirmed authenticated")
                return True
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(), timeout=_AUTH_POLL_INTERVAL
                )
                return False
            except asyncio.TimeoutError:
                pass
        return False

    # ── Evaluation entry point ───────────────────────────────

    def _resolve_interval(self, rule: dict) -> int:
        interval = rule.get("scan_interval_seconds")
        if interval is None:
            interval = self._global_interval
        return max(_MIN_RULE_INTERVAL, int(interval))

    async def _evaluate_due_rules(self) -> None:
        """Load enabled rules, evaluate those whose next-eval time has elapsed."""
        try:
            all_rules = await self.db.get_trigger_rules(enabled_only=True)
        except sqlite3.Error as exc:
            log.error("Scanner: DB error loading trigger rules: %s", exc)
            return

        now = time.time()
        stream_ids = self.stream_alerts.active_rule_ids() if self.stream_alerts is not None else set()
        due = [
            r for r in all_rules
            if r["id"] not in stream_ids and self._rule_state.get(r["id"], 0.0) <= now
        ]
        hit_count = 0
        for rule in due:
            try:
                hit_count += await self._evaluate_one(rule)
            except (IBKRAuthError, IBKRConnectionError) as exc:
                log.warning(
                    "IBKR unavailable during scan (%s) — aborting this tick", exc.message
                )
                # Don't bump next-due time so we retry promptly on the next tick.
                break
            except IBKRRateLimitError:
                log.warning("Rate limited evaluating rule %s — skipping", rule["id"])
            except IBKRRequestError as exc:
                log.warning(
                    "IBKR error for rule %s (%s) — skipping",
                    rule["id"], exc.message,
                )
            except (ValueError, TypeError, KeyError, IndexError) as exc:
                log.error("Data error evaluating rule %s: %s", rule["id"], exc)
            except sqlite3.Error as exc:
                log.error("DB error evaluating rule %s: %s", rule["id"], exc)
            except Exception:  # noqa: BLE001 — defensive: one bad rule must not kill loop
                log.exception("rule %s eval failed", rule["id"])
            finally:
                self._rule_state[rule["id"]] = now + self._resolve_interval(rule)

        self._last_run_at = datetime.now(timezone.utc).isoformat()
        self._last_hit_count = hit_count
        if due:
            log.info(
                "Scanner: tick complete — %d rule(s) evaluated, %d new hit(s)",
                len(due), hit_count,
            )
        await self._evaluate_due_setup_plans()

    async def _evaluate_due_setup_plans(self) -> None:
        """Evaluate only plans owned by the currently provider-selected account."""
        try:
            scope = await selected_account_scope(self.ibkr)
        except (IBKRAuthError, IBKRConnectionError, IBKRRateLimitError, IBKRRequestError) as exc:
            log.info("Setup plan scan has no current account scope: %s", exc.message)
            return
        if scope is None:
            return
        try:
            plans = await self.db.get_active_setup_plan_rules(
                scope["account_id"], scope["account_mode"]
            )
        except sqlite3.Error as exc:
            log.error("Scanner: DB error loading setup plans: %s", exc)
            return

        now = time.time()
        for plan in plans:
            rule = plan["rule"]
            if self._rule_state.get(rule["id"], 0.0) > now:
                continue
            try:
                await self._evaluate_setup_plan(plan, scope)
            except sqlite3.Error as exc:
                log.error("DB error evaluating setup plan %s: %s", plan["id"], exc)
            except Exception:  # noqa: BLE001 — isolate one tracked plan from the scanner loop
                log.exception("Setup plan %s evaluation failed", plan["id"])
            finally:
                self._rule_state[rule["id"]] = now + self._resolve_interval(rule)

    async def _evaluate_setup_plan(self, plan: dict, scope: dict[str, str]) -> None:
        rule = plan["rule"]
        invalidation_condition = rule.get("invalidation_condition")
        fetch_rule = {
            **rule,
            "conditions": [*rule["conditions"], *([invalidation_condition] if invalidation_condition else [])],
        }
        checked_at = datetime.now(timezone.utc).isoformat()
        evidence_at = None
        evidence_session_policy = None
        outcome = "failed"
        invalidation_outcome = "failed" if invalidation_condition else None
        values: list[dict] = []
        failure_code = None
        failure_message = None
        invalidation_failure_code = None
        invalidation_failure_message = None

        def append_values(result: dict, role: str) -> list[dict]:
            return [
                {
                    **value,
                    "condition_role": role,
                    "actual_value": (
                        value["actual_value"]
                        if math.isfinite(value["actual_value"])
                        else None
                    ),
                }
                for value in result["values"]
            ]

        def result_outcome(result: dict) -> str:
            if result["unavailable"]:
                return "unavailable"
            return "matched" if result["fires"] else "not_matched"

        try:
            bar, evidence_seconds = await self._fetch_evaluation_bar(
                plan["conid"], fetch_rule, include_evidence=True
            )
            if evidence_seconds is not None:
                evidence_at = datetime.fromtimestamp(
                    evidence_seconds, timezone.utc
                ).isoformat()
            definitions = await self.ibkr.security_definitions((plan["conid"],))
            verified_us = any(
                _is_verified_us_stock(definition, plan["conid"], plan["symbol"]) is True
                for definition in definitions
            )
            if verified_us:
                evidence_session_policy = US_RTH if getattr(self.ibkr, "regular_hours_only", False) is True else US_EXTENDED
            checked_at = datetime.now(timezone.utc).isoformat()
            current = verified_us and evidence_is_current(
                evidence_at, rule["timeframe"], datetime.fromisoformat(checked_at),
                outside_rth=evidence_session_policy != US_RTH,
            )
            if not current:
                outcome = "unavailable"
                failure_code = "stale_evidence" if verified_us and evidence_at else "evidence_unverifiable"
                failure_message = "Latest candle is stale or its US session freshness cannot be verified."
                if invalidation_condition:
                    invalidation_outcome = "unavailable"
                    invalidation_failure_code = failure_code
                    invalidation_failure_message = failure_message
            elif bar is None:
                outcome = "unavailable"
                failure_code = "insufficient_history"
                failure_message = "IBKR returned fewer than two candles for this timeframe."
                if invalidation_condition:
                    invalidation_outcome = "unavailable"
                    invalidation_failure_code = "insufficient_history"
                    invalidation_failure_message = failure_message
            else:
                try:
                    waiting_result = self._evaluate_conditions(rule, bar)
                    outcome = result_outcome(waiting_result)
                    values.extend(append_values(waiting_result, "waiting"))
                    if waiting_result["unavailable"]:
                        failure_code = "condition_data_unavailable"
                        failure_message = "Missing evidence for: " + ", ".join(waiting_result["unavailable"])
                except (ValueError, TypeError, KeyError, IndexError, ZeroDivisionError) as exc:
                    outcome = "failed"
                    failure_code = "invalid_market_data"
                    failure_message = str(exc)
                except Exception as exc:  # noqa: BLE001 — persist one group's evaluation failure
                    outcome = "failed"
                    failure_code = "evaluation_failed"
                    failure_message = str(exc)
                    log.exception("Waiting-condition check failed for setup plan %s", plan["id"])

                if invalidation_condition:
                    try:
                        invalidation_result = self._evaluate_conditions(
                            {"conditions": [invalidation_condition]}, bar
                        )
                        invalidation_outcome = result_outcome(invalidation_result)
                        values.extend(append_values(invalidation_result, "invalidation"))
                        if invalidation_result["unavailable"]:
                            invalidation_failure_code = "condition_data_unavailable"
                            invalidation_failure_message = "Missing evidence for: " + ", ".join(
                                invalidation_result["unavailable"]
                            )
                    except (ValueError, TypeError, KeyError, IndexError, ZeroDivisionError) as exc:
                        invalidation_outcome = "failed"
                        invalidation_failure_code = "invalid_market_data"
                        invalidation_failure_message = str(exc)
                    except Exception as exc:  # noqa: BLE001 — persist one group's evaluation failure
                        invalidation_outcome = "failed"
                        invalidation_failure_code = "evaluation_failed"
                        invalidation_failure_message = str(exc)
                        log.exception("Invalidation check failed for setup plan %s", plan["id"])
        except (IBKRAuthError, IBKRConnectionError, IBKRRateLimitError, IBKRRequestError) as exc:
            outcome = "unavailable"
            failure_code = type(exc).__name__
            failure_message = exc.message
            if invalidation_condition:
                invalidation_outcome = "unavailable"
                invalidation_failure_code = type(exc).__name__
                invalidation_failure_message = exc.message
        except (ValueError, TypeError, KeyError, IndexError, ZeroDivisionError) as exc:
            outcome = "failed"
            failure_code = "invalid_market_data"
            failure_message = str(exc)
            if invalidation_condition:
                invalidation_outcome = "failed"
                invalidation_failure_code = "invalid_market_data"
                invalidation_failure_message = str(exc)
        except Exception as exc:  # noqa: BLE001 — persist unexpected check failures per plan
            outcome = "failed"
            failure_code = "evaluation_failed"
            failure_message = str(exc)
            if invalidation_condition:
                invalidation_outcome = "failed"
                invalidation_failure_code = "evaluation_failed"
                invalidation_failure_message = str(exc)
            log.exception("Setup plan %s evaluation failed", plan["id"])

        try:
            current_scope = await selected_account_scope(self.ibkr)
        except (IBKRAuthError, IBKRConnectionError, IBKRRateLimitError, IBKRRequestError):
            return
        if current_scope != scope:
            return

        checked_at = datetime.now(timezone.utc).isoformat()
        if (outcome in {"matched", "not_matched"} or invalidation_outcome in {"matched", "not_matched"}) and not evidence_is_current(
            evidence_at, rule["timeframe"], datetime.fromisoformat(checked_at),
            outside_rth=evidence_session_policy != US_RTH,
        ):
            outcome = "unavailable"
            failure_code = "stale_evidence"
            failure_message = "Market evidence became stale before the check completed."
            if invalidation_condition:
                invalidation_outcome = "unavailable"
                invalidation_failure_code = failure_code
                invalidation_failure_message = failure_message

        await self.db.record_setup_plan_evaluation(
            plan_id=plan["id"],
            evidence_session_policy=evidence_session_policy,
            owner_account_id=scope["account_id"],
            account_mode=scope["account_mode"],
            plan_revision=plan["revision"],
            rule_id=rule["id"],
            rule_revision=rule["revision"],
            outcome=outcome,
            invalidation_outcome=invalidation_outcome,
            checked_at=checked_at,
            evidence_at=evidence_at,
            condition_values=values,
            failure_code=failure_code,
            failure_message=failure_message,
            invalidation_failure_code=invalidation_failure_code,
            invalidation_failure_message=invalidation_failure_message,
        )

    async def _evaluate_one(self, rule: dict) -> int:
        """
        Evaluate a single rule across its scope targets.
        Returns the count of new (non-deduped) hits recorded.
        """
        targets = await self._scope_targets(rule)
        if not targets:
            return 0

        new_hits = 0
        for tgt in targets:
            try:
                bar = await self._fetch_evaluation_bar(tgt["conid"], rule)
            except (IBKRAuthError, IBKRConnectionError, IBKRRateLimitError):
                # Propagate so the loop's per-rule handler decides what to do.
                raise
            except IBKRRequestError as exc:
                log.debug(
                    "fetch_evaluation_bar: IBKR error for conid %s rule %s: %s",
                    tgt["conid"], rule["id"], exc.message,
                )
                continue
            except (ValueError, TypeError, KeyError, IndexError) as exc:
                log.debug(
                    "fetch_evaluation_bar: data error for conid %s rule %s: %s",
                    tgt["conid"], rule["id"], exc,
                )
                continue

            if not bar:
                continue

            result = self._evaluate_conditions(rule, bar)
            if not result["fires"]:
                if not result["unavailable"] and not rule.get("ibkr_mirror_target"):
                    await self.db.clear_trigger_match(rule["id"], int(rule.get("revision", 1)), tgt["conid"])
                continue

            recorded = await self._record_hit(rule, tgt, result["values"])
            if recorded:
                new_hits += 1
        return new_hits

    # ── Scope expansion ──────────────────────────────────────

    async def _scope_targets(self, rule: dict) -> list[dict]:
        """
        Turn a rule into the list of {conid, symbol} targets to evaluate.

        Watchlist-scoped rules expand to current IBKR members.
        Per-stock rules become a single-element list with their own conid.
        """
        if rule.get("watchlist_name"):
            members = await self.ibkr.get_watchlist_members(rule["watchlist_name"])
            return [
                {"conid": m["conid"], "symbol": m.get("symbol", "")}
                for m in members
            ]
        if rule.get("conid"):
            return [{"conid": rule["conid"], "symbol": rule.get("symbol", "")}]
        return []

    # ── Condition evaluation ─────────────────────────────────

    def _evaluate_conditions(self, rule: dict, bar: dict) -> dict:
        """
        Evaluate every condition in a rule against the latest bar.
        Returns: {"fires": bool, "values": [...]}.
        Fires only when EVERY condition passes.
        """
        values: list[dict] = []
        unavailable: list[str] = []
        all_pass = True
        for cond in rule.get("conditions", []):
            ind = cond["indicator"]
            op = cond["condition"]
            thr = cond.get("threshold")
            actual = bar.get(ind)
            if actual is None or not math.isfinite(float(actual)):
                all_pass = False
                unavailable.append(ind)
                values.append({
                    "indicator": ind,
                    "condition": op,
                    "threshold": thr,
                    "actual_value": float("nan"),
                    "news_candle_method": cond.get("news_candle_method"),
                })
                continue
            previous = bar.get(f"{ind}_prev")
            if op in {"crosses_above", "crosses_below"} and (
                previous is None or not math.isfinite(float(previous))
            ):
                unavailable.append(f"{ind} previous value")
            passed = _passes(op, float(actual), thr, prev=previous)
            values.append({
                "indicator": ind,
                "condition": op,
                "threshold": thr,
                "actual_value": float(actual),
                "news_candle_method": cond.get("news_candle_method"),
            })
            if not passed:
                all_pass = False
        return {"fires": all_pass, "values": values, "unavailable": unavailable}

    # ── Bar assembly ─────────────────────────────────────────

    async def _fetch_evaluation_bar(
        self, conid: int, rule: dict, *, include_evidence: bool = False
    ) -> dict | tuple[dict | None, int | None] | None:
        """
        Fetch OHLCV + indicator values for `conid` and flatten the latest
        bar into a dict the condition evaluator can consume.

        Returned dict (when data is sufficient) has:
          - "open", "high", "low", "close" -> last-bar OHLC
          - "volume"                        -> last volume / 20-bar average
          - "<indicator>"            → scalar value at the last bar
          - "<indicator>_prev"       → scalar value at the previous bar
            (only set if a previous indicator value is available)

        Returns None when there are fewer than 2 candles available.
        """
        candles = await self._fetch_candles(conid, rule.get("timeframe", "1D"), fresh=include_evidence)
        evidence_time = candles[-1].time if candles else None
        if len(candles) < 2:
            log.debug(
                "Scanner: not enough bars for conid %d (got %d)",
                conid, len(candles),
            )
            return (None, evidence_time) if include_evidence else None

        last = candles[-1]
        last_close = float(last.close)
        last_volume = float(last.volume)

        bar: dict[str, float] = {
            "open": float(last.open),
            "high": float(last.high),
            "low": float(last.low),
            "close": last_close,
            # Previous-bar raw fields, used for crosses_above/below on OHLC fields
            "open_prev": float(candles[-2].open),
            "high_prev": float(candles[-2].high),
            "low_prev": float(candles[-2].low),
            "close_prev": float(candles[-2].close),
        }
        if len(candles) >= _NEWS_CANDLE_LOOKBACK + 1:
            window = candles[-_NEWS_CANDLE_LOOKBACK - 1:-1]
            avg_volume = sum(c.volume for c in window) / len(window)
            if avg_volume > 0:
                bar["volume"] = last_volume / avg_volume
        if len(candles) >= _NEWS_CANDLE_LOOKBACK + 2:
            prev_window = candles[-_NEWS_CANDLE_LOOKBACK - 2:-2]
            prev_avg_volume = sum(c.volume for c in prev_window) / len(prev_window)
            if prev_avg_volume > 0:
                bar["volume_prev"] = float(candles[-2].volume) / prev_avg_volume

        # Collect all indicators referenced by this rule's conditions.
        needed: set[str] = set()
        news_methods: set[str] = set()
        for cond in rule.get("conditions", []):
            ind = cond["indicator"]
            if ind == "news_candle":
                method = cond.get("news_candle_method")
                if method:
                    news_methods.add(method)
                continue
            if ind in _RAW_BAR_FIELDS:
                continue  # already populated from candles
            needed.add(ind)

        if needed:
            try:
                results, _ = _indicator_svc.compute(
                    candles=candles,
                    indicators=list(needed),
                )
            except (ValueError, KeyError, TypeError, ZeroDivisionError) as exc:
                log.debug(
                    "indicator compute failed for conid %s rule %s: %s",
                    conid, rule.get("id"), exc,
                )
                results = []
            by_name = {r.name: r for r in results}
            for ind in needed:
                curr, prev = _scalar_pair(ind, by_name.get(ind), last_close, last_volume, candles)
                if curr is not None:
                    bar[ind] = curr
                if prev is not None:
                    bar[f"{ind}_prev"] = prev

        if news_methods:
            # If multiple news_candle conditions on the same rule pick different
            # methods we evaluate all and AND them into a single boolean.
            # In practice rules only have one news_candle condition.
            for method in news_methods:
                val = _evaluate_news_candle_metric(method, candles)
                # The condition fires (>= 1.0) when the metric exceeds its threshold.
                # `_evaluate_conditions` then compares this against the rule
                # threshold using the operator on the condition (typically "above").
                if val is not None:
                    bar["news_candle"] = float(val)
                    break
            # If all methods returned None we leave news_candle absent so the
            # condition fails cleanly with actual_value=NaN.

        return (bar, evidence_time) if include_evidence else bar

    async def _fetch_candles(self, conid: int, timeframe: str = "1D", *, fresh: bool = False) -> list[CandleData]:
        """
        Fetch OHLCV history for trigger evaluation.

        Uses the same timeframe-to-history mapping as the Analysis chart.
        """
        spec = TIMEFRAME_SPEC[timeframe]
        history = self.ibkr.history_fresh if fresh else self.ibkr.history
        raw = await history(
            conid, period=spec.period, bar=spec.bar,
            outside_rth=getattr(self.ibkr, "regular_hours_only", False) is not True,
        )
        bars = raw.get("data", [])
        return [
            CandleData(
                time=bar["t"] // 1000,
                open=float(bar["o"]),
                high=float(bar["h"]),
                low=float(bar["l"]),
                close=float(bar["c"]),
                volume=float(bar.get("v", 0)),
            )
            for bar in bars
            if "t" in bar
        ]

    # ── Hit recording + IBKR mirror ──────────────────────────
