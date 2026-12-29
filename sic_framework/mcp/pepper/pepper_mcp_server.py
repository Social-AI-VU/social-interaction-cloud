"""
MCP server for Pepper over SIC: tools for LEDs, TTS, motion, and optional Google STT on the robot mic.

The tools are in ``sic_framework/mcp/naoqi/naoqi_mcp_server.py``, because NAO has the same ones.
"""

from __future__ import annotations

from sic_framework.core.commands import report_connection_error
from sic_framework.devices import Pepper
from sic_framework.mcp.naoqi.naoqi_mcp_server import (
    NaoqiMcpServer,
    run_stdio_client_demo,
)
from sic_framework.mcp.pepper.pepper_client import CLIENT
from sic_framework.mcp.pepper.pepper_expressions import EXPRESSIONS

SERVER = NaoqiMcpServer(client=CLIENT, device_class=Pepper, expressions=EXPRESSIONS)
mcp = SERVER.mcp


@report_connection_error
def main() -> None:
    """
    Entry point for running this module as an MCP server (also exposed as ``run-pepper-mcp``).

    The server can start without connecting to a robot. To connect, call the
    ``connect`` tool, or pass ``--robot-ip`` / set ``ROBOT_IP`` / ``PEPPER_IP`` before
    starting so the first real tool call can resolve the Pepper address.
    """
    SERVER.run()


def main_client_stub() -> None:
    """Spawn this server and call a few tools, by default without a robot."""
    run_stdio_client_demo(CLIENT)


if __name__ == "__main__":
    main()
