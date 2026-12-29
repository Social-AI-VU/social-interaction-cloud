"""Check where the settings for Redis come from, and the errors when they are wrong."""

import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch
import uuid

import redis

from sic_framework.core import commands, sic_application
from sic_framework.core.sic_application import SICApplication
from sic_framework.core.sic_redis import SICRedisConnection, SICRedisConnectionError, get_redis_settings

REPOSITORY = Path(__file__).resolve().parents[1]
SETTINGS = ("DB_IP", "DB_PORT", "DB_PASS")

# An application like the demos: it loads its settings after the start of SICApplication
APPLICATION = """
from sic_framework.core.sic_application import SICApplication

app = SICApplication()
app.logger.info("message before the connection")
app.load_env("settings.env")
app.get_redis_instance()
app.logger.info("message after the connection")
app.load_env("late.env")
app.shutdown()
"""


def get_free_port():
    with socket.socket() as probe:
        if sys.platform == "win32":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def settings_text(port, password):
    return "DB_IP=127.0.0.1\nDB_PORT={}\nDB_PASS={}\n".format(port, password)


class SettingsTestCase(unittest.TestCase):
    """Runs every test in a new folder, without settings for Redis in the environment."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="sic-settings-tests-")
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        environment = patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        for name in SETTINGS:
            os.environ.pop(name, None)

    def write(self, name, text):
        path = self.folder / name
        path.write_text(text, encoding="utf-8")
        return str(path)


class CommandTests(SettingsTestCase):
    def setUp(self):
        super().setUp()
        loaded = patch.object(commands, "_env_file_loaded", False)
        loaded.start()
        self.addCleanup(loaded.stop)

    def test_the_environment_wins_over_the_env_file(self):
        os.environ["DB_PASS"] = "from-environment"
        path = self.write("settings.env", settings_text(1234, "from-file"))

        commands.read_arguments(arguments=["--env-file", path])

        self.assertEqual(("127.0.0.1", 1234, "from-environment"), get_redis_settings())

    def test_a_failed_connection_names_the_option_when_there_is_a_file(self):
        (self.folder / "conf").mkdir()
        self.write("conf/.env", "")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.folder)

        @commands.report_connection_error
        def main():
            raise SICRedisConnectionError("Redis is not running")

        with patch("sys.stderr") as stderr, self.assertRaises(SystemExit) as caught:
            main()

        self.assertEqual(1, caught.exception.code)
        output = "".join(call.args[0] for call in stderr.write.call_args_list)
        self.assertIn("Redis is not running", output)
        self.assertIn("--env-file conf/.env", output)


class ComposeTests(SettingsTestCase):
    def test_a_compose_stack_keeps_its_own_password(self):
        compose = MagicMock()
        for patcher in (
            patch.object(sic_application, "sic_compose", compose),
            patch.object(sic_application.atexit, "register"),
            patch.object(sic_application.signal, "signal"),
            patch.dict(SICApplication._shared_state, clear=True),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        settings_of_stack = get_redis_settings()

        app = SICApplication(services_compose="docker-compose.yml")
        app.load_env(self.write("settings.env", settings_text(1234, "of-another-redis")))

        compose.start.assert_called_once()
        self.assertEqual(settings_of_stack, get_redis_settings())


class RunRedisTests(SettingsTestCase):
    def run_redis(self, container, **options):
        """Get the Docker commands that run-redis starts when there is a container, or None if there is not."""
        from sic_framework.services.datastore import redis_datastore

        with patch.object(redis_datastore.shutil, "which", return_value="docker"), \
                patch.object(redis_datastore, "_docker_inspect_running", return_value=container and True), \
                patch.object(redis_datastore, "_docker_inspect_config", return_value=container), \
                patch.object(redis_datastore, "_wait_for_tcp"), \
                patch.object(redis_datastore.subprocess, "run") as run:
            run.return_value.returncode = 0
            self.docker = run
            redis_datastore.ensure_redis_stack_container(
                "name", 6379, 8001, None, None, None, image="image", **options
            )
        return [call.args[0] for call in run.call_args_list]

    def container(self, address, password="changemeplease"):
        return {
            "Config": {"Image": "image", "Env": ["REDIS_ARGS=--requirepass " + password]},
            "HostConfig": {"PortBindings": {
                "6379/tcp": [{"HostIp": address, "HostPort": "6379"}],
                "8001/tcp": [{"HostIp": address, "HostPort": "8001"}],
            }},
        }

    def assert_nothing_changed(self):
        self.assertEqual(["version"], [call.args[0][1] for call in self.docker.call_args_list])

    def test_another_password_does_not_replace_a_container_with_data(self):
        os.environ["DB_PASS"] = "new-secret"

        with self.assertRaisesRegex(RuntimeError, "another password") as caught:
            self.run_redis(self.container("127.0.0.1", "old-secret"))

        self.assertNotIn("secret", str(caught.exception))
        self.assert_nothing_changed()

    def test_a_new_container_is_only_open_to_the_network_when_asked(self):
        for options, ports in (
            ({}, ["127.0.0.1:6379:6379", "127.0.0.1:8001:8001"]),
            ({"expose_to_network": True}, ["6379:6379", "8001:8001"]),
        ):
            with self.subTest(options):
                command = self.run_redis(None, **options)[-1]
                self.assertEqual(ports, [command[i + 1] for i, part in enumerate(command) if part == "-p"])

    def test_another_exposure_does_not_replace_a_container_with_data(self):
        self.run_redis(self.container(""))
        self.assert_nothing_changed()

        with self.assertRaisesRegex(RuntimeError, "only accepts connections from this computer"):
            self.run_redis(self.container("127.0.0.1"), expose_to_network=True)
        self.assert_nothing_changed()


class ConnectionTests(SettingsTestCase):
    @classmethod
    def setUpClass(cls):
        executable = os.environ.get("SIC_TEST_REDIS_EXECUTABLE") or shutil.which("redis-server")
        if not executable:
            raise unittest.SkipTest("Set SIC_TEST_REDIS_EXECUTABLE or install redis-server to run integration tests")
        folder = tempfile.TemporaryDirectory(prefix="sic-settings-redis-")
        cls.addClassCleanup(folder.cleanup)
        cls.port = get_free_port()
        cls.password = uuid.uuid4().hex
        process = subprocess.Popen(
            # The server picks its role from the name it was started with, so do not follow the symlink.
            [str(Path(executable).absolute()), "--bind", "127.0.0.1", "--port", str(cls.port), "--save", "",
             "--appendonly", "no", "--requirepass", cls.password],
            cwd=folder.name,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        cls.addClassCleanup(process.wait, 10)
        cls.addClassCleanup(process.terminate)
        with redis.Redis(port=cls.port, password=cls.password, socket_connect_timeout=0.2) as client:
            for _ in range(50):
                try:
                    client.ping()
                    return
                except redis.exceptions.RedisError:
                    time.sleep(0.1)
        raise RuntimeError("Temporary Redis did not become ready")

    def run_application(self):
        self.write("late.env", "")
        script = self.write("application.py", APPLICATION)
        path = os.pathsep.join(filter(None, [str(REPOSITORY), os.environ.get("PYTHONPATH")]))
        return subprocess.run(
            [sys.executable, script], env=dict(os.environ, PYTHONPATH=path, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8"),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", timeout=60,
        )

    def test_settings_of_load_env_are_used_and_every_message_is_shown_once(self):
        self.write("settings.env", settings_text(self.port, self.password))

        result = self.run_application()

        self.assertEqual(0, result.returncode, result.stdout)
        self.assertEqual(1, result.stdout.count("message before the connection"), result.stdout)
        self.assertEqual(1, result.stdout.count("message after the connection"), result.stdout)

    def test_the_environment_wins_over_load_env(self):
        os.environ.update(DB_IP="127.0.0.1", DB_PORT=str(self.port), DB_PASS=self.password)
        self.write("settings.env", settings_text(1, "wrong"))

        result = self.run_application()

        self.assertEqual(0, result.returncode, result.stdout)

    def test_an_application_without_redis_does_not_end_with_success(self):
        self.write("settings.env", settings_text(get_free_port(), "secret-word"))

        result = self.run_application()

        self.assertEqual(1, result.returncode, result.stdout)
        self.assertIn("Redis is not running", result.stdout)
        self.assertNotIn("secret-word", result.stdout)

    def test_wrong_settings_give_a_clear_and_quick_error_without_the_password(self):
        for port, text in ((get_free_port(), "Redis is not running"), (self.port, "DB_PASS")):
            with self.subTest(text):
                os.environ.update(DB_IP="127.0.0.1", DB_PORT=str(port), DB_PASS="secret-word")
                start = time.monotonic()
                with self.assertRaisesRegex(SICRedisConnectionError, text) as caught:
                    SICRedisConnection()
                self.assertLess(time.monotonic() - start, 10)
                self.assertIn("127.0.0.1:{}".format(port), str(caught.exception))
                self.assertNotIn("secret-word", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
