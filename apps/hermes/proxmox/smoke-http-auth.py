"""Run the post-merge G2 authenticated MCP smoke test inside the MCP Pod."""
import asyncio
import os

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp_types import PaginatedRequestParams


async def main():
    token = os.environ["HERMES_PROXMOX_MCP_TOKEN"]
    if len(token) != 64 or any(c not in "0123456789abcdef" for c in token):
        raise ValueError("MCP token must be 64 lowercase hex characters")
    headers = {
        "Authorization": f"Bearer {token}",
        "Host": "hermes-proxmox-mcp.hermes.svc.cluster.local:8811",
    }
    async with httpx2.AsyncClient(
        headers=headers, timeout=httpx2.Timeout(30, read=60), trust_env=False
    ) as http:
        async with streamable_http_client(
            "http://127.0.0.1:8811/mcp", http_client=http
        ) as (read, write):
            async with ClientSession(read, write, read_timeout_seconds=60) as session:
                await session.initialize()
                count = 0
                names = set()
                cursor = None
                while True:
                    page = await session.list_tools(params=PaginatedRequestParams(cursor=cursor))
                    for tool in page.tools:
                        if tool.annotations is None or tool.annotations.read_only_hint is not True:
                            raise RuntimeError("A discovered tool is not explicitly read-only")
                        names.add(tool.name)
                        count += 1
                    cursor = page.next_cursor
                    if cursor is None:
                        break
                if "list_nodes" not in names:
                    raise RuntimeError("list_nodes is missing from the read-only tool surface")
                result = await session.call_tool("list_nodes", {})
                if result.is_error:
                    raise RuntimeError("list_nodes returned an MCP tool error; response omitted")
                print(f"PASS: initialize; {count} tools all read-only; list_nodes; Service Host header")


if __name__ == "__main__":
    asyncio.run(main())
