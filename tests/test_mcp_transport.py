import asyncio, sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def test_private_stdio_transport():
    async def verify():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "integrations.hermes"],
            env={
                "HERMES_ALLOWED_USER_ID": "owner",
                "HERMES_GATEWAY_OWNER_ID": "unauthorized",
            },
        )
        async with (
            stdio_client(params) as (reader, writer),
            ClientSession(reader, writer) as session,
        ):
            await session.initialize()
            response = await session.list_tools()
            assert len(response.tools) == 9
            assert all(t.inputSchema["type"] == "object" for t in response.tools)
            refused = await session.call_tool("get_digest", {})
            assert refused.isError

    asyncio.run(verify())
