"""Check the local node without Redis, with fake component managers and a fake clock."""

import io
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

try:
    from sic_framework.node import config, host, model_cache, registry
except ImportError as e:  # pragma: no cover
    raise unittest.SkipTest("local-node extra not installed: {}".format(e))

from sic_framework.core.message_python2 import SICPongMessage
from sic_framework.node.health import is_healthy

UNHEALTHY_AFTER = 120


class FakeComponent:
    events = []

    @classmethod
    def get_component_name(cls):
        return cls.__name__


class First(FakeComponent):
    @classmethod
    def preload(cls):
        cls.events.append("preload First")


class Second(FakeComponent):
    """Has no preload()."""


class Other(First):
    @classmethod
    def preload(cls):
        cls.events.append("preload Other")


class FirstConnector:
    component_class = First
    component_group = "Shared"


class SecondConnector:
    component_class = Second
    component_group = "Shared"


class OtherConnector:
    component_class = Other
    component_group = "Other"


FAKE_SERVICES = {
    "first": __name__ + ":FirstConnector",
    "second": __name__ + ":SecondConnector",
    "other": __name__ + ":OtherConnector",
}


class NodeTestCase(unittest.TestCase):
    """Creates configuration files in a temporary folder, for the fake services above."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="sic-node-tests-")
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.start_patch(patch.dict(registry.SERVICES, FAKE_SERVICES, clear=True))

    def start_patch(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def write_config(self, text):
        path = self.folder / "node.yaml"
        path.write_text(text, encoding="utf-8")
        return str(path)


class ConfigTests(NodeTestCase):
    def assert_invalid(self, text, *expected):
        path = self.write_config(text)
        with self.assertRaises(ValueError) as caught:
            config.read_config(path)
        for part in (path,) + expected:
            self.assertIn(part, str(caught.exception))

    def test_valid(self):
        path = self.write_config("services:\n  - first\n  - other\n")
        self.assertEqual({"services": ["first", "other"]}, config.read_config(path))

    def test_invalid(self):
        names = "first, second, other"
        self.assert_invalid("", names)
        self.assert_invalid("{}", names)
        self.assert_invalid("services: []", names)
        self.assert_invalid("services: first", names)
        self.assert_invalid("services: [frist]", "frist", names)
        self.assert_invalid("services:\n  - first: 1", names)
        self.assert_invalid("services: [first]\nservice: [other]", "unknown key service")
        self.assert_invalid("services: [first")

    def test_missing_file(self):
        with self.assertRaisesRegex(ValueError, "absent.yaml"):
            config.read_config(str(self.folder / "absent.yaml"))


class HostTests(NodeTestCase):
    def setUp(self):
        super().setUp()
        FakeComponent.events.clear()
        self.start_patch(patch.dict(os.environ, {"SIC_IP": "test-node"}))
        self.output = self.start_patch(patch("sys.stdout", new_callable=io.StringIO))
        self.redis = self.start_patch(patch.object(host, "SICRedisConnection")).return_value
        self.redis.request.return_value = SICPongMessage()
        self.now = 1000.0
        self.managers = []
        self.health_file = str(self.folder / "healthy")

    def make_manager(self, classes, **kwargs):
        """Takes the place of the class SICComponentManager."""
        FakeComponent.events.append("manager " + kwargs["component_group"])
        manager = MagicMock(classes=classes, kwargs=kwargs)
        self.managers.append(manager)
        return manager

    def make_host(self, services="[first]", **kwargs):
        settings = dict(
            health_file=self.health_file, manager_class=self.make_manager,
            clock=lambda: self.now, unhealthy_after=UNHEALTHY_AFTER,
        )
        settings.update(kwargs)
        return host.SICNodeHost(self.write_config("services: " + services), **settings)

    def make_started_host(self, **kwargs):
        node = self.make_host(**kwargs)
        node._start()
        return node

    def test_invalid_settings_give_exit_code_2(self):
        for sic_ip in ("", " ", "localhost", "127.0.0.1"):
            with self.subTest(sic_ip=sic_ip), patch.dict(os.environ, {"SIC_IP": sic_ip}):
                self.assertEqual(host.INVALID_CONFIGURATION, self.make_host().run())
        with patch.dict(os.environ):
            del os.environ["SIC_IP"]
            self.assertEqual(host.INVALID_CONFIGURATION, self.make_host().run())
        self.assertEqual(host.INVALID_CONFIGURATION, self.make_host("[unknown]").run())
        self.assertEqual([], self.managers)

    def test_redis_that_cannot_be_reached_gives_exit_code_1_without_the_password(self):
        with patch.dict(os.environ, {"DB_IP": "redis-host", "DB_PORT": "1234", "DB_PASS": "secret-word"}):
            with patch.object(host, "SICRedisConnection", side_effect=OSError("refused")):
                self.assertEqual(host.FAILED, self.make_host().run())
        self.assertIn("redis-host:1234", self.output.getvalue())
        self.assertNotIn("secret-word", self.output.getvalue())

    def test_one_manager_per_group_after_preloading(self):
        self.make_started_host(services="[first, second, other]")

        self.assertEqual([[First, Second], [Other]], [manager.classes for manager in self.managers])
        for manager, group in zip(self.managers, ("Shared", "Other")):
            self.assertEqual({"component_group": group, "auto_serve": False, "hosted": True}, manager.kwargs)
        self.assertEqual(
            ["preload First", "preload Other", "manager Shared", "manager Other"], FakeComponent.events
        )
        self.assertIn("sic:cm:Shared:test-node", self.output.getvalue())

    def test_a_manager_is_replaced_only_after_a_long_silence(self):
        node = self.make_started_host()
        self.redis.request.side_effect = TimeoutError("no answer")

        self.now += UNHEALTHY_AFTER - 1
        node._check()
        self.assertEqual(1, len(self.managers))
        self.managers[0].stop_component_manager.assert_not_called()

        os.remove(self.health_file)
        self.now += 1
        node._check()
        self.assertEqual(2, len(self.managers))
        self.managers[0].stop_component_manager.assert_called_once_with()
        self.assertEqual(self.managers[0].classes, self.managers[1].classes)
        self.assertIs(self.managers[1], node.managers["Shared"])
        self.assertFalse(os.path.exists(self.health_file))

        # The new manager gets the full time again, and the node is healthy when it answers
        self.redis.request.side_effect = None
        node._check()
        self.assertEqual(2, len(self.managers))
        self.assertTrue(is_healthy(self.health_file))

    def test_a_manager_that_cannot_be_replaced_gives_exit_code_1(self):
        def second_manager_fails(classes, **kwargs):
            if self.managers:
                raise RuntimeError("no new manager")
            return self.make_manager(classes, **kwargs)

        self.redis.request.side_effect = TimeoutError("no answer")
        node = self.make_host(manager_class=second_manager_fails, check_interval=0, unhealthy_after=0)
        self.assertEqual(host.FAILED, node.run())
        self.managers[0].stop_component_manager.assert_called_once_with()

    def test_a_manager_that_does_not_stop_gives_exit_code_1(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def manager_that_hangs(classes, **kwargs):
            manager = self.make_manager(classes, **kwargs)
            manager.stop_component_manager.side_effect = release.wait
            return manager

        self.redis.request.side_effect = TimeoutError("no answer")
        node = self.make_host(
            manager_class=manager_that_hangs, check_interval=0, unhealthy_after=0, stop_timeout=0.05
        )
        self.assertEqual(host.FAILED, node.run())
        self.assertEqual(1, len(self.managers))

    def test_redis_that_stays_away_stops_the_node(self):
        node = self.make_started_host()
        os.remove(self.health_file)
        self.redis.time.side_effect = OSError("refused")

        self.now += UNHEALTHY_AFTER - 1
        node._check()
        self.assertFalse(os.path.exists(self.health_file))
        self.now += 1
        with self.assertRaises(host.NodeError):
            node._check()
        # Replacing managers does not help when Redis is the problem
        self.assertEqual(1, len(self.managers))

    def test_a_failed_write_of_the_health_file_does_not_stop_the_node(self):
        node = self.make_started_host()
        with patch.object(host, "write_health_file", side_effect=PermissionError("in use")):
            node._check()
        self.assertIn("Cannot write the health file", self.output.getvalue())

    def test_a_stop_request_stops_every_manager_once(self):
        node = self.make_host("[first, other]", check_interval=0.2, clock=time.monotonic)
        exit_codes = []
        thread = threading.Thread(target=lambda: exit_codes.append(node.run()), daemon=True)
        thread.start()
        deadline = time.monotonic() + 5
        while not self.redis.request.called and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(os.path.exists(self.health_file))

        node.stop()
        thread.join(5)

        self.assertEqual([host.STOPPED], exit_codes)
        self.assertEqual(2, len(self.managers))
        for manager in self.managers:
            manager.stop_component_manager.assert_called_once_with()
        self.assertFalse(os.path.exists(self.health_file))

    def test_healthcheck(self):
        def exit_code():
            with patch("sys.argv", ["run-local-node", "--healthcheck", "--health-file", self.health_file]):
                with self.assertRaises(SystemExit) as caught:
                    host.main()
            return caught.exception.code

        self.assertEqual(1, exit_code())
        for age, expected in ((0, 0), (20, 0), (40, 1)):
            with self.subTest(age=age):
                Path(self.health_file).write_text(str(time.time() - age), encoding="utf-8")
                self.assertEqual(expected, exit_code())


class ModelCacheTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(model_cache._entries, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_threads_that_ask_at_the_same_time_share_one_load(self):
        loads = []
        models = []
        barrier = threading.Barrier(8)

        def load():
            loads.append(1)
            time.sleep(0.05)  # Give the other threads time to ask as well
            return object()

        def ask():
            barrier.wait()
            models.append(model_cache.get_model("model", load))

        threads = [threading.Thread(target=ask) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(1, len(loads))
        self.assertEqual(8, len(models))
        self.assertEqual(1, len(set(map(id, models))))

    def test_a_failed_load_is_tried_again(self):
        with self.assertRaises(OSError):
            model_cache.get_model("model", MagicMock(side_effect=OSError("no download")))
        self.assertEqual("model", model_cache.get_model("model", lambda: "model"))


if __name__ == "__main__":
    unittest.main()
