"""Check how robots get the port and password of Redis, without a robot or a Redis server."""

import importlib
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import unittest
from unittest.mock import MagicMock, Mock, patch

from sic_framework.core.message_python2 import SICPongMessage
from sic_framework.core.sic_redis import DEFAULT_PASSWORD, DEFAULT_PORT, SICRedisConnectionError
from sic_framework.devices import device
from sic_framework.devices.device import SICDeviceManager
from sic_framework.devices.nao import Nao

# Every character that a shell could change
PASSWORD = " my \"own\" 'secret' $HOME `id` \\n%s\\ é! "
COMPUTER = "192.168.0.2"


def find_bash():
    """Get a bash that is not the one of WSL, which has another environment."""
    if sys.platform != "win32":
        return shutil.which("bash")
    git = shutil.which("git")
    candidates = [parent / "bin" / "bash.exe" for parent in Path(git).parents] if git else []
    return next((str(path) for path in candidates if path.is_file()), None)


def import_alphamini():
    """Import the device manager of AlphaMini, without the packages for the robot."""
    names = ("mini", "mini.mini_sdk", "mini.pkg_tool", "mini.apis", "mini.apis.api_action",
             "mini.apis.api_expression", "sic_framework.devices.common_mini.mini_camera",
             "sic_framework.devices.common_mini.mini_microphone", "sic_framework.devices.common_mini.mini_speaker")
    with patch.dict(sys.modules, {name: MagicMock() for name in names}):
        sys.modules.pop("sic_framework.devices.alphamini", None)
        return importlib.import_module("sic_framework.devices.alphamini")


class FakeSSH:
    """Keeps the commands and their standard input. Every command succeeds."""

    def __init__(self):
        self.commands = []

    def exec_command(self, command, **kwargs):
        stdin, stdout, stderr = MagicMock(), MagicMock(), MagicMock()
        self.commands.append((command, stdin))
        stdout.channel.recv_exit_status.return_value = 0
        stdout.read.return_value = b"PONG"
        stderr.read.return_value = b""
        return stdin, stdout, stderr

    def find(self, text):
        """Get the only command with a text, and what was written to its standard input."""
        [(command, stdin)] = [item for item in self.commands if text in item[0]]
        return command, "".join(call.args[0] for call in stdin.write.call_args_list)


class RobotTestCase(unittest.TestCase):
    def setUp(self):
        self.ssh = FakeSSH()
        self.logger = Mock()
        self.app = Mock()
        # The monitor of the start command does not report that it ended
        self.app.shutdown_event.is_set.return_value = True

        def start_device(robot, ip, sic_version=None, **kwargs):
            robot.app, robot.ssh, robot.logger = self.app, self.ssh, self.logger
            robot.device_ip, robot._client_id, robot._PING_TIMEOUT = ip, COMPUTER, 1
            robot.sic_version, robot.configs, robot.stop_event = sic_version, {}, Mock()
            robot._redis = Mock()
            robot._redis.request.return_value = SICPongMessage()

        for patcher in (
            patch.object(SICDeviceManager, "__init__", start_device),
            patch.object(device.utils, "get_ip_adress", return_value=COMPUTER),
            patch.object(device, "paramiko", MagicMock(AuthenticationException=OSError, SSHException=OSError),
                         create=True),
            patch("time.sleep"),
            # The robot must get the settings of the connection, and not these
            patch.dict(os.environ, DB_IP="10.0.0.1", DB_PORT="1", DB_PASS="too-late", USE_TAILSCALE=""),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def use_connection(self, port, password):
        self.app.get_connected_redis_settings.return_value = ("127.0.0.1", port, password)

    def start_nao(self):
        Nao("192.168.0.50", bypass_install=True)
        return self.ssh.find("--redis_ip")

    def start_alphamini(self):
        module = import_alphamini()
        robot = module.Alphamini.__new__(module.Alphamini)
        SICDeviceManager.__init__(robot, "192.168.0.51")
        robot.redis_ip, robot.mini_id, robot.dev_test = COMPUTER, "00001", False
        robot.device_module = "sic_framework.devices.alphamini"
        robot.run_sic()
        return self.ssh.find("--redis_ip")

    def assert_password_is_secret(self):
        for text in [command for command, _ in self.ssh.commands] + [str(self.logger.mock_calls)]:
            self.assertNotIn("secret", text)


class StartCommandTests(RobotTestCase):
    def test_default_settings_add_nothing_to_the_start_command(self):
        self.use_connection(DEFAULT_PORT, DEFAULT_PASSWORD)
        for start in (self.start_nao, self.start_alphamini):
            with self.subTest(start.__name__):
                self.ssh.commands.clear()
                command, stdin_text = start()
                self.assertNotIn("DB_", command)
                self.assertEqual("", stdin_text)

    def test_robot_gets_the_settings_of_the_connection_and_the_password_stays_secret(self):
        self.use_connection(6400, PASSWORD)
        for start in (self.start_nao, self.start_alphamini):
            with self.subTest(start.__name__):
                self.ssh.commands.clear()
                command, stdin_text = start()
                self.assertIn("DB_PORT=6400", command)
                self.assertIn("--redis_ip=" + COMPUTER, command)
                self.assertEqual(PASSWORD + "\n", stdin_text)
                self.assert_password_is_secret()

    def test_tailscale_bridge_of_alphamini_uses_the_same_settings(self):
        self.use_connection(6400, PASSWORD)
        os.environ["USE_TAILSCALE"] = "1"
        with patch.object(device.utils, "get_ip_adress", return_value="100.64.0.1"):
            self.start_alphamini()

        self.assertIn(":100.64.0.1:6400,", self.ssh.find("SOCKS5")[0])
        self.assertIn(PASSWORD, self.ssh.find("| nc 127.0.0.1 6400")[1])
        self.assert_password_is_secret()

    def test_a_shell_passes_the_password_on_unchanged(self):
        bash = find_bash()
        self.assertIsNotNone(bash, "This test needs bash")
        self.use_connection(6400, PASSWORD)
        robot = SICDeviceManager.__new__(SICDeviceManager)
        robot.app = self.app
        commands, stdin_text = robot._get_redis_environment()

        result = subprocess.run(
            [bash, "-c", commands + 'printf "%s|%s" "$DB_PORT" "$DB_PASS"'],
            input=stdin_text.encode("utf-8"), stdout=subprocess.PIPE, timeout=30, check=True,
        )

        self.assertEqual("6400|" + PASSWORD, result.stdout.decode("utf-8"))


class ReachRedisTests(unittest.TestCase):
    def test_redis_that_only_listens_on_this_computer_stops_before_the_robot_is_used(self):
        # Nothing listens on this port, like the network address of a Redis with bind 127.0.0.1
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        app = Mock()
        app.get_connected_redis_settings.return_value = ("localhost", port, "secret")
        ssh = MagicMock()
        with patch.object(device, "SICApplication", return_value=app), \
                patch.object(device.utils, "get_ip_adress", return_value="127.0.0.1"), \
                patch.object(device.sic_logging, "get_sic_logger"), \
                patch.object(SICDeviceManager, "set_reservation") as set_reservation, \
                patch.object(device, "paramiko", ssh, create=True):
            with self.assertRaisesRegex(SICRedisConnectionError, "--bind 0.0.0.0.*--expose-to-network"):
                Nao("192.168.0.50")

        ssh.SSHClient.assert_not_called()
        set_reservation.assert_not_called()


if __name__ == "__main__":
    unittest.main()
