"""MCP server settings. Kept free of graph imports so config.py can load it."""

from pydantic import BaseModel, Field


def _default_stop_nodes() -> list[str]:
    # after_sales can write a refund request; a read-only server never enters it.
    return ["after_sales"]


class McpSettings(BaseModel):
    server_name: str = "atlas-support"
    customer_id_env: str = "ATLAS_MCP_CUSTOMER_ID"
    stop_before_nodes: list[str] = Field(default_factory=_default_stop_nodes, min_length=1)
    max_question_chars: int = Field(default=4000, gt=0)
    thread_prefix: str = "mcp"
    eval_call_timeout_s: float = Field(default=300, gt=0)
    unsupported_reply: str = (
        "Refunds, returns and exchanges are not available through this read-only connector. "
        "Please use the Atlas chat page."
    )
