"""Agent half: Theta Edge Node status, control, wallet and sweep tools."""

from __future__ import annotations

from . import schemas, tools


def register(ctx) -> None:
    ctx.register_tool(
        name="theta_node_status",
        toolset="theta_edge_node",
        schema=schemas.THETA_NODE_STATUS,
        handler=tools.theta_node_status,
    )
    ctx.register_tool(
        name="theta_wallet_address",
        toolset="theta_edge_node",
        schema=schemas.THETA_WALLET_ADDRESS,
        handler=tools.theta_wallet_address,
    )
    ctx.register_tool(
        name="theta_node_control",
        toolset="theta_edge_node",
        schema=schemas.THETA_NODE_CONTROL,
        handler=tools.theta_node_control,
    )
    ctx.register_tool(
        name="theta_wallet_send",
        toolset="theta_edge_node",
        schema=schemas.THETA_WALLET_SEND,
        handler=tools.theta_wallet_send,
    )
    ctx.register_tool(
        name="theta_tec_sweep",
        toolset="theta_edge_node",
        schema=schemas.THETA_TEC_SWEEP,
        handler=tools.theta_tec_sweep,
    )
