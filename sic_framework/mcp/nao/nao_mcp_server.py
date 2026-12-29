"""
MCP server for NAO over SIC: tools for LEDs, TTS, motion, and optional Google STT on the robot mic.

The tools that NAO shares with Pepper are in ``sic_framework/mcp/naoqi/naoqi_mcp_server.py``.
"""

from __future__ import annotations

from typing import Optional

from sic_framework.core.commands import report_connection_error
from sic_framework.devices import Nao
from sic_framework.mcp.nao.nao_client import CLIENT
from sic_framework.mcp.nao.nao_expressions import EXPRESSIONS
from sic_framework.mcp.naoqi.naoqi_mcp_server import (
    NaoqiMcpServer,
    run_stdio_client_demo,
)


class NaoMCPServer(NaoqiMcpServer):
    """
    MCP server for the NAO, with the older names of two tools and arguments.
    """

    TOOLS = NaoqiMcpServer.TOOLS + ("shutdown_nao",)

    def connect(
        self, robot_ip: Optional[str] = None, nao_ip: Optional[str] = None
    ) -> str:
        """
        One-time connection setup to the robot.

        If `robot_ip` is omitted, the address in the settings of the server is used.

        `nao_ip` is supported for backward compatibility and is treated as `robot_ip`
        if `robot_ip` is not provided.
        """
        return super().connect(robot_ip or nao_ip)

    def shutdown_nao(self) -> str:
        """
        Backward-compatible alias for `shutdown_robot`.
        """
        return self.shutdown_robot()


SERVER = NaoMCPServer(client=CLIENT, device_class=Nao, expressions=EXPRESSIONS)
mcp = SERVER.mcp


@report_connection_error
def main() -> None:
    """
    Entry point for running this module as an MCP server (also exposed as ``run-nao-mcp``).

    The server can start without connecting to a robot. To connect, call the
    ``connect`` tool, or pass ``--robot-ip`` / set ``ROBOT_IP`` / ``NAO_IP`` before
    starting so the first real tool call can resolve the NAO address.
    """
    SERVER.run()


def main_client_stub() -> None:
    """Spawn this server and call a few tools, by default without a robot."""
    run_stdio_client_demo(CLIENT)


if __name__ == "__main__":
    main()
