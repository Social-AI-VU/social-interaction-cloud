"""
MCP client helpers for robots that run NAOqi (NAO and Pepper).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from sic_framework.mcp import mcp_client
from sic_framework.mcp.mcp_client import McpRobotClientConfig

# The microphones of NAO and Pepper are fixed at 16 kHz; must match GoogleSpeechToTextConf.sample_rate_hertz.
NAOQI_MIC_SAMPLE_RATE_HZ = 16000


def build_google_stt_conf(
    *,
    google_keyfile: str,
    language: str = "en-US",
    sample_rate_hertz: int = NAOQI_MIC_SAMPLE_RATE_HZ,
    interim_results: bool = False,
    timeout: float = 20.0,
) -> dict[str, Any]:
    """
    Build a JSON-serializable Google STT config for the MCP server subprocess.

    Passed via ``SIC_ROBOT_STT_CONF`` when spawning stdio MCP.
    """
    # Embed credentials in JSON so the subprocess never needs the client's filesystem path.
    with open(google_keyfile, encoding="utf-8") as f:
        keyfile_json = json.load(f)
    return {
        "keyfile_json": keyfile_json,
        "sample_rate_hertz": sample_rate_hertz,
        "language": language,
        "interim_results": interim_results,
        "timeout": timeout,
    }


def mcp_session_log_dir(*, caller_file: str) -> str:
    """
    Return the default SIC log directory for MCP demo clients, and create it if needed.
    """
    root = Path(caller_file).resolve().parent.parent.parent
    log_dir = root / "logs" / "mcp"
    log_dir.mkdir(parents=True, exist_ok=True)
    return str(log_dir)


class NaoqiMcpClient:
    """
    The functions of :mod:`sic_framework.mcp.mcp_client`, with the settings of one robot filled in.

    :param config: Settings of the robot.
    """

    def __init__(self, config: McpRobotClientConfig):
        self.config = config

    def resolve_robot_ip(self, robot_ip: Optional[str] = None) -> Optional[str]:
        """Return the given IP address, or the one in the environment. None if there is none."""
        return mcp_client.resolve_robot_ip(
            robot_ip, extra_ip_env_vars=self.config.extra_ip_env_vars
        )

    def require_robot_ip(self, robot_ip: Optional[str] = None) -> str:
        """Like :meth:`resolve_robot_ip`, but raises an error if there is no IP address."""
        return mcp_client.require_robot_ip(
            robot_ip,
            extra_ip_env_vars=self.config.extra_ip_env_vars,
            robot_display_name=self.config.robot_display_name,
        )

    def mcp_sse_connection(self, *, url: str) -> dict[str, dict[str, Any]]:
        """Return the connection settings for a server that is already running."""
        return mcp_client.mcp_sse_connection(
            server_name=self.config.server_name, url=url
        )

    def mcp_stdio_connection(
        self,
        *,
        robot_ip: Optional[str],
        server_stub: bool,
        extra_server_args: list[str],
        log_dir: Optional[str] = None,
        stt_conf: Optional[dict[str, Any]] = None,
    ) -> dict[str, dict[str, Any]]:
        """Return the connection settings to start the server as a subprocess."""
        return mcp_client.mcp_stdio_connection(
            config=self.config,
            robot_ip=robot_ip,
            server_stub=server_stub,
            extra_server_args=extra_server_args,
            log_dir=log_dir,
            stt_conf=stt_conf,
        )

    def print_mcp_sse_connection_help(
        self,
        *,
        url: str,
        exc: BaseException,
        user_supplied_url: bool,
        extra_hint: str = "",
    ) -> None:
        """Explain in the terminal why the connection to a running server failed."""
        mcp_client.print_mcp_sse_connection_help(
            config=self.config,
            url=url,
            exc=exc,
            user_supplied_url=user_supplied_url,
            extra_hint=extra_hint,
        )

    def print_mcp_stdio_spawn_help(
        self, exc: BaseException, *, extra_lines: str = ""
    ) -> None:
        """Explain in the terminal why the server subprocess failed."""
        mcp_client.print_mcp_stdio_spawn_help(
            exc, config=self.config, extra_lines=extra_lines
        )
