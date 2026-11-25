"""Persist, deliver and expire alerts and local watchlist moves."""
import logging
import sqlite3
import time

from exceptions import IBKRAuthError, IBKRConnectionError, IBKRRateLimitError, IBKRRequestError

log = logging.getLogger("parallax.scanner")


class ScannerAlertDelivery:
    async def _resolve_expire_days(self, rule: dict) -> int | None:
        """
        For IBKR-mirror hits, look up watchlist_config[ibkr_mirror_target]
        for an auto_expire_days override. Returns None when no override
        is configured (tag-only or "no expiry").

        Returns None when no watchlist_config row exists for the mirror target —
        caller treats this as "permanent until manual move." This is intentional:
        auto-expire is now exclusively a watchlist-level setting, no per-rule fallback.
        """
        target = rule.get("ibkr_mirror_target")
        if not target:
            return None
        try:
            cfg = await self.db.get_watchlist_config(target)
        except sqlite3.Error as exc:
            log.warning(
                "watchlist_config DB lookup failed for '%s': %s",
                target, exc,
            )
            return None
        if cfg is None:
            return None
        return cfg.get("auto_expire_days")

    async def _record_hit(
        self,
        rule: dict,
        target: dict,
        values: list[dict],
    ) -> bool:
        """
        Persist a trigger hit. Optionally mirrors to an IBKR watchlist when
        rule['ibkr_mirror_target'] is set. Returns True on a fresh insert,
        False on dedup.
        """
        today = time.strftime("%Y-%m-%d")
        timeframe = rule.get("timeframe", "1D")
        revision = int(rule.get("revision", 1))
        revision_tag = f":r{revision}" if revision > 1 else ""
        dedup_key = f"{rule['id']}{revision_tag}:{target['conid']}:{today}:{timeframe}"
        mirror = rule.get("ibkr_mirror_target")
        source = rule.get("watchlist_name") if mirror else None

        expires_at: str | None = None
        if mirror:
            expire_days = await self._resolve_expire_days(rule)
            if expire_days is not None and expire_days > 0:
                # +N days from now in UTC SQLite text format.
                from datetime import datetime, timedelta, timezone
                expires_at = (
                    datetime.now(timezone.utc) + timedelta(days=expire_days)
                ).strftime("%Y-%m-%d %H:%M:%S")

        hit_id = await self.db.record_trigger_hit(
            rule_id=rule["id"],
            conid=target["conid"],
            symbol=target.get("symbol", ""),
            dedup_key=dedup_key,
            condition_values=values,
            watchlist_name=rule.get("watchlist_name"),
            rule_revision=revision,
            source_watchlist=source,
            target_watchlist=mirror,
            expires_at=expires_at,
            repeat_on_transition=not bool(mirror),
        )
        if hit_id is None:
            log.debug("Rule %d/%s has no new alert (dedup)", rule["id"], target["conid"])
            return False

        log.info(
            "Trigger FIRED: rule_id=%d %s (%s)",
            rule["id"], target.get("symbol", ""), target["conid"],
        )

        if mirror and source:
            try:
                await self.ibkr.move_between_watchlists(
                    conid=int(target["conid"]),
                    source_name=source,
                    target_name=mirror,
                )
            except (IBKRAuthError, IBKRConnectionError, IBKRRateLimitError, IBKRRequestError) as exc:
                log.error(
                    "ibkr_mirror move failed for hit %s (rule %d, conid %d): %s — "
                    "hit recorded but stock not moved in IBKR",
                    hit_id, rule["id"], target["conid"],
                    exc.message,
                )

        await self._broadcast_trigger_alert(hit_id, rule, target, values)
        return True

    async def _broadcast_trigger_alert(
        self,
        hit_id: int,
        rule: dict,
        target: dict,
        values: list[dict],
    ) -> None:
        """Fire the on_trigger_fired callback used for WS push to the frontend."""
        if self.on_trigger_fired is None:
            return
        try:
            await self.on_trigger_fired(hit_id, rule, target, values)
        except Exception as exc:  # noqa: BLE001 — callback errors must never crash the scanner
            log.error("on_trigger_fired callback raised: %s", exc, exc_info=True)

    # ── Auto-expire return (Phase 6.8) ───────────────────────

    async def _return_expired_hits(self) -> None:
        """
        Find trigger hits whose expiry has passed and move their stock back
        to the original source watchlist (target → source). Runs once per
        heartbeat before evaluating due rules.
        """
        try:
            expired = await self.db.get_expired_hits()
        except sqlite3.Error as exc:
            log.error("get_expired_hits DB error: %s", exc)
            return

        for hit in expired:
            hit_id = hit.get("id")
            conid = hit.get("conid")
            source = hit.get("source_watchlist")
            target = hit.get("target_watchlist")
            if hit_id is None or conid is None or not source or not target:
                log.warning("Expired hit %s missing fields — skipping", hit_id)
                continue

            try:
                await self.ibkr.move_between_watchlists(
                    conid=int(conid),
                    source_name=target,   # reverse: move BACK from target
                    target_name=source,   # to the original source watchlist
                )
            except IBKRRequestError as exc:
                if exc.status_code == 404:
                    log.warning(
                        "Auto-expire: watchlist not found for hit %s (%s → %s) — "
                        "marking moved_back to stop retrying",
                        hit_id, target, source,
                    )
                else:
                    log.error(
                        "Auto-expire move failed for hit %s (conid %s, %s → %s): %s — "
                        "will retry next tick",
                        hit_id, conid, target, source, exc.detail,
                    )
                    continue
            except (IBKRAuthError, IBKRConnectionError) as exc:
                log.warning(
                    "Auto-expire: IBKR unavailable (%s) — aborting expire pass this tick",
                    exc.message,
                )
                return
            except IBKRRateLimitError:
                log.warning("Auto-expire: rate limited — aborting expire pass this tick")
                return

            try:
                await self.db.mark_moved_back(int(hit_id))
            except sqlite3.Error as exc:
                log.error(
                    "mark_moved_back DB error for hit %s after successful IBKR move: %s",
                    hit_id, exc,
                )
