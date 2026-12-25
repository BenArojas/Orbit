"""Separate loopback listener. Its credential never leaves the sidecar runtime."""
import asyncio
import hmac
import secrets
import socket
from contextlib import nullcontext
from dataclasses import dataclass

import httpx
import uvicorn
from starlette.datastructures import Headers
from starlette.responses import JSONResponse


class LocalServer(uvicorn.Server):
    def capture_signals(self):
        return nullcontext()


def _local_http(**options):
    return httpx.AsyncClient(**{**options, "trust_env": False, "follow_redirects": False})


def _authenticated(app, token):
    async def handle(scope, receive, send):
        if scope["type"] == "http":
            headers = Headers(scope=scope)
            supplied = headers.get("authorization", "").encode()
            if headers.get("origin") or not hmac.compare_digest(supplied, f"Bearer {token}".encode()):
                await JSONResponse({"error": "mcp_credential_required"}, status_code=401)(scope, receive, send)
                return
        await app(scope, receive, send)
    return handle


@dataclass(repr=False)
class MCPRuntime:
    url: str
    token: str
    server: LocalServer
    task: asyncio.Task
    listener: socket.socket

    async def call(self, tool_name: str, arguments: dict) -> dict:
        from fastmcp import Client
        from fastmcp.client.transports import StreamableHttpTransport

        transport = StreamableHttpTransport(
            self.url, headers={"Authorization": f"Bearer {self.token}"}, httpx_client_factory=_local_http,
        )
        async with Client(transport, timeout=20) as client:
            return (await client.call_tool(tool_name, arguments)).structured_content

    async def quote(self, symbol: str) -> dict:
        return await self.call("market_quote", {"symbol": symbol})


async def start_mcp(reads):
    from mcp_server import build_mcp

    token = secrets.token_urlsafe(32)
    app = _authenticated(build_mcp(reads).http_app(path="/mcp", stateless_http=True), token)
    listener = socket.socket()
    try:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        url = f"http://127.0.0.1:{listener.getsockname()[1]}/mcp"
        server = LocalServer(uvicorn.Config(app, access_log=False, log_config=None, ws="none",
                                           lifespan="on", timeout_graceful_shutdown=3))
        task = asyncio.create_task(server.serve(sockets=[listener]))
    except (OSError, ValueError):
        listener.close()
        raise
    return MCPRuntime(url, token, server, task, listener)


async def stop_mcp(runtime):
    runtime.server.should_exit = True
    try:
        await runtime.task
    finally:
        runtime.listener.close()
