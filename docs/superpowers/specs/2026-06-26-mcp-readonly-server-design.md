# Orbit read-only MCP — current decision

The Phase 7 design supersedes the former FastAPI mount and portfolio flag.
FastMCP uses a separate authenticated `127.0.0.1` listener. Its lifecycle is
owned by the sidecar, but it does not share the sidecar API or credentials.
`market_quote` is registered explicitly. There is no general route adapter,
portfolio read, order tool, or settings mutation.

The product runtime uses the listener internally. The cloud provider receives
validated tool results, never the server address, credentials, or raw API
responses. The position-sharing toggle applies to provider requests, not MCP.
