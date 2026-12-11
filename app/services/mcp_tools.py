from collections.abc import Awaitable, Callable
from typing import Annotated, Literal

from mcp.server import MCPServer
from pydantic import Field


ToolHandler = Callable[[str, dict], Awaitable[dict]]
DocType = Literal["bill", "id", "ticket", "certificate", "receipt", "contract", "medical", "other"]


def create_server(run: ToolHandler) -> MCPServer:
    server = MCPServer("DocVault")

    @server.tool()
    async def search_docs(query: str, doc_type: DocType | None = None,
                          date_from: Annotated[str, Field(description="Earliest date, YYYY-MM-DD")] = "",
                          date_to: Annotated[str, Field(description="Latest date, YYYY-MM-DD")] = "",
                          location: Annotated[str, Field(description="Drive folder path")] = "") -> dict[str, object]:
        """Search the user's saved documents. Use before selecting a document."""
        return await run("search_docs", {"query": query, "doc_type": doc_type, "date_from": date_from,
                                         "date_to": date_to, "location": location})

    @server.tool()
    async def send_doc(doc_id: int) -> dict[str, object]:
        """Send a document file to the user in this chat, not to another person."""
        return await run("send_doc", {"doc_id": doc_id})

    @server.tool()
    async def read_doc(doc_id: int) -> dict[str, object]:
        """Read a document's text to answer a question about its contents."""
        return await run("read_doc", {"doc_id": doc_id})

    @server.tool()
    async def list_recent(limit: Annotated[int, Field(ge=1, le=10)] = 5) -> dict[str, object]:
        """List the user's most recently saved documents."""
        return await run("list_recent", {"limit": limit})

    @server.tool()
    async def save_bundle(name: str, doc_ids: list[int]) -> dict[str, object]:
        """Save or replace a named set of the user's documents."""
        return await run("save_bundle", {"name": name, "doc_ids": doc_ids})

    @server.tool()
    async def send_bundle(name: str) -> dict[str, object]:
        """Send every document in a saved bundle to the user in this chat."""
        return await run("send_bundle", {"name": name})

    @server.tool()
    async def list_bundles() -> dict[str, object]:
        """List the user's saved bundles."""
        return await run("list_bundles", {})

    @server.tool()
    async def rename_doc(doc_id: int, new_title: str) -> dict[str, object]:
        """Rename one of the user's documents."""
        return await run("rename_doc", {"doc_id": doc_id, "new_title": new_title})

    @server.tool()
    async def delete_doc(doc_id: int) -> dict[str, object]:
        """Start deleting a document; the user must confirm separately."""
        return await run("delete_doc", {"doc_id": doc_id})

    @server.tool()
    async def move_doc(doc_id: int, location: str) -> dict[str, object]:
        """Move a document to a named Google Drive folder path."""
        return await run("move_doc", {"doc_id": doc_id, "location": location})

    @server.tool()
    async def prepare_delivery(method: Literal["email", "drive"],
                               recipient: Annotated[str, Field(description="One recipient's email address")],
                               doc_ids: Annotated[list[int], Field(min_length=1, max_length=10)],
                               subject: Annotated[str, Field(description="Email subject; empty for Drive")],
                               message: Annotated[str, Field(description="Draft message for approval")],
                               role: Literal["reader", "commenter"]) -> dict[str, object]:
        """Preview an email or Drive sharing draft; never send or approve it."""
        return await run("prepare_delivery", {"method": method, "recipient": recipient, "doc_ids": doc_ids,
                                              "subject": subject, "message": message, "role": role})

    return server
