"""Orchestrates Themes board scoring, stock drill-downs, holds, and scoped IBKR bar refreshes."""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
from dataclasses import dataclass
from typing import Any

from constants.themes_catalog import BENCHMARK_SYMBOL, CURATED_THEMES, TOP_LEADER_RANK_CUTOFF
from domain.theme_clusters import detect_emerging_clusters
from domain.theme_scoring import (
    STOCK_RS_WINDOWS,
    THEME_RS_WINDOWS,
    avg_dollar_volume,
    bar_day,
    blended_excess_rs,
    build_equal_weight_basket,
    check_stage2,
    classify_stock_signal,
    classify_theme_alert,
    compute_extension_metrics,
    compute_weekly_streaks,
    detect_setup_tag,
    excess_return_pct,
    percentile_ranks,
    rs_line_new_high,
    theme_rank_score,
)
from models.themes import (
    CustomThemeCreateRequest,
    CustomThemeRecord,
    CustomThemeUpdateRequest,
    EmergingCluster,
    HeldStockSummary,
    StockSparkline,
    ThemeDetailResponse,
    ThemeHoldItem,
    ThemeHoldsResponse,
    ThemeMarketSummary,
    ThemesBoardResponse,
    ThemeStockRow,
    ThemeSummary,
    ThemeThresholds,
    TrimEventCreateRequest,
    TrimEventRecord,
)
from services.db import DatabaseService
from services.rs_leaders import RSLeadersService
from services.tws_data import TwsDataService
from services.tws_history_cache import last_completed_session_date

log = logging.getLogger("parallax.services.themes")


@dataclass(frozen=True)
class _ThemeSpec:
    id: str
    name: str
    benchmark_symbol: str | None
    source: str
    category: str
    constituents: tuple[str, ...]


class ThemesService:
    """Computes ranked market themes and leading stocks from locally cached daily bars."""

    def __init__(
        self,
        ibkr: TwsDataService,
        db: DatabaseService,
        rs_leaders: RSLeadersService | None = None,
    ) -> None:
        self.ibkr = ibkr
        self.db = db
        self.rs_leaders = rs_leaders
        self._refreshing = False
        self._refresh_lock = asyncio.Lock()

    async def get_board(self) -> ThemesBoardResponse:
        thresholds = ThemeThresholds(**(await self.db.get_theme_thresholds()))
        specs = await self._all_specs()
        spy_bars = await self._load_cached_bars(BENCHMARK_SYMBOL)
        theme_bars, breadth_map, coverage_map = await self._load_theme_series(specs)
        summaries = self._score_themes(specs, theme_bars, spy_bars, breadth_map, coverage_map, thresholds)
        clusters = self._emerging_clusters(specs, summaries)
        holds = await self._build_holds(summaries, specs, spy_bars, thresholds)
        actionable_holds = sum(1 for h in holds if h.action_signal in ("trim_strength", "theme_exit"))
        return ThemesBoardResponse(
            as_of_session=bar_day(spy_bars[-1]) if spy_bars else None,
            market_summary=self._market_summary(spy_bars, summaries),
            thresholds=thresholds,
            themes=summaries,
            emerging_clusters=clusters,
            actionable_hold_count=actionable_holds,
            refreshing=self._refreshing,
        )

    async def get_theme_detail(self, theme_id: str) -> ThemeDetailResponse | None:
        board = await self.get_board()
        summary = next((t for t in board.themes if t.id == theme_id), None)
        if summary is None:
            return None
        spec = next((s for s in await self._all_specs() if s.id == theme_id), None)
        if spec is None:
            return None
        spy_bars = await self._load_cached_bars(BENCHMARK_SYMBOL)
        stocks, missing = await self._score_constituents(spec, summary, spy_bars, board.thresholds)
        return ThemeDetailResponse(theme=summary, stocks=stocks, missing_symbols=missing)

    async def get_holds(self) -> ThemeHoldsResponse:
        board = await self.get_board()
        specs = await self._all_specs()
        spy_bars = await self._load_cached_bars(BENCHMARK_SYMBOL)
        items = await self._build_holds(board.themes, specs, spy_bars, board.thresholds)
        return ThemeHoldsResponse(items=items, thresholds=board.thresholds)

    async def refresh(self, *, theme_id: str | None = None) -> ThemesBoardResponse:
        async with self._refresh_lock:
            self._refreshing = True
            try:
                if self.ibkr.state.authenticated:
                    await self._refresh_bars(theme_id=theme_id)
            finally:
                self._refreshing = False
        return await self.get_board()

    async def create_custom_theme(self, body: CustomThemeCreateRequest) -> CustomThemeRecord:
        row = await self.db.create_custom_theme(body.name, body.symbols, body.benchmark_symbol)
        return CustomThemeRecord(**row)

    async def update_custom_theme(
        self, theme_id: str, body: CustomThemeUpdateRequest
    ) -> CustomThemeRecord | None:
        row = await self.db.update_custom_theme(theme_id, body.name, body.symbols, body.benchmark_symbol)
        return CustomThemeRecord(**row) if row else None

    async def delete_custom_theme(self, theme_id: str) -> bool:
        return await self.db.delete_custom_theme(theme_id)

    async def record_trim(self, body: TrimEventCreateRequest) -> TrimEventRecord:
        row = await self.db.record_theme_trim(
            body.symbol, body.trimmed_pct, body.price,
            theme_id=body.theme_id, atr_from_sma50=body.atr_from_sma50, note=body.note,
        )
        return TrimEventRecord(**row)

    async def save_thresholds(self, body: ThemeThresholds) -> ThemeThresholds:
        saved = await self.db.save_theme_thresholds(body.model_dump())
        return ThemeThresholds(**saved)

    async def _all_specs(self) -> list[_ThemeSpec]:
        specs = [
            _ThemeSpec(t.id, t.name, t.benchmark_symbol, "curated", t.category, t.constituents)
            for t in CURATED_THEMES
        ]
        for row in await self.db.list_custom_themes():
            specs.append(_ThemeSpec(
                row["id"], row["name"], row.get("benchmark_symbol"),
                "custom", "Custom", tuple(row["symbols"]),
            ))
        return specs

    async def _load_cached_bars(self, symbol: str) -> list[dict[str, Any]]:
        meta = await self.db.find_cached_us_stock(symbol)
        if not meta or not isinstance(meta.get("conid"), int):
            return []
        series = await self.db.load_daily_bars(meta["conid"])
        return series.bars

    async def _load_cached_meta_and_bars(
        self, symbol: str
    ) -> tuple[int | None, str, list[dict[str, Any]]]:
        meta = await self.db.find_cached_us_stock(symbol)
        if not meta or not isinstance(meta.get("conid"), int):
            return None, symbol, []
        conid = int(meta["conid"])
        name = str(meta.get("companyName") or meta.get("companyHeader") or symbol).split(" - ")[0].strip()
        series = await self.db.load_daily_bars(conid)
        return conid, name or symbol, series.bars

    async def _load_theme_series(
        self, specs: list[_ThemeSpec]
    ) -> tuple[dict[str, list[dict[str, Any]]], dict[str, float | None], dict[str, str]]:
        theme_bars: dict[str, list[dict[str, Any]]] = {}
        breadth_map: dict[str, float | None] = {}
        coverage_map: dict[str, str] = {}
        for spec in specs:
            const_bars = await self._load_constituent_bars(spec.constituents)
            breadth_map[spec.id] = self._compute_breadth(const_bars)
            bars = await self._load_cached_bars(spec.benchmark_symbol) if spec.benchmark_symbol else []
            if not bars and const_bars:
                bars = build_equal_weight_basket(const_bars)
            if bars:
                theme_bars[spec.id] = bars
                coverage_map[spec.id] = "ready" if len(const_bars) >= max(1, len(spec.constituents) // 2) else "partial"
            else:
                coverage_map[spec.id] = "pending"
        return theme_bars, breadth_map, coverage_map

    async def _load_constituent_bars(self, symbols: tuple[str, ...]) -> dict[str, list[dict[str, Any]]]:
        loaded: dict[str, list[dict[str, Any]]] = {}
        for sym in symbols:
            bars = await self._load_cached_bars(sym)
            if len(bars) >= 55:
                loaded[sym] = bars
        return loaded

    @staticmethod
    def _compute_breadth(const_bars: dict[str, list[dict[str, Any]]]) -> float | None:
        if not const_bars:
            return None
        above = 0
        for bars in const_bars.values():
            ext = compute_extension_metrics(bars)
            if ext and ext["atr_from_sma50"] >= 0:
                above += 1
        return round((above / len(const_bars)) * 100.0, 1)

    def _score_themes(
        self,
        specs: list[_ThemeSpec],
        theme_bars: dict[str, list[dict[str, Any]]],
        spy_bars: list[dict[str, Any]],
        breadth_map: dict[str, float | None],
        coverage_map: dict[str, str],
        thresholds: ThemeThresholds,
    ) -> list[ThemeSummary]:
        raw_rs: dict[str, float] = {}
        gated_rs: dict[str, float] = {}
        for spec in specs:
            bars = theme_bars.get(spec.id, [])
            raw, gated = theme_rank_score(bars, spy_bars) if (bars and spy_bars) else (None, None)
            if raw is not None and gated is not None:
                raw_rs[spec.id] = raw
                gated_rs[spec.id] = gated
        pct_map = percentile_ranks(raw_rs)
        streaks = compute_weekly_streaks(theme_bars, spy_bars) if spy_bars else {}
        ordered = sorted(
            specs,
            key=lambda s: (s.id in gated_rs, gated_rs.get(s.id, -999.0), s.name),
            reverse=True,
        )
        return [
            self._build_theme_summary(
                idx, spec, theme_bars.get(spec.id, []), spy_bars,
                pct_map.get(spec.id, 0), streaks.get(spec.id, (0, 0)),
                breadth_map.get(spec.id), coverage_map.get(spec.id, "pending"), thresholds,
            )
            for idx, spec in enumerate(ordered, start=1)
        ]

    def _build_theme_summary(
        self,
        rank: int,
        spec: _ThemeSpec,
        bars: list[dict[str, Any]],
        spy_bars: list[dict[str, Any]],
        rs_score: int,
        streak_pair: tuple[int, int],
        breadth: float | None,
        coverage: str,
        thresholds: ThemeThresholds,
    ) -> ThemeSummary:
        ext = compute_extension_metrics(bars) if bars else None
        wk_top, wk_50 = streak_pair
        grp_atr = ext["atr_from_sma50"] if ext else None
        alert = classify_theme_alert(
            breadth, grp_atr, wk_top,
            trim_min_atr=thresholds.trim_min_atr,
            breadth_floor_pct=thresholds.breadth_floor_pct,
        )
        return ThemeSummary(
            id=spec.id, name=spec.name, benchmark_symbol=spec.benchmark_symbol,
            source=spec.source, category=spec.category, rank=rank, rs_score=rs_score,
            rs_1m_pct=excess_return_pct(bars, spy_bars, 21) if (bars and spy_bars) else None,
            rs_3m_pct=excess_return_pct(bars, spy_bars, 63) if (bars and spy_bars) else None,
            rs_6m_pct=excess_return_pct(bars, spy_bars, 126) if (bars and spy_bars) else None,
            weeks_leading=wk_top, weeks_above_sma50=wk_50,
            breadth_pct=breadth, group_atr50=grp_atr,
            group_pct50=ext["pct_from_sma50"] if ext else None,
            alert_state=alert,
            posture_note=self._theme_posture(rank, wk_top, alert, grp_atr, breadth, thresholds),
            coverage=coverage, constituent_count=len(spec.constituents),
        )

    @staticmethod
    def _theme_posture(
        rank: int, weeks: int, alert: str, grp_atr: float | None,
        breadth: float | None, thresholds: ThemeThresholds,
    ) -> str:
        if grp_atr is None:
            return "Refresh bars to score theme leadership and extension."
        if alert == "exit":
            b_txt = f" (breadth {breadth:.0f}%)" if breadth is not None else ""
            return f"Theme leadership broke{b_txt}. Do not buy dips; review remaining cores for exit."
        if alert == "extended":
            return f"Group stretched (+{grp_atr:.1f} ATR above 50 SMA). Avoid fresh entries; trim stretched leaders."
        if rank <= 3:
            return f"Healthy #{rank} leader ({weeks}w in Top 5). Buy 50 SMA resets; trim partial past +{thresholds.trim_min_atr:.1f} ATR."
        return "Secondary theme. Watch for Top-5 persistence before sizing up."

    @staticmethod
    def _market_summary(spy_bars: list[dict[str, Any]], summaries: list[ThemeSummary]) -> ThemeMarketSummary:
        spy_ext = compute_extension_metrics(spy_bars) if spy_bars else None
        scored = [t for t in summaries if t.coverage != "pending"]
        healthy = sum(1 for t in scored if t.alert_state != "exit")
        pct = int(round((healthy / len(scored)) * 100)) if scored else 0
        return ThemeMarketSummary(
            spy_atr50=spy_ext["atr_from_sma50"] if spy_ext else None,
            healthy_themes_pct=pct,
            tracked_count=len(summaries),
        )

    def _emerging_clusters(
        self, specs: list[_ThemeSpec], summaries: list[ThemeSummary]
    ) -> list[EmergingCluster]:
        if self.rs_leaders is None:
            return []
        top_ids = {t.id for t in summaries[:TOP_LEADER_RANK_CUTOFF]}
        mapped: set[str] = set()
        for spec in specs:
            if spec.id in top_ids or spec.source == "custom":
                mapped.update(spec.constituents)
        records = getattr(self.rs_leaders, "_records", None) or []
        raw_clusters = detect_emerging_clusters(records, mapped)
        return [EmergingCluster(**c) for c in raw_clusters]

    async def _score_constituents(
        self,
        spec: _ThemeSpec,
        summary: ThemeSummary,
        spy_bars: list[dict[str, Any]],
        thresholds: ThemeThresholds,
    ) -> tuple[list[ThemeStockRow], list[str]]:
        positions = await self._positions_by_symbol()
        trims = await self._trim_counts_by_symbol()
        loaded: list[tuple[str, int | None, str, list[dict[str, Any]], dict[str, Any]]] = []
        missing: list[str] = []
        raw_rs: dict[str, float] = {}
        for sym in spec.constituents:
            conid, name, bars = await self._load_cached_meta_and_bars(sym)
            ext = compute_extension_metrics(bars) if bars else None
            if not ext:
                missing.append(sym)
                continue
            if ext["price"] < thresholds.min_price_usd and sym not in positions:
                continue
            if avg_dollar_volume(bars) < thresholds.min_avg_dollar_vol and sym not in positions:
                continue
            val = blended_excess_rs(bars, spy_bars, STOCK_RS_WINDOWS) if spy_bars else None
            if val is not None:
                raw_rs[sym] = val
            loaded.append((sym, conid, name, bars, ext))
        pct_map = percentile_ranks(raw_rs)
        loaded.sort(key=lambda item: raw_rs.get(item[0], -999.0), reverse=True)
        rows: list[ThemeStockRow] = []
        for idx, (sym, conid, name, bars, ext) in enumerate(loaded, start=1):
            rows.append(self._build_stock_row(
                idx, sym, conid, name, bars, ext, spy_bars, summary,
                pct_map.get(sym, 50), positions.get(sym), trims.get(sym, 0), thresholds,
            ))
        return rows, missing

    def _build_stock_row(
        self,
        rank_in_theme: int,
        sym: str,
        conid: int | None,
        name: str,
        bars: list[dict[str, Any]],
        ext: dict[str, Any],
        spy_bars: list[dict[str, Any]],
        summary: ThemeSummary,
        rs_pct: int,
        pos: dict[str, Any] | None,
        trim_count: int,
        thresholds: ThemeThresholds,
    ) -> ThemeStockRow:
        stage2 = check_stage2(bars)
        rs_nh = rs_line_new_high(bars, spy_bars) if spy_bars else False
        setup = detect_setup_tag(bars, ext["sma50"], ext["atr14"])
        signal = classify_stock_signal(
            theme_alert=summary.alert_state, theme_rank=summary.rank,
            atr_from_sma50=ext["atr_from_sma50"], sma50_rising=ext["sma50_rising"],
            stage2_pass=stage2, is_held=pos is not None,
            entry_max_atr=thresholds.entry_max_atr, trim_min_atr=thresholds.trim_min_atr,
        )
        held = HeldStockSummary(
            shares=float(pos["shares"]), trims_logged=trim_count,
            remaining_pct_estimate=max(20.0, 100.0 - trim_count * 30.0) if trim_count else 100.0,
        ) if pos else None
        return ThemeStockRow(
            symbol=sym, conid=conid, name=name, rank_in_theme=rank_in_theme,
            price=ext["price"], sma50=ext["sma50"], sma50_rising=ext["sma50_rising"],
            atr14=ext["atr14"], atr_from_sma50=ext["atr_from_sma50"],
            pct_from_sma50=ext["pct_from_sma50"], stretch_percentile_1y=ext["stretch_percentile_1y"],
            rs_percentile=rs_pct, rs_new_high=rs_nh, stage2_pass=stage2,
            setup_tag=setup, action_signal=signal, held_summary=held,
            sparkline=StockSparkline(closes=ext["spark_closes"], sma50=ext["spark_sma50"]),
            note=self._stock_note(sym, signal, ext, summary, setup, thresholds),
        )

    @staticmethod
    def _stock_note(
        sym: str, signal: str, ext: dict[str, Any], summary: ThemeSummary,
        setup: str | None, thresholds: ThemeThresholds,
    ) -> str:
        atr_d, sma50 = ext["atr_from_sma50"], ext["sma50"]
        if signal == "trim_strength":
            return f"Stretched +{atr_d:.1f} ATR above 50 SMA (${sma50:.2f}). Trim 25–35% into strength and keep core."
        if signal == "theme_exit":
            return f"{summary.name} leadership or 50 SMA floor (${sma50:.2f}) broke. Review core exit."
        if signal == "entry_ready":
            tag = f"{setup} · " if setup else ""
            return f"{tag}+{atr_d:.1f} ATR above rising 50 SMA inside #{summary.rank} {summary.name}."
        if signal == "hold":
            return f"Orderly trend (+{atr_d:.1f} ATR). Hold core; next partial trim above +{thresholds.trim_min_atr:.1f} ATR."
        return f"Currently {atr_d:+.1f} ATR from 50 SMA (${sma50:.2f}). Wait for a reset into the entry band."

    async def _build_holds(
        self,
        summaries: list[ThemeSummary],
        specs: list[_ThemeSpec],
        spy_bars: list[dict[str, Any]],
        thresholds: ThemeThresholds,
    ) -> list[ThemeHoldItem]:
        positions = await self._positions_by_symbol()
        if not positions:
            return []
        trims = await self._trim_counts_by_symbol()
        by_id = {t.id: t for t in summaries}
        sym_to_theme = self._symbol_theme_map(specs, by_id)
        items: list[ThemeHoldItem] = []
        for sym, pos in positions.items():
            conid, _, bars = await self._load_cached_meta_and_bars(sym)
            ext = compute_extension_metrics(bars) if bars else None
            if not ext:
                continue
            items.append(self._build_hold_item(
                sym, conid or pos.get("conid"), pos, bars, ext,
                sym_to_theme.get(sym), trims.get(sym, 0), thresholds,
            ))
        items.sort(key=lambda i: (i.action_signal not in ("trim_strength", "theme_exit"), i.theme_rank or 999, i.symbol))
        return items

    def _build_hold_item(
        self,
        sym: str,
        conid: int | None,
        pos: dict[str, Any],
        bars: list[dict[str, Any]],
        ext: dict[str, Any],
        theme: ThemeSummary | None,
        trims_logged: int,
        thresholds: ThemeThresholds,
    ) -> ThemeHoldItem:
        alert = theme.alert_state if theme else "normal"
        signal = classify_stock_signal(
            theme_alert=alert, theme_rank=theme.rank if theme else None,
            atr_from_sma50=ext["atr_from_sma50"], sma50_rising=ext["sma50_rising"],
            stage2_pass=check_stage2(bars), is_held=True,
            entry_max_atr=thresholds.entry_max_atr, trim_min_atr=thresholds.trim_min_atr,
        )
        fallback = ThemeSummary(id="none", name="Unassigned", source="custom", rank=99, rs_score=0)
        return ThemeHoldItem(
            symbol=sym, conid=conid,
            theme_id=theme.id if theme else None,
            theme_name=theme.name if theme else "Unassigned",
            theme_rank=theme.rank if theme else None,
            theme_weeks_leading=theme.weeks_leading if theme else 0,
            theme_breadth_pct=theme.breadth_pct if theme else None,
            shares=float(pos["shares"]), avg_cost=pos.get("avg_cost"),
            price=ext["price"], sma50=ext["sma50"],
            atr_from_sma50=ext["atr_from_sma50"], pct_from_sma50=ext["pct_from_sma50"],
            trims_logged=trims_logged, action_signal=signal,
            guidance=self._stock_note(sym, signal, ext, theme or fallback, None, thresholds),
        )

    @staticmethod
    def _symbol_theme_map(
        specs: list[_ThemeSpec], by_id: dict[str, ThemeSummary]
    ) -> dict[str, ThemeSummary]:
        mapping: dict[str, ThemeSummary] = {}
        for spec in sorted(specs, key=lambda s: by_id[s.id].rank if s.id in by_id else 999):
            theme = by_id.get(spec.id)
            if not theme:
                continue
            for sym in spec.constituents:
                mapping.setdefault(sym, theme)
        return mapping

    async def _positions_by_symbol(self) -> dict[str, dict[str, Any]]:
        rows = await self.db.list_latest_broker_positions()
        out: dict[str, dict[str, Any]] = {}
        for row in rows:
            sym = str(row.get("symbol") or row.get("ticker") or "").strip().upper()
            qty = row.get("position") if row.get("position") is not None else row.get("shares")
            sec = str(row.get("secType") or row.get("assetClass") or "STK").upper()
            if not sym or sec != "STK" or not isinstance(qty, (int, float)) or qty <= 0:
                continue
            out[sym] = {
                "shares": float(qty),
                "conid": row.get("conid"),
                "avg_cost": float(row["avgCost"]) if isinstance(row.get("avgCost"), (int, float)) else None,
            }
        return out

    async def _trim_counts_by_symbol(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for row in await self.db.list_theme_trims():
            sym = str(row.get("symbol") or "").upper()
            if sym:
                counts[sym] = counts.get(sym, 0) + 1
        return counts

    async def _refresh_bars(self, *, theme_id: str | None = None) -> None:
        specs = await self._all_specs()
        target_day = last_completed_session_date(dt.datetime.now(dt.timezone.utc)).isoformat()
        benchmarks = [BENCHMARK_SYMBOL] + [s.benchmark_symbol for s in specs if s.benchmark_symbol]
        await self._fetch_symbols_if_stale(benchmarks, target_day)
        const_symbols: list[str] = []
        if theme_id:
            spec = next((s for s in specs if s.id == theme_id), None)
            if spec:
                const_symbols.extend(spec.constituents)
        else:
            board = await self.get_board()
            top_ids = {t.id for t in board.themes[:3]}
            for spec in specs:
                if spec.id in top_ids or spec.source == "custom":
                    const_symbols.extend(spec.constituents)
            const_symbols.extend((await self._positions_by_symbol()).keys())
        await self._fetch_symbols_if_stale(const_symbols, target_day)

    async def _fetch_symbols_if_stale(self, symbols: list[str], target_day: str) -> None:
        unique = list(dict.fromkeys(s.upper() for s in symbols if s))
        for sym in unique:
            try:
                meta = await self.db.find_cached_us_stock(sym)
                if meta and isinstance(meta.get("conid"), int):
                    conid = int(meta["conid"])
                    cached = await self.db.load_daily_bars(conid)
                    if cached.last_bar_date and cached.last_bar_date >= target_day and len(cached.bars) >= 60:
                        continue
                else:
                    conid = await self.ibkr.get_conid(sym, sec_type="STK")
                await self.ibkr.history_bars(conid, period="1y", bar="1d")
            except Exception as exc:
                log.debug("Themes bar refresh skipped for %s: %s", sym, exc)
