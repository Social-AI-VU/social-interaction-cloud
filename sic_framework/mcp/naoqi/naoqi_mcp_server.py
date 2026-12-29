"""
MCP server for robots that run NAOqi (NAO and Pepper): tools for LEDs, speech, sound and expressions.

The robot modules, such as ``nao_mcp_server.py``, make one :class:`NaoqiMcpServer` for their robot.
"""

from __future__ import annotations

import argparse
import asyncio
import inspect
import json
import os
import sys
import time
import wave
from typing import Any, Callable, Optional

from mcp.server.fastmcp import FastMCP

from sic_framework.core.message_python2 import AudioRequest
from sic_framework.core.sic_redis import SICRedisConnectionError
from sic_framework.core.utils import extract_google_stt_transcript
from sic_framework.devices.common_naoqi.naoqi_leds import NaoFadeRGBRequest
from sic_framework.devices.common_naoqi.naoqi_text_to_speech import (
    NaoqiTextToSpeechRequest,
)
from sic_framework.mcp.mcp_client import PRIMARY_ROBOT_IP_ENV, read_stt_conf_env
from sic_framework.mcp.mcp_server import (
    SICMcpServer,
    call_tool_text,
    log_server_message,
    run_mcp_server,
)
from sic_framework.mcp.naoqi.naoqi_client import NaoqiMcpClient
from sic_framework.mcp.naoqi.naoqi_expressions import NaoqiExpressions

LISTEN_REQUEST_TIMEOUT_S = 25.0

COLORS = {
    "red": (1.0, 0.0, 0.0),
    "green": (0.0, 1.0, 0.0),
    "blue": (0.0, 0.0, 1.0),
    "yellow": (1.0, 1.0, 0.0),
    "cyan": (0.0, 1.0, 1.0),
    "magenta": (1.0, 0.0, 1.0),
    "white": (1.0, 1.0, 1.0),
    "orange": (1.0, 0.5, 0.0),
    "purple": (0.5, 0.0, 0.5),
    "pink": (1.0, 0.75, 0.8),
    "off": (0.0, 0.0, 0.0),
}


def _create_google_stt(data: dict, microphone: Any) -> Any:
    """Start Google STT on the microphone of the robot."""
    # Not at the top of the file, because the extra [mcp] does not install the Google package.
    from sic_framework.services.google_stt.google_stt import (
        GoogleSpeechToText,
        GoogleSpeechToTextConf,
    )

    keyfile_json = data.get("keyfile_json")
    if keyfile_json is None:
        keyfile_path = data.get("google_keyfile")
        if not keyfile_path:
            raise ValueError(
                "STT config must include 'keyfile_json' or 'google_keyfile'."
            )
        with open(str(keyfile_path), encoding="utf-8") as f:
            keyfile_json = json.load(f)
    conf = GoogleSpeechToTextConf(
        keyfile_json=keyfile_json,
        sample_rate_hertz=int(data.get("sample_rate_hertz", 16000)),
        language=str(data.get("language", "en-US")),
        interim_results=bool(data.get("interim_results", False)),
        timeout=data.get("timeout"),
        model=str(data.get("model", "long")),
    )
    return GoogleSpeechToText(conf=conf, input_source=microphone)


class NaoqiMcpApplication(SICMcpServer):
    """
    Minimal SIC application that owns the robot device and the optional Google STT.

    :param robot_name: Name of the robot in log messages.
    :param device_class: ``Nao`` or ``Pepper``.
    :param robot_ip: IP address of the robot.
    :param stub: If True, do not connect to a robot.
    :param stt_conf: Settings of Google STT, or None to leave it out.
    """

    def __init__(
        self,
        *,
        robot_name: str,
        device_class: Callable[..., Any],
        robot_ip: str,
        stub: bool = False,
        stt_conf: Optional[dict] = None,
    ):
        super().__init__()
        self.robot_ip = robot_ip
        self.robot: Any = None
        self.stt: Any = None

        if stub:
            self.logger.info(
                "STUB mode active. Skipping %s device initialization.", robot_name
            )
            return

        self.logger.info("Initializing %s robot at %s...", robot_name, robot_ip)
        self.robot = device_class(ip=robot_ip)

        if stt_conf:
            # Single mic owner in this process avoids ALAudioDevice singleton conflicts on the robot.
            self.stt = _create_google_stt(stt_conf, self.robot.mic)
            self.logger.info("Google STT bound to the %s microphone.", robot_name)

        self.logger.info("%s MCP application setup complete.", robot_name)


class NaoqiMcpServer:
    """
    MCP server with the tools for one robot. There is one per process.

    The docstrings of the tools are what a language model reads to choose a tool.

    :param client: Settings of the robot, shared with the clients.
    :param device_class: ``Nao`` or ``Pepper``.
    :param expressions: The expressions that the robot can play.
    """

    # Names of the methods that are MCP tools. A subclass can add its own.
    TOOLS: tuple[str, ...] = (
        "listen_for_speech",
        "connect",
        "set_eye_color_rgb",
        "set_eye_color_name",
        "play_audio",
        "get_expressions",
        "play_expression",
        "say_text",
        "shutdown_robot",
    )

    def __init__(
        self,
        *,
        client: NaoqiMcpClient,
        device_class: Callable[..., Any],
        expressions: NaoqiExpressions,
    ):
        self.client = client
        self.robot_name = client.config.robot_display_name
        self.device_class = device_class
        self.expressions = expressions
        self.app: Optional[NaoqiMcpApplication] = None
        self.stub = False
        # Read from the environment in _configure(); used at the first connection.
        self.stt_conf: Optional[dict] = None
        # json_response=True returns structured tool results for LangChain and other MCP clients.
        self.mcp = FastMCP(f"{self.robot_name} MCP Server", json_response=True)
        for name in self.TOOLS:
            tool = getattr(self, name)
            self.mcp.add_tool(tool, name=name, description=inspect.getdoc(tool))

    # ---------------------------------------------------------------- helpers

    def _log(self, message: str) -> None:
        """Write to the log file, because stdout is for the MCP messages."""
        log_server_message(f"{self.robot_name} MCP: {message}", app=self.app)

    def _stub_result(self, action: str) -> str:
        """Log what would happen with a robot, and return it as the result of the tool."""
        self._log(f"[STUB] {action}")
        return f"STUB: {action}"

    def _ensure_connected(self, robot_ip: Optional[str] = None) -> NaoqiMcpApplication:
        """
        Connect to the robot if that was not done yet, and return the application.

        :param robot_ip: IP address. By default the one in the environment.
        """
        if self.app is not None:
            return self.app

        if self.stub:
            # Stub skips hardware and STT so agents can be tested without Redis or a robot.
            ip = self.client.resolve_robot_ip(robot_ip) or "stub"
        else:
            ip = self.client.require_robot_ip(robot_ip)
            os.environ[PRIMARY_ROBOT_IP_ENV] = ip  # for a new connection after a shutdown
        self.app = NaoqiMcpApplication(
            robot_name=self.robot_name,
            device_class=self.device_class,
            robot_ip=ip,
            stub=self.stub,
            stt_conf=self.stt_conf,
        )
        return self.app

    def _set_leds(
        self, color: str, r: float, g: float, b: float, duration: float, led_group: str
    ) -> str:
        app = self._ensure_connected()
        action = f"{led_group} to {color} over {duration:.2f}s."
        if self.stub:
            return self._stub_result(f"Would set {action}")
        try:
            app.robot.leds.request(
                NaoFadeRGBRequest(name=led_group, r=r, g=g, b=b, duration=duration)
            )
            app.logger.info("Set %s", action)
            return f"Set {action}"
        except Exception as exc:
            app.logger.error("Failed to set eye color: %r", exc)
            return f"ERROR: Failed to set eye color: {exc!r}"

    # ---------------------------------------------------------------- tools

    def listen_for_speech(self) -> str:
        """
        Block until the user speaks to the robot, and return what was said.

        The result is empty if nobody spoke. Works only if the client started this server with
        settings for speech recognition.
        """
        if self.stub:
            self._stub_result("listen_for_speech")
            time.sleep(1)  # so that a client that keeps listening does not run at full speed
            return ""

        app = self._ensure_connected()
        if app.stt is None:
            return (
                "ERROR: Google STT is not configured. "
                "Spawn the MCP server with SIC_ROBOT_STT_CONF set (voice client does this automatically)."
            )
        from sic_framework.services.google_stt.google_stt import GetStatementRequest

        try:
            result = app.stt.request(
                GetStatementRequest(), timeout=LISTEN_REQUEST_TIMEOUT_S
            )
        except TimeoutError:
            # Empty string means "no utterance" so the voice client can keep polling listen_for_speech.
            return ""
        except Exception as exc:
            app.logger.error("listen_for_speech failed: %r", exc)
            return f"ERROR: listen_for_speech failed: {exc!r}"

        transcript = (extract_google_stt_transcript(result) or "").strip()
        if transcript:
            app.logger.info("[heard] %s", transcript)
        return transcript

    def connect(self, robot_ip: Optional[str] = None) -> str:
        """
        One-time connection setup to the robot.

        If `robot_ip` is omitted, the address in the settings of the server is used.
        """
        app = self._ensure_connected(robot_ip)
        if self.stub:
            return self._stub_result(
                f"Would connect to {self.robot_name} at {robot_ip or app.robot_ip}."
            )
        return f"Connected to {self.robot_name} at {app.robot_ip}."

    def set_eye_color_rgb(
        self,
        r: float,
        g: float,
        b: float,
        duration: float = 0.0,
        led_group: str = "FaceLeds",
    ) -> str:
        """
        Set the eye LEDs of the robot to a specific RGB color.

        - `r`, `g`, `b` should be floats between 0.0 and 1.0.
        - `duration` is the fade duration in seconds (0 for instant change).
        - `led_group` defaults to "FaceLeds" which controls both eyes.
        """
        color = f"RGB ({r:.3f}, {g:.3f}, {b:.3f})"
        return self._set_leds(color, r, g, b, duration, led_group)

    def set_eye_color_name(
        self, color_name: str, duration: float = 0.0, led_group: str = "FaceLeds"
    ) -> str:
        """
        Set the eye LEDs of the robot to a named color.

        Supported colors include: red, green, blue, yellow, cyan, magenta,
        white, orange, purple, pink, and off. Unknown names default to white.
        """
        r, g, b = COLORS.get(color_name.strip().lower(), COLORS["white"])
        color = f"'{color_name}' (RGB {r:.3f}, {g:.3f}, {b:.3f})"
        return self._set_leds(color, r, g, b, duration, led_group)

    def play_audio(self, wav_path: str) -> str:
        """
        Play a local WAV file through the speakers of the robot.

        The file must be on the computer of this server, with one channel and 16-bit samples.
        """
        if not wav_path:
            return "ERROR: wav_path must be a non-empty string."

        app = self._ensure_connected()
        path = os.path.expanduser(wav_path)
        if not os.path.isfile(path):
            return f"ERROR: WAV file not found: {path}"

        try:
            with wave.open(path, "rb") as wf:
                channels = wf.getnchannels()
                sample_width = wf.getsampwidth()
                sample_rate = wf.getframerate()
                frames = wf.readframes(wf.getnframes())

            if channels != 1:
                return f"ERROR: WAV must be mono (1 channel). Got {channels} channels."
            if sample_width != 2:
                return f"ERROR: WAV must be 16-bit PCM (sample width 2). Got {sample_width}."

            if self.stub:
                return self._stub_result(
                    f"Would play '{os.path.basename(path)}' at {sample_rate} Hz ({len(frames)} bytes)."
                )

            app.robot.speaker.request(
                AudioRequest(sample_rate=sample_rate, waveform=frames)
            )
            app.logger.info(
                "Played WAV '%s' at %d Hz (%d bytes).", path, sample_rate, len(frames)
            )
            return f"Playing '{os.path.basename(path)}' at {sample_rate} Hz."
        except Exception as exc:
            app.logger.error("Failed to play WAV '%s': %r", path, exc)
            return f"ERROR: Failed to play WAV: {exc!r}"

    def get_expressions(self) -> str:
        """
        Return a JSON catalog of expressions this robot can play.

        Use the id field of each entry as expression_id in play_expression.
        The catalog includes the play_expression parameter schema (required/optional
        fields differ per robot; the optional speed applies only to postures).
        """
        return self.expressions.get_json()

    def play_expression(self, expression_id: str, speed: Optional[float] = None) -> str:
        """
        Play a predefined expression (posture or animation) on the robot.

        Call get_expressions() first to list valid expression_id values and defaults.
        For postures, speed (0.0-1.0) overrides the catalog default transition speed.
        """
        if not expression_id.strip():
            return "ERROR: expression_id must be a non-empty string."

        app = self._ensure_connected()
        try:
            return self.expressions.play(
                app.robot,
                expression_id.strip(),
                speed=speed,
                stub=self.stub,
                logger=app.logger,
            )
        except KeyError as exc:
            return f"ERROR: {exc}"
        except Exception as exc:
            app.logger.error("Failed to play expression %r: %r", expression_id, exc)
            return f"ERROR: Failed to play expression: {exc!r}"

    def say_text(self, text: str, animated: bool = False) -> str:
        """
        Make the robot say the given text using its onboard TTS.

        - `text`: What the robot should say.
        - `animated`: If True, use animated speech (gestures, etc.) when available.
        """
        if not text:
            return "ERROR: text must be a non-empty string."

        app = self._ensure_connected()
        if self.stub:
            return self._stub_result(f"Would say (animated={animated}): {text}")

        try:
            app.robot.tts.request(NaoqiTextToSpeechRequest(text, animated=animated))
            app.logger.info(
                "%s TTS said (animated=%s): %s", self.robot_name, animated, text
            )
            return f"{self.robot_name} said: {text}"
        except Exception as exc:
            app.logger.error("Failed to say text via TTS: %r", exc)
            return f"ERROR: Failed to say text: {exc!r}"

    def shutdown_robot(self) -> str:
        """
        Explicitly shut down the SIC application and disconnect from the robot.

        This is typically not required because the server will call shutdown
        automatically when it exits, but it can be useful for manual cleanup.
        """
        if self.app is None:
            return f"{self.robot_name} application is not running."

        if self.stub:
            result = self._stub_result(f"Would shut down the {self.robot_name} application.")
            self.app = None
            return result

        try:
            self.app.shutdown()
        except SystemExit:
            # SICApplication.shutdown() ultimately calls sys.exit(0); swallow it
            # here so the MCP server process can remain alive if desired.
            pass
        self.app = None
        return f"{self.robot_name} application has been shut down."

    # ---------------------------------------------------------------- start

    def _add_arguments(self, parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "--stub",
            action="store_true",
            help=f"Run in stub mode: log intended {self.robot_name} actions and skip robot connection.",
        )
        parser.add_argument(
            "--robot-ip",
            type=str,
            default=None,
            metavar="ADDR",
            help=f"Default {self.robot_name} IP for this process (sets {PRIMARY_ROBOT_IP_ENV}).",
        )

    def _configure(self, args: argparse.Namespace) -> None:
        if args.robot_ip and args.robot_ip.strip():
            os.environ[PRIMARY_ROBOT_IP_ENV] = args.robot_ip.strip()
        self.stub = bool(args.stub)
        # Voice stdio clients set this in the environment when spawning the server subprocess.
        self.stt_conf = read_stt_conf_env()
        if self.stub:
            self._log("Server started in STUB mode.")

    def _warmup(self) -> None:
        """
        Connect before serving, if the address of the robot is known.

        Status is written to the log file only (see ``--log-dir``). If no address is configured, the
        server still starts and the ``connect`` tool can supply ``robot_ip`` later.
        """
        ip = self.client.resolve_robot_ip()
        if not ip and not self.stub:
            self._log(
                "no robot IP at startup; listening without a warm robot link "
                "(use the `connect` tool or restart with --robot-ip / env)."
            )
            return

        try:
            self._ensure_connected()
        except (SICRedisConnectionError, ImportError) as exc:
            self._log(str(exc))
            raise  # so that the user sees it in the terminal
        except Exception as exc:
            self._log(
                f"could not connect to {self.robot_name} at {ip!r} before serving: {exc!r}\n"
                f"Fix networking/SIC on the robot or clear {PRIMARY_ROBOT_IP_ENV} to start cold."
            )
            sys.exit(1)
        self._log(f"application ready at {self.app.robot_ip!r}.")

    def run(self) -> None:
        """Read the command line, connect to the robot and serve the tools until the client stops."""
        run_mcp_server(
            self.mcp,
            description=f"MCP server exposing tools to control {self.robot_name} via SIC.",
            configure=self._configure,
            warmup=self._warmup,
            get_app=lambda: self.app,
            extra_arguments=self._add_arguments,
        )


async def _stdio_client_demo(module: str, server_args: list[str]) -> None:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=sys.executable, args=["-m", module, *server_args], env={**os.environ}
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            print("Connected:", init.serverInfo.name)

            listed = await session.list_tools()
            print("Tools:", ", ".join(t.name for t in listed.tools))

            for tool_name, arguments in (
                ("connect", {}),
                ("get_expressions", {}),
                ("play_expression", {"expression_id": "Hey_1"}),
                ("set_eye_color_name", {"color_name": "cyan", "duration": 0.2}),
                ("say_text", {"text": "Hello from the MCP client demo."}),
                ("shutdown_robot", {}),
            ):
                out = await session.call_tool(tool_name, arguments)
                print(f"--- {tool_name}({arguments}) ---")
                print(call_tool_text(out))


def run_stdio_client_demo(client: NaoqiMcpClient) -> None:
    """
    Command line demo: spawn the server of a robot and call a few tools.

    The server is started with ``--stub``, unless ``--live`` is passed.
    """
    parser = argparse.ArgumentParser(
        description="MCP stdio client demo: spawn the server and call a few tools."
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Spawn the server without --stub (requires working SIC and a robot).",
    )
    parser.add_argument(
        "--log-dir", default="logs", help="Directory for the logs of the server."
    )
    parser.add_argument(
        "--server-arg",
        action="append",
        default=[],
        dest="extra_server_args",
        metavar="ARG",
        help="Extra arguments for the server process. Repeatable.",
    )
    args = parser.parse_args()
    server_args = ["--log-dir", args.log_dir] + ([] if args.live else ["--stub"])
    asyncio.run(
        _stdio_client_demo(
            client.config.mcp_server_module, server_args + args.extra_server_args
        )
    )
