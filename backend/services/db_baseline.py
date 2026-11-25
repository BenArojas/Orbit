"""SQLite baseline persistence."""
import logging
from datetime import datetime, timezone
from services.db_migrations import execute_schema

log = logging.getLogger("parallax.db")

class DbBaseline:
    def _create_tables(self) -> None:
        """
        Create all database tables if they don't already exist.
        This is safe to call every time the app starts — it won't
        destroy existing data.

        Tables:
          1. trigger_rules — Your alert conditions (per individual stock)
          2. trigger_hits  — Log of fired alerts (with deduplication)
          3. settings      — App preferences (key-value pairs)
        """
        assert self._conn is not None

        execute_schema(self._conn, """
            -- ─── Trigger Rules ─────────────────────────────────────
            -- A rule = a setup definition. It has 1..N conditions
            -- (in trigger_conditions) joined by AND. A rule is scoped
            -- either to an entire watchlist (watchlist_name set, conid NULL)
            -- or to a single stock (conid set, watchlist_name NULL).
            --
            -- When a rule fires, by default the stock is TAG-IN-PLACE:
            -- a row lands in trigger_hits, surfaces on Today, and tag
            -- dots show wherever the stock appears. No IBKR watchlist
            -- mutation. Per rule, the user can opt into ibkr_mirror_target
            -- to also push the stock into a real IBKR watchlist.
            CREATE TABLE IF NOT EXISTS trigger_rules (
                id                    INTEGER PRIMARY KEY AUTOINCREMENT,
                name                  TEXT NOT NULL,
                enabled               INTEGER NOT NULL DEFAULT 1,
                revision              INTEGER NOT NULL DEFAULT 1,
                setup_plan_id         INTEGER REFERENCES setup_plans(id) ON DELETE RESTRICT,
                owner_account_id      TEXT,
                account_mode          TEXT,
                timeframe             TEXT NOT NULL DEFAULT '1D',
                scan_interval_seconds INTEGER NOT NULL DEFAULT 300,
                watchlist_name        TEXT,                       -- NULL = per-stock override
                conid                 INTEGER,                    -- NULL when watchlist-scoped
                symbol                TEXT,                       -- display only; nullable
                template_id           INTEGER REFERENCES rule_templates(id) ON DELETE SET NULL,
                ibkr_mirror_target    TEXT,                       -- opt-in IBKR mirror
                created_at            TEXT DEFAULT (datetime('now')),
                updated_at            TEXT DEFAULT (datetime('now')),
                CHECK (watchlist_name IS NOT NULL OR conid IS NOT NULL)
            );

            -- ─── Trigger Conditions ────────────────────────────────
            -- 1..N rows per rule, ALL must pass on the same bar.
            CREATE TABLE IF NOT EXISTS trigger_conditions (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                rule_id             INTEGER NOT NULL REFERENCES trigger_rules(id) ON DELETE CASCADE,
                order_index         INTEGER NOT NULL DEFAULT 0,
                indicator           TEXT NOT NULL,
                condition           TEXT NOT NULL,
                threshold           REAL,
                news_candle_method  TEXT,
                is_invalidation_condition INTEGER NOT NULL DEFAULT 0
            );

            -- ─── Rule Templates ────────────────────────────────────
            -- Curated starter setups + user-saved customs.
            -- conditions_json is a JSON array of {indicator, condition,
            -- threshold, news_candle_method?} objects matching the
            -- trigger_conditions row shape.
            CREATE TABLE IF NOT EXISTS rule_templates (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                name              TEXT NOT NULL,
                description       TEXT,
                category          TEXT NOT NULL,
                is_builtin        INTEGER NOT NULL DEFAULT 0,
                default_timeframe TEXT NOT NULL DEFAULT '1D',
                conditions_json   TEXT NOT NULL,
                created_at        TEXT DEFAULT (datetime('now')),
                UNIQUE(name, is_builtin)
            );

            -- ─── Trigger Hits ──────────────────────────────────────
            -- Log of every fired (rule, conid, bar) tuple, deduped.
            -- condition_values is JSON: each condition's measured value
            -- at fire time so the UI can render "all 3: RSI=28, ema_21@181, vol=1.8x".
            CREATE TABLE IF NOT EXISTS trigger_hits (
                id                 INTEGER PRIMARY KEY AUTOINCREMENT,
                rule_id            INTEGER NOT NULL REFERENCES trigger_rules(id) ON DELETE CASCADE,
                rule_revision      INTEGER,
                rule_evaluation_id INTEGER REFERENCES rule_evaluations(id) ON DELETE SET NULL,
                conid              INTEGER NOT NULL,
                symbol             TEXT NOT NULL,
                triggered_at       TEXT DEFAULT (datetime('now')),
                dedup_key          TEXT NOT NULL UNIQUE,
                condition_values   TEXT NOT NULL,                 -- JSON array
                watchlist_name     TEXT,                          -- denormalized for filtering
                dismissed_at       TEXT,
                snoozed_until      TEXT,
                -- IBKR mirror tracking — populated only when rule has ibkr_mirror_target set
                source_watchlist   TEXT,
                target_watchlist   TEXT,
                moved_back         INTEGER NOT NULL DEFAULT 0,
                expires_at         TEXT
            );

            CREATE TABLE IF NOT EXISTS setup_plans (
                id                      INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_account_id        TEXT NOT NULL,
                account_mode            TEXT NOT NULL CHECK (account_mode IN ('paper', 'live')),
                conid                   INTEGER NOT NULL,
                symbol                  TEXT NOT NULL,
                setup_type              TEXT NOT NULL,
                waiting_intention       TEXT NOT NULL,
                monitoring_mode         TEXT NOT NULL CHECK (monitoring_mode IN ('manual', 'automatic')),
                invalidation_reference  TEXT,
                invalidation_condition_json TEXT,
                rule_id                 INTEGER UNIQUE REFERENCES trigger_rules(id) ON DELETE RESTRICT,
                lifecycle               TEXT NOT NULL DEFAULT 'active' CHECK (lifecycle IN ('active', 'archived')),
                revision                INTEGER NOT NULL DEFAULT 1,
                created_at              TEXT NOT NULL DEFAULT (datetime('now')),
                updated_at              TEXT NOT NULL DEFAULT (datetime('now')),
                archived_at             TEXT
            );

            CREATE TABLE IF NOT EXISTS trigger_match_state (
                rule_id INTEGER NOT NULL REFERENCES trigger_rules(id) ON DELETE CASCADE,
                rule_revision INTEGER NOT NULL,
                conid INTEGER NOT NULL,
                matched INTEGER NOT NULL CHECK (matched IN (0, 1)),
                episode INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (rule_id, rule_revision, conid)
            );

            CREATE TABLE IF NOT EXISTS trigger_rule_revisions (
                rule_id         INTEGER NOT NULL REFERENCES trigger_rules(id) ON DELETE CASCADE,
                revision        INTEGER NOT NULL,
                definition_json TEXT NOT NULL,
                created_at      TEXT NOT NULL DEFAULT (datetime('now')),
                PRIMARY KEY (rule_id, revision)
            );

            CREATE TABLE IF NOT EXISTS rule_evaluations (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                plan_id          INTEGER NOT NULL REFERENCES setup_plans(id) ON DELETE RESTRICT,
                plan_revision    INTEGER NOT NULL,
                rule_id          INTEGER NOT NULL REFERENCES trigger_rules(id) ON DELETE RESTRICT,
                rule_revision    INTEGER NOT NULL,
                outcome          TEXT NOT NULL CHECK (outcome IN ('matched', 'not_matched', 'failed', 'unavailable')),
                invalidation_outcome TEXT CHECK (invalidation_outcome IN ('matched', 'not_matched', 'failed', 'unavailable')),
                invalidation_failure_code TEXT,
                invalidation_failure_message TEXT,
                checked_at       TEXT NOT NULL,
                evidence_at      TEXT,
                condition_values TEXT NOT NULL,
                failure_code     TEXT,
                failure_message  TEXT,
                reviewed_at      TEXT
            );

            -- ─── Settings ──────────────────────────────────────────
            -- Key-value store for app preferences.
            -- Examples: scan_interval=300, default_timeframe=1D
            CREATE TABLE IF NOT EXISTS settings (
                key         TEXT PRIMARY KEY,
                value       TEXT NOT NULL,
                updated_at  TEXT DEFAULT (datetime('now'))
            );

            -- ─── Instruments Cache ─────────────────────────────────
            -- Local cache of IBKR's instrument metadata.
            -- Avoids hitting IBKR's search API repeatedly for the same stock.
            --
            -- conid is the primary key — IBKR's unique integer for each security.
            -- This is the UNIVERSAL KEY across the entire Orbit:
            --   Parallax uses conid in trigger_rules, trigger_hits, indicators
            --   MoonMarket will use conid in positions and orders
            --
            -- Populated lazily: when Parallax resolves a conid for the first
            -- time (via /market/search or /market/conid), it writes a row here.
            -- If the row already exists, it updates the timestamp.
            --
            -- Other Orbit modules read from this table but never write to it.
            -- IBKR is the source of truth — this is just a local cache.
            CREATE TABLE IF NOT EXISTS instruments (
                conid          INTEGER PRIMARY KEY,    -- IBKR's unique contract ID
                symbol         TEXT NOT NULL,           -- Ticker (AAPL, SPY, QQQ)
                company_name   TEXT DEFAULT '',         -- Full name ("Apple Inc")
                sec_type       TEXT DEFAULT 'STK',      -- STK, ETF, OPT, FUT, etc.
                cached_at      TEXT DEFAULT (datetime('now'))
            );

            -- ─── Conid Cache (Phase 8 / Task 1.5) ──────────────────
            -- Lookup-direction cache for conid resolution. The
            -- `instruments` table above is a result-direction cache
            -- (PK=conid, used when you have a conid and want metadata).
            -- This table inverts that: PK=(symbol, sec_type), used when
            -- you have a symbol and want the conid.
            --
            -- TTL is forever — IBKR conids are stable across sessions.
            -- Force-refresh is available via IBKRService.get_conid(
            -- force_refresh=True) for the rare case where IBKR re-issues
            -- a conid (e.g. after a corporate action).
            --
            -- `sec_type` is the INPUT secType hint passed to the
            -- resolver (may be empty string for "no hint"). `asset_class`
            -- is the OUTPUT — IBKR's reported secType for the winning
            -- match (STK / IND / CASH / CRYPTO / etc.). They differ when
            -- the user provides no hint and IBKR resolves to a specific
            -- class, e.g. ("BTC", "") → asset_class="CRYPTO".
            --
            -- `resolved_at` is a Unix-epoch integer for cheap "how stale
            -- is this row" checks; comparable across SQLite versions
            -- without timezone juggling.
            CREATE TABLE IF NOT EXISTS conid_cache (
                symbol         TEXT NOT NULL,
                sec_type       TEXT NOT NULL DEFAULT '',
                conid          INTEGER NOT NULL,
                asset_class    TEXT NOT NULL DEFAULT '',
                name           TEXT NOT NULL DEFAULT '',
                resolved_at    INTEGER NOT NULL,
                PRIMARY KEY (symbol, sec_type)
            );

            -- ─── Indexes ───────────────────────────────────────────
            -- Indexes are like a book's table of contents — they help
            -- the database find things faster without reading every row.
            CREATE INDEX IF NOT EXISTS idx_trigger_rules_watchlist
                ON trigger_rules(watchlist_name) WHERE watchlist_name IS NOT NULL;
            CREATE INDEX IF NOT EXISTS idx_trigger_rules_conid
                ON trigger_rules(conid) WHERE conid IS NOT NULL;
            CREATE INDEX IF NOT EXISTS idx_trigger_rules_enabled
                ON trigger_rules(enabled);
            CREATE INDEX IF NOT EXISTS idx_trigger_conditions_rule
                ON trigger_conditions(rule_id);
            CREATE INDEX IF NOT EXISTS idx_trigger_hits_rule
                ON trigger_hits(rule_id);
            CREATE INDEX IF NOT EXISTS idx_trigger_hits_conid
                ON trigger_hits(conid);
            CREATE INDEX IF NOT EXISTS idx_trigger_hits_active
                ON trigger_hits(dismissed_at, snoozed_until);
            CREATE INDEX IF NOT EXISTS idx_trigger_hits_triggered_at
                ON trigger_hits(triggered_at);
            CREATE INDEX IF NOT EXISTS idx_trigger_hits_expires_at
                ON trigger_hits(expires_at);
            CREATE INDEX IF NOT EXISTS idx_rule_templates_builtin
                ON rule_templates(is_builtin, category);

            CREATE INDEX IF NOT EXISTS idx_instruments_symbol
                ON instruments(symbol);

            -- ─── Watchlist Config (Phase 6.8) ──────────────────────
            -- Per-target-watchlist override for auto-expire.
            --
            -- When a rule fires, the stock moves source → target.  If the
            -- target watchlist has a row here, its auto_expire_days wins
            -- over the rule's own auto_expire_days. Rules that target a
            -- watchlist with no config row keep using the per-rule value.
            --
            -- This lets the user say "anything that lands in 'Fast Setups'
            -- expires after 2 days" regardless of which rule put it there.
            CREATE TABLE IF NOT EXISTS watchlist_config (
                name               TEXT PRIMARY KEY,
                auto_expire_days   INTEGER,                 -- NULL = no override (fall back to rule)
                updated_at         TEXT DEFAULT (datetime('now'))
            );

            -- ─── Locked Fibonacci Drawings ─────────────────────────
            -- When the user "locks" a fib drawing, it persists across
            -- app restarts and renders on ALL timeframes (per Ofek's
            -- spec). Unlocked fibs are ephemeral — they live only in
            -- the frontend state and get recomputed on chart load.
            --
            -- conid + timeframe + tool_type + swing pair uniquely
            -- identifies a locked fib. The UNIQUE constraint prevents
            -- accidentally locking the exact same swing twice.
            CREATE TABLE IF NOT EXISTS locked_fibonacci_drawings (
                id                 INTEGER PRIMARY KEY AUTOINCREMENT,
                conid              INTEGER NOT NULL,
                timeframe          TEXT NOT NULL,          -- "1D", "1W", "1M"
                tool_type          TEXT NOT NULL DEFAULT 'retracement', -- "retracement" | "extension"
                swing_high_price   REAL NOT NULL,
                swing_high_time    INTEGER NOT NULL,       -- Unix seconds
                swing_low_price    REAL NOT NULL,
                swing_low_time     INTEGER NOT NULL,       -- Unix seconds
                direction          TEXT NOT NULL,           -- "up" | "down"
                user_note          TEXT,                    -- Optional user annotation
                locked_at          TEXT DEFAULT (datetime('now')),

                UNIQUE(conid, timeframe, tool_type, swing_high_time, swing_low_time)
            );

            CREATE INDEX IF NOT EXISTS idx_locked_fibs_conid
                ON locked_fibonacci_drawings(conid);

            -- ─── Market Pulse Config (Phase 8.9+) ──────────────────
            -- User-configurable ticker list for the dashboard's top
            -- Market Pulse bar. Each row is one ticker; `position`
            -- determines display order (0-indexed, left → right).
            --
            -- `label`   — what shows on the bar (e.g. "USD/ILS")
            -- `resolve` — the string handed to /market/conid to look up
            --             the IBKR conid (forex uses BASE.QUOTE, e.g.
            --             "USD.ILS"). Kept as a ticker string here;
            --             conid resolution happens at query time so a
            --             user's paper-vs-live accounts don't poison
            --             the config.
            CREATE TABLE IF NOT EXISTS pulse_config (
                position    INTEGER PRIMARY KEY,
                label       TEXT NOT NULL,
                resolve     TEXT NOT NULL,
                -- `sec_type` is an optional IBKR secType hint ('', 'STK',
                -- 'IND', 'BOND') routed to /iserver/secdef/search so we
                -- can disambiguate (e.g. GLD as the ARCA ETF, not HKFE
                -- futures). Empty string = no hint; the resolver falls
                -- through its usual STK-then-unfiltered chain.
                sec_type    TEXT NOT NULL DEFAULT '',
                updated_at  TEXT DEFAULT (datetime('now'))
            );

            -- ─── Chart Drawings (drawing-tools-plan.md Branch 1) ───────
            -- Stores user drawing tools per instrument.
            -- anchors_json: JSON list of {time (Unix s), price} objects.
            -- style_json:   JSON dict matching DrawingStyle model (nullable).
            -- kind:         Matches the upstream class name lowercased+underscored
            --               e.g. "horizontal_line", "trend_line", "ray" etc.
            CREATE TABLE IF NOT EXISTS chart_drawings (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                conid        INTEGER NOT NULL,
                kind         TEXT NOT NULL,
                anchors_json TEXT NOT NULL,
                style_json   TEXT,
                created_at   TEXT NOT NULL DEFAULT (datetime('now')),
                updated_at   TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_chart_drawings_conid
                ON chart_drawings(conid);

            CREATE INDEX IF NOT EXISTS idx_setup_plans_scope
                ON setup_plans(owner_account_id, account_mode, lifecycle);
            CREATE INDEX IF NOT EXISTS idx_rule_evaluations_plan
                ON rule_evaluations(plan_id, id DESC);

        """)
        log.info("Database tables verified/created.")

    def _migrate(self) -> None:
        """
        Legacy baseline, now run only inside numbered migration 1.
        """
        assert self._conn is not None
        additions = (
            ("pulse_config", "sec_type", "TEXT NOT NULL DEFAULT ''"),
            ("trigger_rules", "revision", "INTEGER NOT NULL DEFAULT 1"),
            ("trigger_rules", "setup_plan_id", "INTEGER REFERENCES setup_plans(id) ON DELETE RESTRICT"),
            ("trigger_rules", "owner_account_id", "TEXT"),
            ("trigger_rules", "account_mode", "TEXT"),
            ("trigger_conditions", "is_invalidation_condition", "INTEGER NOT NULL DEFAULT 0"),
            ("trigger_hits", "rule_revision", "INTEGER"),
            ("trigger_hits", "rule_evaluation_id", "INTEGER REFERENCES rule_evaluations(id) ON DELETE SET NULL"),
            ("rule_evaluations", "invalidation_outcome", "TEXT"),
            ("rule_evaluations", "invalidation_failure_code", "TEXT"),
            ("rule_evaluations", "invalidation_failure_message", "TEXT"),
            ("rule_evaluations", "evidence_session_policy", "TEXT"),
        )
        for table, column, declaration in additions:
            columns = {
                row["name"]
                for row in self._conn.execute(f"PRAGMA table_info({table})").fetchall()
            }
            if column not in columns:
                self._conn.execute(
                    f"ALTER TABLE {table} ADD COLUMN {column} {declaration}"
                )

        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_trigger_rules_setup_plan "
            "ON trigger_rules(setup_plan_id)"
        )

        # Capture each rule's current definition once. Existing hits remain
        # unattributed (rule_revision NULL), so migration never certifies them
        # as evidence for a tracked plan.
        import json as _json

        rules = self._conn.execute("SELECT * FROM trigger_rules").fetchall()
        for row in rules:
            rule = dict(row)
            rule["conditions"] = self._read_conditions(rule["id"])
            self._conn.execute(
                "INSERT OR IGNORE INTO trigger_rule_revisions "
                "(rule_id, revision, definition_json) VALUES (?, ?, ?)",
                (rule["id"], rule["revision"], _json.dumps(rule, sort_keys=True)),
            )

        # Legacy pulse defaults briefly used BTC.USD / ETH.USD, but IBKR's
        # secdef search resolves the crypto spot contracts under BTC / ETH.
        # Normalise those persisted defaults in place so existing users stop
        # carrying forward a broken config after upgrading.
        self._conn.execute(
            "UPDATE pulse_config SET resolve = 'BTC' "
            "WHERE label = 'BTC' AND resolve = 'BTC.USD' AND sec_type = ''"
        )
        self._conn.execute(
            "UPDATE pulse_config SET resolve = 'ETH' "
            "WHERE label = 'ETH' AND resolve = 'ETH.USD' AND sec_type = ''"
        )
