"""
Pepper-specific MCP LangChain client configuration and helpers.
"""

from __future__ import annotations

from sic_framework.mcp.mcp_client import (
    DEFAULT_SSE_MCP_URL,
    ROBOT_STT_CONF_ENV,
    McpClientTransport,
    McpRobotClientConfig,
)
from sic_framework.mcp.naoqi.naoqi_client import (
    NAOQI_MIC_SAMPLE_RATE_HZ,
    NaoqiMcpClient,
    build_google_stt_conf,
    mcp_session_log_dir as pepper_mcp_session_log_dir,
)

MCP_SERVER_MODULE = "sic_framework.mcp.pepper.pepper_mcp_server"
MCP_SERVER_NAME = "pepper"
PEPPER_MIC_SAMPLE_RATE_HZ = NAOQI_MIC_SAMPLE_RATE_HZ

# Shared metadata for spawning or connecting to the Pepper MCP server from demo/agent clients.
PEPPER_MCP_CLIENT = McpRobotClientConfig(
    server_name=MCP_SERVER_NAME,
    mcp_server_module=MCP_SERVER_MODULE,
    robot_display_name="Pepper",
    run_server_command="run-pepper-mcp",
    extra_ip_env_vars=("PEPPER_IP",),
)

CLIENT = NaoqiMcpClient(PEPPER_MCP_CLIENT)

resolve_robot_ip = CLIENT.resolve_robot_ip
require_robot_ip = CLIENT.require_robot_ip
mcp_sse_connection = CLIENT.mcp_sse_connection
mcp_stdio_connection = CLIENT.mcp_stdio_connection
print_mcp_sse_connection_help = CLIENT.print_mcp_sse_connection_help
print_mcp_stdio_spawn_help = CLIENT.print_mcp_stdio_spawn_help

__all__ = [
    "CLIENT",
    "DEFAULT_SSE_MCP_URL",
    "MCP_SERVER_MODULE",
    "MCP_SERVER_NAME",
    "McpClientTransport",
    "PEPPER_MIC_SAMPLE_RATE_HZ",
    "PEPPER_MCP_CLIENT",
    "ROBOT_STT_CONF_ENV",
    "build_google_stt_conf",
    "mcp_sse_connection",
    "mcp_stdio_connection",
    "pepper_mcp_session_log_dir",
    "print_mcp_sse_connection_help",
    "print_mcp_stdio_spawn_help",
    "require_robot_ip",
    "resolve_robot_ip",
]
