import asyncio

from mcp import Client

from app.services import agent, mcp_tools


async def test_mcp_discovers_and_calls_registered_tools():
    calls = []

    async def run(name, args):
        calls.append((name, args))
        return {"status": "sent"}

    async with Client(mcp_tools.create_server(run), cache=None) as client:
        tools = (await client.list_tools()).tools
        assert client.protocol_version
        assert "prepare_delivery" in {tool.name for tool in tools}
        assert "share_doc" not in {tool.name for tool in tools}
        assert all("user_id" not in tool.input_schema.get("properties", {}) for tool in tools)
        result = await client.call_tool("send_doc", {"doc_id": 7})
        assert result.structured_content == {"status": "sent"}
    assert calls == [("send_doc", {"doc_id": 7})]


async def test_mcp_rejects_unknown_and_invalid_model_calls():
    calls = []

    async def run(name, args):
        calls.append((name, args))
        return {"status": "sent"}

    async with Client(mcp_tools.create_server(run), cache=None) as client:
        tools = (await client.list_tools()).tools
        schemas = {tool.name: {**tool.input_schema, "additionalProperties": False} for tool in tools}
        assert "unknown tool" in (await agent._call_mcp(client, schemas, "share_doc", "{}"))["error"]
        assert "JSON" in (await agent._call_mcp(client, schemas, "send_doc", "{"))["error"]
        assert "schema" in (await agent._call_mcp(client, schemas, "send_doc", '{"doc_id":"7"}'))["error"]
        assert "schema" in (await agent._call_mcp(client, schemas, "send_doc",
                                                   '{"doc_id":7,"user_id":2}'))["error"]
        invalid = await client.call_tool("send_doc", {"doc_id": "not a number"})
        assert invalid.is_error
    assert not calls


async def test_concurrent_mcp_sessions_keep_host_context_separate():
    calls = []

    async def session(user, chat):
        async def run(name, args):
            await asyncio.sleep(0)
            calls.append((user, chat, name, args))
            return {"chat": chat, "user": user}

        async with Client(mcp_tools.create_server(run), cache=None) as client:
            return (await client.call_tool("send_doc", {"doc_id": 1})).structured_content

    results = await asyncio.gather(session(1, "telegram"), session(2, "whatsapp"))
    assert results == [{"chat": "telegram", "user": 1}, {"chat": "whatsapp", "user": 2}]
    assert {(user, chat) for user, chat, _, _ in calls} == {(1, "telegram"), (2, "whatsapp")}
