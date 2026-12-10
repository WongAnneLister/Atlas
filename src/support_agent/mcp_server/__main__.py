"""Run the read-only MCP server over stdio: `python -m support_agent.mcp_server`."""

from __future__ import annotations

import argparse
import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager

from mcp.server.mcpserver import MCPServer

from support_agent.config import Settings, get_settings
from support_agent.graph.build import build_graph
from support_agent.graph.deps import GraphDeps
from support_agent.mcp_server.server import build_server
from support_agent.mcp_server.tools import AtlasTools

logger = logging.getLogger(__name__)


def read_only_settings(settings: Settings) -> Settings:
    """Turn off every graph write that is not the reply itself."""
    copy = settings.model_copy(deep=True)
    copy.memory.long_term.enabled = False
    copy.handoff.queue_enabled = False
    copy.handoff.human_mode_enabled = False
    copy.online_eval.enabled = False
    # The after-sales node is never entered here, so answer the other parts of a mixed question.
    copy.planning.defer_after_sales_parts = True
    # Each call uses a fresh thread that is deleted afterwards; nothing needs to persist.
    copy.graph.checkpoint_backend = "memory"
    return copy


def resolve_customer(cli_value: str | None, settings: Settings) -> str:
    value = (cli_value or os.getenv(settings.mcp.customer_id_env) or "").strip()
    if not value:
        raise SystemExit(f"Set --customer-id or {settings.mcp.customer_id_env}")
    return value


@contextmanager
def open_server(customer_id: str, settings: Settings) -> Iterator[MCPServer]:
    """The dependency owner stays open for as long as the server runs."""
    with GraphDeps(settings) as deps:
        orders = deps.guarded_orders()
        if not orders.customer_exists(customer_id):
            raise SystemExit("Unknown customer id; the MCP server did not start")
        tools = AtlasTools(build_graph(deps), orders, customer_id, settings.mcp)
        yield build_server(tools, settings.mcp)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--customer-id", help="the one customer this server acts for")
    args = parser.parse_args(argv)
    # stdout carries the MCP protocol, so logs must go to stderr only.
    logging.basicConfig(level=logging.INFO)
    settings = read_only_settings(get_settings())
    customer_id = resolve_customer(args.customer_id, settings)
    with open_server(customer_id, settings) as server:
        logger.info("Atlas MCP server ready (stdio)")
        server.run("stdio")


if __name__ == "__main__":
    main()
