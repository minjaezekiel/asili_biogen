"""MCP server. Any MCP client -- Claude Desktop, Cursor, Cline, Zed -- can
drive the whole node through it.

Optional extra:  pip install "asili[mcp]"
Run:             asili mcp

ponytail: a ~60-line adapter over services.CATALOGUE, exactly as
docs/02-architecture.md requires. No logic here. Adding a tool to services.py
exposes it over MCP with no change to this file.
"""

from __future__ import annotations

import json

from . import services, store


def run(db=None) -> None:
    try:
        import mcp.types as types
        from mcp.server import Server
        from mcp.server.stdio import stdio_server
    except ImportError as exc:                       # pragma: no cover
        raise SystemExit(
            'the MCP server needs an optional dependency:\n'
            '    pip install "asili[mcp]"'
        ) from exc

    import asyncio

    server = Server("asili")

    @server.list_tools()
    async def list_tools():
        return [types.Tool(**t) for t in services.tool_schemas()]

    @server.call_tool()
    async def call_tool(name: str, arguments: dict):
        from .web import call_tool as dispatch
        con = store.connect(db)          # per call: stdio server is async
        store.init(con)
        try:
            result = dispatch(con, name, arguments or {})
        except Exception as exc:
            return [types.TextContent(type="text", text=f"error: {exc}")]
        finally:
            con.close()
        return [types.TextContent(
            type="text", text=json.dumps(result, indent=2, default=str))]

    async def main():
        async with stdio_server() as (r, w):
            await server.run(r, w, server.create_initialization_options())

    asyncio.run(main())
