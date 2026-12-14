# Orbit privacy

Orbit keeps its database, trading engine, guardrails, and trade records on the
device. The optional agent is not required to use Ideas, Plans, Live, or alerts.

| Data | What Orbit does |
|---|---|
| API keys | Stores OpenAI, OpenRouter, and Vercel AI Gateway keys in separate macOS Keychain entries, not in SQLite or browser storage. A key is used only to authenticate to its own service. You can remove it in Settings. |
| Agent messages and screenshots | Sends text and chart images only when you explicitly submit them. The selected service and, for gateways, the model host may receive them. Images are not saved by Orbit. Crop account details before sending a screenshot. |
| Holdings and P&L | Off by default and reset when you change the provider or model. If enabled in Settings, Orbit can send symbols, quantities, and P&L without account numbers, balances, or credentials. Turning it off affects new requests; it cannot retract data already sent. It does not redact financial details you type or attach yourself. |
| Memory | Level 0 sends no trade history. Level 1 (default) sends computed closed-trade counts, win rates, and average R by playbook. Review shows the payload. Orbit does not send individual fills or notes as memory. |
| MCP | Separate authenticated loopback listener for market quotes. It never exposes holdings, broker sessions, order actions, settings, or credentials. |
| Comparison challenges (disabled) | Live comparison model requests remain disabled in production (`POST /agent/comparison/challenge` returns `unavailable/disabled` before reading Keychain or evidence). Simulated tests send only categorical aliases (`A`/`B`/`C`), verified fact relations, coverage codes, and option IDs (`O1`–`O4`) with zero symbols, prices, dates, source flags, account IDs, or private notes. |

The selected API or gateway may charge separately from any subscription.
Orbit checks active model retirement and readiness locally in `GET /agent/status`
without contacting a provider, and never switches models or reroutes a failed
request to another configured connection automatically.
For direct OpenAI requests Orbit sets `store: false`. For OpenRouter it requests
`data_collection: deny`. Neither is a promise of zero retention. See
[OpenAI API data controls](https://platform.openai.com/docs/guides/your-data),
[OpenRouter data collection](https://openrouter.ai/docs/guides/privacy/data-collection),
and [Vercel AI Gateway data controls](https://vercel.com/docs/ai-gateway/security-and-compliance/zdr).
Codex and Antigravity plan sign-ins are not available until OS-level sandbox
tests prove isolation from IBKR, the sidecar, Orbit files, and other programs.
