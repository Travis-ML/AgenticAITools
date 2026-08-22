"""stdio MCP server exposing WebSearch and WebFetch.

Claude Code namespaces MCP tools as ``mcp__<server>__<tool>``. Name the server
``web`` in .mcp.json and the agent sees ``mcp__web__WebSearch`` and
``mcp__web__WebFetch`` — as close to the native names as the protocol permits.

Errors are returned as tool results with ``isError=True`` rather than raised,
so the agent gets an actionable message it can recover from instead of a
protocol-level failure.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys

from mcp.server import Server
from mcp.server.models import InitializationOptions
from mcp.server.stdio import stdio_server
from mcp.types import ServerCapabilities, TextContent, Tool, ToolsCapability

from . import config as cfg
from .descriptions import (
    WEBFETCH_SCHEMA,
    WEBSEARCH_SCHEMA,
    webfetch_description,
    websearch_description,
)
from .security import DomainBlockedError, URLValidationError
from .webfetch import WebFetcher
from .websearch import SearchError, SearxngSearcher

# stderr only: anything on stdout corrupts the JSON-RPC stream.
logging.basicConfig(
    stream=sys.stderr,
    level=os.environ.get("WEB_TOOLS_LOG_LEVEL", "WARNING").upper(),
    format="%(levelname)s web-tools: %(message)s",
)
log = logging.getLogger(__name__)

SERVER_NAME = "web"
SERVER_VERSION = "1.0.0"


def build_server(config: cfg.Config | None = None) -> Server:
    config = config or cfg.load()
    searcher = SearxngSearcher(config)
    fetcher = WebFetcher(config)
    server: Server = Server(SERVER_NAME)

    @server.list_tools()
    async def list_tools() -> list[Tool]:
        concise = config.concise_descriptions
        return [
            Tool(
                name="WebSearch",
                description=websearch_description(concise),
                inputSchema=WEBSEARCH_SCHEMA,
                annotations={
                    "title": "Web Search",
                    "readOnlyHint": True,
                    "openWorldHint": True,
                },
            ),
            Tool(
                name="WebFetch",
                description=webfetch_description(concise, config.cache_ttl),
                inputSchema=WEBFETCH_SCHEMA,
                annotations={
                    "title": "Web Fetch",
                    "readOnlyHint": True,
                    "openWorldHint": True,
                },
            ),
        ]

    @server.call_tool()
    async def call_tool(name: str, arguments: dict) -> list[TextContent]:
        try:
            if name == "WebSearch":
                text, _meta = await asyncio.to_thread(
                    searcher.search,
                    (arguments or {}).get("query", ""),
                    (arguments or {}).get("allowed_domains"),
                    (arguments or {}).get("blocked_domains"),
                )
                return [TextContent(type="text", text=text)]

            if name == "WebFetch":
                args = arguments or {}
                url = args.get("url", "")
                prompt = args.get("prompt", "")
                if not prompt:
                    raise ValueError(
                        "Error: Missing prompt. Describe what information you "
                        "want extracted from the page."
                    )
                text, _meta = await asyncio.to_thread(
                    fetcher.fetch_and_apply, url, prompt
                )
                return [TextContent(type="text", text=text)]

            raise ValueError(f"Error: Unknown tool {name!r}")

        except (
            SearchError,
            URLValidationError,
            DomainBlockedError,
            ValueError,
        ) as exc:
            return [TextContent(type="text", text=str(exc))]
        except Exception as exc:  # noqa: BLE001 - surface everything to the agent
            log.exception("tool %s failed", name)
            return [
                TextContent(
                    type="text",
                    text=f"Error: {name} failed unexpectedly: "
                    f"{type(exc).__name__}: {exc}",
                )
            ]

    return server


async def _run() -> None:
    server = build_server()
    options = InitializationOptions(
        server_name=SERVER_NAME,
        server_version=SERVER_VERSION,
        capabilities=ServerCapabilities(tools=ToolsCapability(listChanged=False)),
    )
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, options)


def main() -> None:
    try:
        asyncio.run(_run())
    except KeyboardInterrupt:  # pragma: no cover
        pass


if __name__ == "__main__":
    main()
