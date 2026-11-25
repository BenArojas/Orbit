# Orbit Backend Sidecar

The local FastAPI sidecar owns the single TWS connection and SQLite storage. The desktop authenticates with a per-launch credential. The separate MCP listener exposes market reads only.

| Path | Owner |
| --- | --- |
| `main.py`, `run.py`, `sidecar_security.py` | Sidecar lifecycle and authenticated desktop boundary |
| `services/tws_broker_adapter.py`, `services/tws_data.py` | Broker connection and data reads |
| `services/plan_engine.py`, `services/plan_live.py` | Paper plan orders and management |
| `services/db.py`, `services/db_migrations.py` | SQLite lifecycle, migration rehearsal, and backup |
| `services/review.py` | Read-only trade stories and playbook results |
| `services/agent_mcp_transport.py` | Separate read-only market listener |

## Running in development

Launch development through Tauri so Rust can create the private sidecar session:

```bash
cd backend && uv sync && cd ..  # one-time
npm run tauri dev
```

Stop any manually launched server on port 8000 first. Standalone launchers remain
for diagnostics, but do not authorize a desktop mutation client. The sidecar
accepts its launch credential only through native stdin; no HTTP route reveals it.
See [`docs/gateway-lifecycle.md`](docs/gateway-lifecycle.md) for the full
explanation of why this matters.

## Tests

```bash
uv run pytest -v              # full suite
uv run pytest tests/test_gateway.py -v   # one file
uv run pytest -k "orphan"     # by keyword
```

Follow [`../docs/testing.md`](../docs/testing.md): protect critical promises at
the highest practical public boundary, not every file.

## Project rules

Repository rules live in [`../AGENTS.md`](../AGENTS.md). Phase 0 disables Client
Portal order mutations, all legacy live actions, and the shared-port MCP mount.
Paper TWS mutations require both a paper port and one connected `DU` account.
