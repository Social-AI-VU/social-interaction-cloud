"""Check how a component manager stops, without a Redis server."""

import unittest
from unittest.mock import MagicMock, patch

from sic_framework.core import component_manager_python2 as cm
from sic_framework.core.message_python2 import SICStopServerRequest, SICSuccessMessage


class ComponentManagerStopTests(unittest.TestCase):
    def setUp(self):
        # Patch everything that reaches Redis or that could end the test process.
        self.redis = self.start_patch(cm, "SICRedisConnection").return_value
        self.logger = self.start_patch(cm.sic_logging, "get_sic_logger").return_value
        self.exit = self.start_patch(cm.os, "_exit")
        self.atexit_register = self.start_patch(cm.atexit, "register")

    def start_patch(self, target, name):
        patcher = patch.object(target, name)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def make_manager(self, **kwargs):
        """Create a manager in the main thread with one fake active component."""
        manager = cm.SICComponentManager([], auto_serve=False, component_group="Test", **kwargs)
        component = MagicMock(component_channel="channel")
        manager.active_components["channel"] = component
        manager.component_threads["channel"]["main"] = MagicMock()
        return manager, component

    def test_remote_stop_request_stops_a_normal_manager_once(self):
        manager, component = self.make_manager()
        self.atexit_register.assert_called_once_with(manager.stop_component_manager)

        reply = manager._handle_request(SICStopServerRequest())
        self.assertIsInstance(reply, SICSuccessMessage)
        manager.serve()
        # The atexit handler can call this again after serve() has stopped the manager.
        manager.stop_component_manager()

        component.stop.assert_called_once_with()
        self.redis.close.assert_called_once_with()
        self.exit.assert_called_once_with(0)


if __name__ == "__main__":
    unittest.main()
