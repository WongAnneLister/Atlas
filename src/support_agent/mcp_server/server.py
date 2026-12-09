"""Register the read-only tools on an MCP server."""

from __future__ import annotations

from pathlib import Path

from anyio import to_thread
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from support_agent.mcp_server.models import OrderList, OrderStatusReply, SupportReply
from support_agent.mcp_server.settings import McpSettings
from support_agent.mcp_server.tools import AtlasTools, InvalidQuestion
from support_agent.orders.models import OrderNotFound

INSTRUCTIONS = (Path(__file__).with_name("instructions.md")).read_text(encoding="utf-8")
# No tool changes state outside its own call, and none reaches beyond Atlas's own data.
READ_ONLY = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)


def build_server(tools: AtlasTools, settings: McpSettings) -> MCPServer:
    server = MCPServer(name=settings.server_name, instructions=INSTRUCTIONS)

    @server.tool(annotations=READ_ONLY)
    async def ask_support(question: str) -> SupportReply:
        """Ask Atlas a customer-service question. The reply is cited, or it is a handoff."""
        try:
            return await to_thread.run_sync(tools.ask_support, question)
        except InvalidQuestion as error:
            raise ToolError(str(error)) from error

    @server.tool(annotations=READ_ONLY)
    async def list_my_orders() -> OrderList:
        """List the signed-in customer's most recent orders."""
        return await to_thread.run_sync(tools.list_my_orders)

    @server.tool(annotations=READ_ONLY)
    async def get_order_status(order_id: str) -> OrderStatusReply:
        """Show one of the signed-in customer's orders with its shipment tracking."""
        try:
            return await to_thread.run_sync(tools.get_order_status, order_id)
        except OrderNotFound as error:
            raise ToolError("Order not found for this customer.") from error

    return server
