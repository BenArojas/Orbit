# Phase 8 ownership audit

The desktop entry is `src/main.tsx` → `src/orbit/OrbitShell.tsx`. The retained foundation routes do not load a legacy workspace or provider.

| Retained surface | Desktop client | Sidecar owner |
| --- | --- | --- |
| Ideas, Charts, Compare, Playbooks | Foundation Ideas clients and retained Parallax API reads | `/engine`, `/market`, `/rs`: TWS data and Python analysis |
| Drawings | `DrawingsLayer`, `useDrawings`, drawings store | `/drawings`: SQLite |
| Local watchlists | Ideas CandidateLists and shared API client | `/watchlist`: SQLite, TWS contract resolution |
| Alerts and saved rules | Ideas Alerts and shared API client | `/triggers`: SQLite rules, TWS bars and ScannerService |
| Plans and Live | Foundation plans/live APIs | `/engine`: PlanEngine, LiveTradeService and TwsEngineOrders |
| Options | `optionsApi` | `/data/options`: TWS chain and quote reads |
| Review | `reviewApi` | `/engine/review`: durable SQLite projection |
| Settings | settings store, `brokerConnectionApi` | `/settings`: SQLite; `/broker`: loopback paper connection |
| Agent | agentApi and foundation dock | `/agent`: approved provider context; separate read-only MCP listener |
| Live data and diagnostics | retained data endpoints and stream protocol | `/data`, `/ws`, `/broker/ws`, `/health`: TWS and SQLite |
| Trusted hold | `/foundation-test` | Browser-only fixture controls |

Client Portal, legacy order dispatch, exclusive mode, and the standalone scanner UI are retired. No SQLite table or stored setting is deleted. Older-trade import is out of scope. Transitive package owners include lightweight-charts for Charts, FastMCP for the separate listener, httpx for provider calls, and PyObjC Security for credential storage; none is invoked against a real broker, provider, or Keychain in acceptance.
