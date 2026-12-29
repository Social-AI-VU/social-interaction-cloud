"""
Tests of the MCP servers of NAO and Pepper, without a robot or keys. One test starts its own Redis server.
"""

import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

try:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
except ImportError:
    raise unittest.SkipTest("the MCP servers need the extra [mcp]")

import test_local_device_exit
from sic_framework.core.utils import get_ip_adress
from sic_framework.devices.common_naoqi.naoqi_motion import (
    NaoPostureRequest,
    NaoqiAnimationRequest,
    PepperPostureRequest,
)
from sic_framework.mcp import mcp_client
from sic_framework.mcp.mcp_server import call_tool_text
from sic_framework.mcp.nao import nao_expressions, nao_mcp_server
from sic_framework.mcp.pepper import pepper_expressions, pepper_mcp_server

SERVERS = {"nao": nao_mcp_server, "pepper": pepper_mcp_server}
EXPRESSIONS = {
    "nao": (nao_expressions.EXPRESSIONS, NaoPostureRequest),
    "pepper": (pepper_expressions.EXPRESSIONS, PepperPostureRequest),
}
SHARED_TOOLS = {
    "connect",
    "get_expressions",
    "listen_for_speech",
    "play_audio",
    "play_expression",
    "say_text",
    "set_eye_color_name",
    "set_eye_color_rgb",
    "shutdown_robot",
}

# The Google package is hidden, because the extra [mcp] does not install it
START_SERVER = """
import sys
sys.modules["google.cloud.speech_v2"] = None
from sic_framework.mcp.{robot}.{robot}_mcp_server import main
main()
"""

# NaoStub has real components, so this server uses Redis. The fake sounddevice is for computers without audio.
START_SERVER_WITH_NAO_STUB = """
import sys
from unittest.mock import MagicMock
sys.modules["sounddevice"] = MagicMock()
from sic_framework.devices.nao_stub import NaoStub
from sic_framework.mcp.nao import nao_mcp_server
nao_mcp_server.SERVER.device_class = NaoStub
nao_mcp_server.main()
"""


class FakeRobot:
    """Remembers the requests, instead of sending them to a robot."""

    def __init__(self, error=None):
        self.requests = []
        self.error = error
        self.motion = self.leds = self.tts = self.speaker = self

    def request(self, request, **options):
        if self.error:
            raise self.error
        self.requests.append(request)


class ServerProcessTest(unittest.TestCase):
    """Start the real servers as a client does, in stub mode."""

    async def call_tools(self, robot, log_dir):
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-c", START_SERVER.format(robot=robot), "--stub", "--log-dir", log_dir],
            env={**os.environ, "ROBOT_IP": ""},
        )
        async with stdio_client(parameters) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
                results = {}
                for name, arguments in (
                    ("connect", {}),
                    ("say_text", {"text": "Hello"}),
                    ("set_eye_color_name", {"color_name": "red"}),
                    ("play_expression", {"expression_id": "Hey_1"}),
                    ("play_expression", {"expression_id": "Unknown"}),
                    ("get_expressions", {}),
                    ("shutdown_robot", {}),
                ):
                    key = arguments.get("expression_id", name)
                    results[key] = call_tool_text(await session.call_tool(name, arguments))
                return tools, results

    def test_stub_servers_answer_over_stdio(self):
        async def run_all(log_dir):
            calls = [self.call_tools(robot, log_dir) for robot in SERVERS]
            return await asyncio.wait_for(asyncio.gather(*calls), timeout=90)

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as log_dir:
            answers = asyncio.run(run_all(log_dir))

        for robot, (tools, results) in zip(SERVERS, answers):
            with self.subTest(robot=robot):
                extra = {"shutdown_nao"} if robot == "nao" else set()
                self.assertEqual({tool.name for tool in tools}, SHARED_TOOLS | extra)
                for tool in tools:
                    self.assertTrue(tool.description, f"{tool.name} has no description")
                self.assertEqual(json.loads(results.pop("get_expressions"))["robot_type"], robot)
                self.assertTrue(results.pop("Unknown").startswith("ERROR: "))
                for name, result in results.items():
                    self.assertTrue(result.startswith("STUB: "), f"{name}: {result}")


class ReconnectTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Start a temporary Redis server and set cls.environment
        test_local_device_exit.LocalDeviceExitTests.setUpClass.__func__(cls)

    def test_server_can_connect_again_after_shutdown_robot(self):
        async def run(log_dir):
            parameters = StdioServerParameters(
                command=sys.executable,
                args=["-c", START_SERVER_WITH_NAO_STUB, "--robot-ip", "127.0.0.1", "--log-dir", log_dir],
                # Without a buffer, other text on stdout would mix with the messages of MCP
                env={**self.environment, "PYTHONUNBUFFERED": ""},
            )
            results = []
            async with stdio_client(parameters) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    for _ in range(3):
                        for name, arguments in (
                            ("connect", {}),
                            ("play_expression", {"expression_id": "Hey_1"}),
                            ("shutdown_robot", {}),
                        ):
                            results.append(call_tool_text(await session.call_tool(name, arguments)))
            return results

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as log_dir:
            results = asyncio.run(asyncio.wait_for(run(log_dir), timeout=50))
            log = "".join(path.read_text(errors="replace") for path in Path(log_dir).glob("*.log"))

        connected, played, stopped = results[:3]
        self.assertEqual(connected, "Connected to NAO at 127.0.0.1.")
        self.assertIn("(played)", played)
        self.assertEqual(stopped, "NAO application has been shut down.")
        self.assertEqual(results, results[:3] * 3)
        # The robot was really stopped each time
        self.assertEqual(log.count("NaoStubMotionActuator:{} stopped successfully".format(get_ip_adress())), 3, log)
        self.assertNotRegex(log, "ERROR|CRITICAL|Traceback")


class ExpressionsTest(unittest.TestCase):
    def test_every_expression_sends_its_own_request(self):
        for robot_type, (expressions, posture_request) in EXPRESSIONS.items():
            sent = []
            for entry in expressions.expressions:
                with self.subTest(robot=robot_type, expression=entry["id"]):
                    robot = FakeRobot()
                    result = expressions.play(robot, entry["id"])
                    self.assertFalse(result.startswith("ERROR"), result)
                    (request,) = robot.requests
                    if entry["kind"] == "posture":
                        self.assertIsInstance(request, posture_request)
                        sent.append(request.target_posture)
                    else:
                        self.assertIsInstance(request, NaoqiAnimationRequest)
                        sent.append(request.animation_path)
            self.assertEqual(len(sent), len(set(sent)), "an expression is in the list twice")

    def test_ids_and_names_are_unique(self):
        for robot_type, (expressions, _) in EXPRESSIONS.items():
            for field in ("id", "name"):
                values = [entry[field].lower() for entry in expressions.expressions]
                double = {value for value in values if values.count(value) > 1}
                self.assertEqual(double, set(), f"{robot_type} {field}")

    def test_older_nao_ids_keep_their_animation(self):
        for expression_id, path in {
            "gesture_hey": "animations/Stand/Gestures/Hey_1",
            "gesture_show_sky": "animations/Stand/Gestures/ShowSky_5",
            "gesture_enthusiastic": "animations/Stand/Gestures/Enthusiastic_4",
            "gesture_bodytalk": "animations/Sit/BodyTalk/BodyTalk_1",
        }.items():
            entry = nao_expressions.resolve_expression(expression_id)
            self.assertEqual(entry["default_args"]["animation_path"], path)

    def test_short_name_prefers_standing_gesture(self):
        for expressions, name, path in (
            (nao_expressions.EXPRESSIONS, "BodyTalk_1", "animations/Stand/BodyTalk/BodyTalk_1"),
            (nao_expressions.EXPRESSIONS, "bodytalk 12", "animations/Stand/BodyTalk/BodyTalk_12"),
            (pepper_expressions.EXPRESSIONS, "ShowSky_1", "animations/Stand/Gestures/ShowSky_1"),
        ):
            entry = expressions.resolve(name)
            self.assertEqual(entry["default_args"]["animation_path"], path)

    def test_error_of_the_robot_reaches_the_client(self):
        robot = FakeRobot(error=RuntimeError("no such animation"))
        result = pepper_expressions.play_pepper_expression(robot, "Hey_1")
        self.assertIn("ERROR", result)
        self.assertIn("no such animation", result)


class RobotToolsTest(unittest.TestCase):
    """The tools with a connected robot, which stub mode skips."""

    def test_tools_send_requests_to_the_robot(self):
        for name, module in SERVERS.items():
            with self.subTest(robot=name):
                robot = FakeRobot()
                app = SimpleNamespace(robot=robot, robot_ip="", stt=None, logger=mock.Mock())
                with mock.patch.object(module.SERVER, "app", app):
                    module.SERVER.say_text("Hello", animated=True)
                    module.SERVER.set_eye_color_name("Red", duration=0.5)
                    module.SERVER.play_expression("posture_stand", speed=0.2)
                    self.assertIn("ERROR", module.SERVER.listen_for_speech())
                speech, leds, posture = robot.requests
                self.assertEqual((speech.text, speech.animated), ("Hello", True))
                self.assertEqual((leds.r, leds.g, leds.b, leds.duration), (1.0, 0.0, 0.0, 0.5))
                self.assertEqual((posture.target_posture, posture.speed), ("Stand", 0.2))


class SettingsTest(unittest.TestCase):
    def test_each_robot_uses_its_own_ip_setting(self):
        settings = {"NAO_IP": "10.0.0.1", "PEPPER_IP": "10.0.0.2"}
        with mock.patch.dict(os.environ, settings, clear=True):
            self.assertEqual(nao_mcp_server.CLIENT.resolve_robot_ip(), "10.0.0.1")
            self.assertEqual(pepper_mcp_server.CLIENT.resolve_robot_ip(), "10.0.0.2")
            os.environ["ROBOT_IP"] = "10.0.0.3"
            self.assertEqual(pepper_mcp_server.CLIENT.resolve_robot_ip(), "10.0.0.3")

    def test_speech_settings_reach_the_server(self):
        connection = pepper_mcp_server.CLIENT.mcp_stdio_connection(
            robot_ip=None, server_stub=True, extra_server_args=[], stt_conf={"language": "nl-NL"}
        )
        with mock.patch.dict(os.environ, connection["pepper"]["env"], clear=True):
            self.assertEqual(mcp_client.read_stt_conf_env(), {"language": "nl-NL"})
        with mock.patch.dict(os.environ, {"SIC_NAO_STT_CONF": '{"language": "en-US"}'}, clear=True):
            self.assertEqual(mcp_client.read_stt_conf_env(), {"language": "en-US"})


if __name__ == "__main__":
    unittest.main()
