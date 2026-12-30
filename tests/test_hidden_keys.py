"""Check that keys and passwords do not appear on screen, in the log file or in errors."""

import contextlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import paramiko

from sic_framework.core import sic_logging
from sic_framework.core.connector import SICConnector
from sic_framework.core.message_python2 import SICConfMessage, SICMessage, SICRequest
from sic_framework.devices import device
from sic_framework.devices.device import DeviceAuthError, SICDeviceManager
from sic_framework.services.datastore.redis_datastore import IngestVectorDocsRequest, QueryVectorDBRequest
from test_robot_redis_settings import FakeSSH, find_bash, import_alphamini

FAKE_KEY = "zq7-Xw9vJ4kPm2RtY8bN5cHd3GfL6sQa"


def message_with(**fields):
    message = SICMessage()
    for name, value in fields.items():
        setattr(message, name, value)
    return message


class HiddenKeysTest(unittest.TestCase):
    def assert_no_key(self, text):
        """Check that not even four characters of the key are in the text."""
        for start in range(len(FAKE_KEY) - 3):
            self.assertNotIn(FAKE_KEY[start:start + 4], text)

    @contextlib.contextmanager
    def capture_logs(self):
        """Use the real logger and log file. Gives a function that returns the screen and the file."""
        client_log = sic_logging.SICClientLog()
        client_log.write_to_logfile = True
        screen = io.StringIO()
        with tempfile.TemporaryDirectory() as folder:
            client_log.set_log_file_path(folder)

            def read():
                [log_file] = Path(folder).glob("*.log")
                return screen.getvalue(), log_file.read_text()

            with patch.object(sic_logging, "SIC_CLIENT_LOG", client_log), contextlib.redirect_stdout(screen):
                try:
                    yield sic_logging.get_sic_logger("test"), read
                finally:
                    client_log.stop()

    def test_document_requests_do_not_log_the_key(self):
        requests = [
            QueryVectorDBRequest(index_name="docs", query_text="hello", openai_api_key=FAKE_KEY),
            IngestVectorDocsRequest(input_path="docs", openai_api_key=FAKE_KEY),
        ]
        for request in requests:
            with self.subTest(type(request).__name__), self.capture_logs() as (logger, read):
                connector = SICConnector.__new__(SICConnector)
                connector.logger = logger
                connector.request_reply_channel = "channel"
                connector._redis = Mock()
                connector._get_timestamp = lambda: 1.0

                connector.request(request)

                for text in read():
                    self.assertIn("openai_api_key:[hidden]", text)
                    self.assert_no_key(text)
                # The service still gets the key
                sent = connector._redis.request.call_args.args[1]
                self.assertEqual(FAKE_KEY, SICMessage.deserialize(sent.serialize()).openai_api_key)

    def test_names_of_secret_fields(self):
        for name in ("key", "api_key", "apiKey", "API_KEY", "openai_key", "tailscale_authkey", "keyfile",
                     "google_keyfile", "keyfile_json", "password", "network_password", "db_pass", "token",
                     "access_token", "client_secret", "credentials", "_token"):
            with self.subTest(name):
                text = repr(message_with(**{name: FAKE_KEY}))
                self.assertIn(name + ":[hidden]\n", text)
                self.assert_no_key(text)

    def test_other_fields_stay_visible(self):
        for name in ("max_tokens", "num_tokens", "keys", "keyvalues", "bypass_install", "text", "keyboard"):
            with self.subTest(name):
                self.assertIn(name + ":123\n", repr(message_with(**{name: 123})))

    def test_missing_key_stays_visible(self):
        self.assertIn("api_key:None\n", repr(message_with(api_key=None)))
        self.assertIn("api_key:\n", repr(message_with(api_key="")))

    def test_key_in_a_nested_message(self):
        class C(SICConfMessage):  # a short name, so that the key is not cut off
            pass

        conf = C()
        conf.key = FAKE_KEY
        request = SICRequest()
        request.conf = conf
        self.assertIn("key:[hidden]", repr(request))
        self.assert_no_key(repr(request))

    def test_tailscale_key_is_not_logged(self):
        alphamini = import_alphamini()
        robot = alphamini.Alphamini.__new__(alphamini.Alphamini)
        robot.tailscale_authkey = FAKE_KEY
        robot.ssh = FakeSSH()
        command_result = robot.ssh.exec_command

        def exec_command(command, **kwargs):
            stdin, stdout, stderr = command_result(command, **kwargs)
            up = " up " in command
            logged_in = any(" up " in item[0] for item in robot.ssh.commands)
            is_status = "sock status" in command
            stdout.read.return_value = (
                "bad key {}".format(FAKE_KEY).encode() if up else b"" if is_status and not logged_in else b"ok"
            )
            return stdin, stdout, stderr

        robot.ssh.exec_command = exec_command
        with self.capture_logs() as (logger, read):
            robot.logger = logger
            robot.install_tailscale()
            for text in read():
                self.assertIn("tailscale up output: bad key [hidden]", text)
                self.assert_no_key(text)

        command, stdin_text = robot.ssh.find("--authkey")
        self.assert_no_key(command)
        bash = find_bash()
        if bash is None:
            self.skipTest("bash is not installed")
        # Run the real command with a fake tailscale program that shows its last argument
        command = command.replace("~/tailscale/tailscale ", "printf '%s\\n' ")
        result = subprocess.run([bash, "-c", command], input=stdin_text.encode(), stdout=subprocess.PIPE,
                                timeout=30, check=True)
        self.assertEqual(FAKE_KEY, result.stdout.decode().splitlines()[-1])

    def test_failed_login_does_not_show_the_passwords(self):
        class Nao(SICDeviceManager):  # SSH is only imported for robots, by the name of the class
            pass

        with (
            patch.object(device, "SICApplication"),
            patch.object(device.utils, "ping_server", return_value=True),
            patch.object(SICDeviceManager, "_check_redis_for_device", create=True),
            patch.object(SICDeviceManager, "set_reservation"),
            patch("paramiko.SSHClient") as ssh_client,
            self.assertRaises(DeviceAuthError) as caught,
        ):
            ssh_client.return_value.connect.side_effect = paramiko.AuthenticationException()
            Nao(ip="192.168.0.3", username="nao", passwords=[FAKE_KEY])
        ssh_client.return_value.connect.assert_called_once()
        self.assertIn("Username: nao", str(caught.exception))
        self.assert_no_key(str(caught.exception))


if __name__ == "__main__":
    unittest.main()
