# Orbit

Orbit is a local-first trading workspace. Start with leading sectors and playbook matches in **Ideas**, prepare trades in **Plans**, manage positions in **Live**, and inspect outcomes in **Review**. Orbit uses one Tauri app, one Python sidecar and SQLite.

Connect an existing IB Gateway or TWS paper or live session in **Settings**. Orders require human authorization. The optional Agent sends only approved context to the configured provider. Review shows local records for the verified account and does not import older trades.

In **Ideas → Setups**, Orbit reads the prior completed market stance, ranks the 11 SPDR sector ETFs by date-aligned 5-session excess return against SPY (in percentage points), and rescans the active IBKR preset every 20 seconds while Ideas is visible and connected. Broker candidates merge by `conid` with published RS leaders and local watchlists, evaluate progressively in bounded 3-symbol batches, and display up to five rows beside the selected stock's completed-bar candlestick chart, local observation and counterpoint, and matched rule summary. When one or two compatible peers match the same active playbook and completed evidence window, **Compare 2** / **Compare 3** expands an in-place side-by-side table while keeping the chart mounted, without requiring an API key or adding network requests. Clicking a sector filters locally. **Pause** stops new scanner cycles. Edit **Filters** and choose **Apply** to rescan. The Scanner tab shows six broker rows per page and labels delayed prices. Stale or disconnected quotes hide live prices and distance while retaining dated completed-bar evidence. An optional below-the-table **Agent challenge** (Phase 2C, Design A) remains closed by default while live comparison model traffic is disabled, and is verified offline through simulated sidecar responses. See [Ideas shortlist](docs/design/2026-11-12-plan-agent/spec.md#ideas-shortlist-and-market-scanner), [Local setup comparison (Phase 1)](docs/design/2026-11-12-plan-agent/spec.md#local-setup-comparison-phase-1), and [Interactive Agent challenge below the table (Phase 2C)](docs/design/2026-11-12-plan-agent/spec.md#interactive-agent-challenge-below-the-table-phase-2c-design-a-live-calls-disabled).

In **Ideas → Chart**, traders who opt in via **Settings → Level 2 depth & liquidity card** (`showLevel2Card`, off by default) can inspect up to five SMART-aggregated bid and ask price levels below the stock chart beside the active matching stock draft's entry price, signed distance to the opposite best quote, spread, and dated time-of-day RVOL. Displayed sizes are informational only (never a fill estimate or recommendation), hide after 5 seconds without a valid depth observation, and fall back to independently fresh Level 1 quotes when depth is denied or unavailable. See [Market depth at the planned stock entry](docs/design/2026-11-12-plan-agent/spec.md#market-depth-at-the-planned-stock-entry).

In **Plans → New scenario**, choose a primary plan, a matching alternative and a price condition. Edit the suggested names and levels, then save. **Add path** lets you prepare up to six alternatives in one scenario. Each keeps its own budget.

Use **Watch live** for updates or **⋯ → Refresh** for a snapshot. Watching never places orders or cancels another plan. See the [scenario walkthrough](docs/design/2026-11-12-plan-agent/scenarios.md#scenario-planning).

In **Plans → Options Copilot**, compare contracts using the same underlying trigger, target, invalidation and expected move time. Set the maximum debit and expiry range separately. Review the top three, open the payoff chart, then recheck the selected contract before saving a draft. The ranking compares modeled outcomes before commissions. It does not predict win probability.

In **Live**, option cards show the underlying against saved levels, the signed legs, expiry, entry cost and estimated open P&L before fees. **Details** shows quote times and available Greeks. Missing or stale quotes leave estimates blank. Saved levels never trigger an automatic exit.

**Paper accounts only.** In Live, preview an exit for one or more whole contracts or debit spreads. Review the limit credit, estimated proceeds, gross P&L and remaining debit before confirming. A submitted order can remain unfilled. Check its status before taking further action. If Orbit cannot confirm the order, check IBKR.

**Live accounts.** Manage spreads in IBKR. Orbit blocks individual exits for identified spread legs on both account types. **Flatten** skips open spreads and reports them separately from submitted exits and canceled entries. See [options trade management](docs/design/2026-11-12-plan-agent/spec.md#options-trade-management).

## Documentation map

If you're looking for something specific, this is where it lives.

### Project state & planning

| File | What it covers |
|------|----------------|
| [Orbit build spec](docs/design/2026-11-12-plan-agent/spec.md) | Current workflow, implementation evidence and proposals marked for review. |
| [`PROJECT_PLAN.md`](PROJECT_PLAN.md) | Earlier module milestones and follow-ups. |

### Setup & how-to

| File | What it covers |
|------|----------------|
| [`README.md`](README.md) | This file — stack overview, architecture diagram, dev setup, packaging instructions. |
| [`backend/README.md`](backend/README.md) | Backend module map (services, routers, exceptions). Quick `uv sync` + run + test recipes. |

### Reference & learning

| File | What it covers |
|------|----------------|
| [`backend/docs/gateway-lifecycle.md`](backend/docs/gateway-lifecycle.md) | How the IBKR Gateway lifecycle actually works — process trees, signals, the cleanup chain, pid-file recovery, the three recovery levels in the UI. Read this when you want to understand *why* the gateway code is the way it is. |
| [`backend/docs/ibkr_market_data_fields.md`](backend/docs/ibkr_market_data_fields.md) | IBKR Client Portal market-data field IDs (e.g. `31` = last price, `7762` = volume). Reference when adding new fields to snapshot endpoints. |
| [`docs/archive/README.md`](docs/archive/README.md) | Index of archived design docs for shipped v1 features (moved here during v1 close-out cleanup). |

### Agent guidance

Project knowledge is loaded on demand from canonical docs:

| Source | Covers |
|-------|--------|
| [`docs/architecture/backend.md`](docs/architecture/backend.md) | FastAPI, persistence, IBKR, and execution boundaries. |
| [`docs/architecture/frontend.md`](docs/architecture/frontend.md) | React state, transport, and module API conventions. |
| [`docs/architecture/modules.md`](docs/architecture/modules.md) | Orbit ownership, `conid`, and trading safety. |
| [`docs/testing.md`](docs/testing.md) | Critical-promises testing and size limits. |
| [`PROJECT_PLAN.md`](PROJECT_PLAN.md) | Roadmap and deferred work. |

Repository rules are in [`AGENTS.md`](AGENTS.md). The approved redesign and
phase gates are in [`docs/design/2026-11-12-plan-agent/spec.md`](docs/design/2026-11-12-plan-agent/spec.md).

---

## Stack

| Layer | Tech |
|-------|------|
| Desktop shell | Tauri v2 |
| Frontend | React 19 / TypeScript, Tailwind CSS, shadcn/ui, Lightweight Charts |
| Backend sidecar | Python FastAPI (httpx + websockets for IBKR) |
| Data | Polars, pandas-ta bridge for indicators |
| Storage | SQLite |

## Architecture

```text
Tauri / React → authenticated Python sidecar (127.0.0.1:8000)
                         ├─ TWS API → IB Gateway / TWS (paper or live)
                         └─ SQLite
```

All data flows through the Python sidecar. The frontend never talks to IBKR
directly.

---

## Development

### Prerequisites

- Node.js 20+
- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- Rust (stable) — install via [rustup](https://rustup.rs/)
- An Interactive Brokers account (paper or live)

### IB Gateway / TWS setup

For paper trading, log into **IB Gateway paper** with API port **4002**, or **TWS paper** with API
port **7497**. Enable socket API access in the broker application's API settings.
In Orbit, open **Settings**, select the matching paper connection, and
click **Connect**. Orbit owns client ID 1; close competing Orbit instances.

Client Portal setup is no longer part of the app. Its old instructions are
[archived](docs/archive/client-portal-setup.md).

### Running in Development

```bash
# One-time setup
cd backend && uv sync && cd ..
npm install

# Tauri dev shell launches the authenticated Python sidecar through Rust.
# Stop any manually launched backend on port 8000 before opening Orbit.
# Do not also run scripts/dev-backend.sh.
npm run tauri dev
```

The desktop shell creates a fresh in-memory credential and passes it to Python
over private stdin. Mutations, private reads, and WebSockets require it.
Browser-only `npm run dev` and standalone backend launchers do not have a
desktop session and cannot mutate the sidecar. No credential is placed in
Vite variables, URLs, browser storage, or console output.

**Phase 0 trading boundary:** paper TWS orders require a recognized paper port
and one connected `DU` account. Client Portal order mutations and all legacy
live-trading routes are disabled. The old order screens are being replaced;
their blocked actions do not imply live trading is available.

### Tests

```bash
cd backend
uv run pytest -v
# Offline comparison checks with live calls disabled
.venv/bin/pytest tests/test_agent_comparison.py tests/test_comparison_lifetime.py tests/test_agent_challenge.py tests/test_agent_challenge_provider.py tests/test_discovery.py tests/test_discovery_acceptance.py -q
```

Discovery responses (`Evidence` and `SectorRotationRow`) include optional nullable
`evidence_ref` and `sector_ref` tokens backed by a bounded, in-memory sidecar
comparison registry with local-only resolution and revalidation.

---

## Building for Release

### 1. Build the Python sidecar

The backend is bundled into a self-contained binary using PyInstaller.
Run this once before `tauri build` (CI does it automatically on tag push).

**macOS / Linux:**
```bash
bash scripts/build-backend.sh
# → src-tauri/binaries/parallax-backend-<target-triple>
```

**macOS universal (arm64 + x86_64 lipo'd):**
```bash
bash scripts/build-backend.sh --universal
# → src-tauri/binaries/parallax-backend-universal-apple-darwin
```

**Windows (PowerShell):**
```powershell
pwsh scripts\build-backend.ps1
# → src-tauri\binaries\parallax-backend-x86_64-pc-windows-msvc.exe
```

### 2. Build the Tauri app

```bash
# macOS — universal .dmg (requires the universal sidecar above)
npm run tauri build -- --target universal-apple-darwin

# Windows — .msi + NSIS installer
npm run tauri build
```

Artifacts land in `src-tauri/target/`.

> **macOS Gatekeeper note:** The app is unsigned. On first launch right-click
> the app in Finder → Open to bypass the warning.

---

## Shipping a Release

Everything is automated. Push a semver tag to `main` and CI does the rest.

```bash
# 1. Make sure main is up to date
git checkout main && git merge dev && git push origin main

# 2. Tag the release
git tag v0.1.0
git push origin v0.1.0
```

GitHub Actions runs four jobs:

| Job | Runner | What it does |
|-----|--------|--------------|
| Sidecar arm64 | macos-14 | PyInstaller → arm64 binary |
| Sidecar x86_64 | macos-13 | PyInstaller → x86_64 binary |
| Build macOS | macos-14 | lipo → universal binary, `tauri build --target universal-apple-darwin` |
| Build Windows | windows-latest | PyInstaller + `tauri build` |

When all jobs pass, a **draft release** appears on GitHub with the `.dmg` and
Windows installer attached. Review it and click Publish.

### User data

All data (watchlists, triggers, settings, IBKR gateway) lives in
`~/.parallax/`. It survives reinstalls — users never lose their config.

---

## Local-first, with an optional cloud agent

Trading logic, guardrails, drafts, and records run locally. Orbit connects to
TWS or IB Gateway for broker data and human-confirmed paper or live orders. You do not
need an AI account or subscription to use these workflows.

Choose OpenAI, OpenRouter, or Vercel AI Gateway in **Settings → Agent and privacy**,
then add that provider's API key. Orbit stores each key separately in macOS
Keychain and sends requests only to the active connection. When an active model
is retiring or unavailable, Settings shows an inline readiness notice without
contacting the provider or changing your saved selection automatically. Position
sharing is off by default and resets when you switch provider or model. See
[Orbit privacy](docs/privacy.md) for what gets sent and how to turn it off.
