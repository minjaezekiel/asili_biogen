"""MCP server: expose the whole node to any MCP client.

Claude Desktop, Cursor, Cline and Zed can all drive it.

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
    """Serve the node over MCP on stdio until the client disconnects.

    Writes JSON-RPC to stdout, so nothing else in this process may print
    there. Opens a connection per call because the stdio server is async and
    SQLite objects cannot cross threads.

    Args:
        db: database path, or None for the default node.

    """
    try:
        import mcp.types as types
        from mcp.server import Server
        from mcp.server.stdio import stdio_server
    except ImportError as exc:  # pragma: no cover
        raise SystemExit(
            'the MCP server needs an optional dependency:\n    pip install "asili[mcp]"'
        ) from exc

    import asyncio

    server = Server("asili")

    @server.list_tools()
    async def list_tools():
        """Advertise the catalogue, with schemas generated from signatures."""
        return [types.Tool(**t) for t in services.tool_schemas()]

    @server.call_tool()
    async def call_tool(name: str, arguments: dict):
        """Run one tool and return its JSON result as text content.

        Errors are returned to the model as text rather than raised, so it can
        read the message and correct its call.
        """
        # Everything is inside the guard, opening the database included:
        # a locked or unreadable node must come back to the model as a
        # sentence, not as a transport-level error that ends the session.
        con = None
        try:
            con = store.connect(db)  # per call: stdio server is async
            store.init(con)
            result = services.call(con, name, arguments or {})
            text = json.dumps(result, indent=2, default=str)
        except Exception as exc:  # noqa: BLE001 -- the protocol boundary
            return [
                types.TextContent(
                    type="text", text=f"error: {type(exc).__name__}: {exc}"
                )
            ]
        finally:
            if con is not None:
                con.close()
        return [types.TextContent(type="text", text=text)]

    async def main():
        """Wire the server to stdio and run it."""
        async with stdio_server() as (r, w):
            await server.run(r, w, server.create_initialization_options())

    asyncio.run(main())
