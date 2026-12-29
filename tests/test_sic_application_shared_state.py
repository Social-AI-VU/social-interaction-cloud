"""Check that an app subclass and the framework use the same application state, without Redis."""

import unittest
from unittest.mock import MagicMock, patch

from sic_framework.core import sic_application
from sic_framework.core.sic_application import SICApplication


class SharedApplicationStateTests(unittest.TestCase):
    def setUp(self):
        # Patch everything that reaches Redis, the process-wide handlers or the end of the process.
        for target, name in (
            (sic_application, "SICRedisConnection"),
            (sic_application, "sic_logging"),
            (sic_application.atexit, "register"),
            (sic_application.signal, "signal"),
        ):
            self.start_patch(patch.object(target, name))
        self.exit = self.start_patch(patch.object(sic_application.os, "_exit"))
        # Start without application state and restore the original state afterwards.
        self.start_patch(patch.dict(SICApplication._shared_state, clear=True))

    def start_patch(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_app_subclass_stops_devices_and_connectors_on_shutdown(self):
        device = MagicMock(connectors={})
        connector = MagicMock(_stopped=False)

        class Demo(SICApplication):
            setups = 0

            def __init__(self):
                super(Demo, self).__init__()
                Demo.setups += 1
                # Devices and connectors look up the application like this.
                SICApplication().register_device(device)
                SICApplication().register_connector(connector)

        demo = Demo()
        self.assertEqual(1, Demo.setups)

        demo.shutdown()

        device.stop_device.assert_called_once_with()
        connector.stop_component.assert_called_once_with()
        self.exit.assert_called_once_with(0)

    def test_device_is_stopped_after_an_error_of_its_connector(self):
        broken = MagicMock()
        broken.stop_component.side_effect = TimeoutError
        working = MagicMock()
        device = MagicMock(connectors={"broken": broken, "working": working})

        app = SICApplication()
        app.register_device(device)
        app.shutdown()

        working.stop_component.assert_called_once_with()
        device.stop_device.assert_called_once_with()

    def test_background_exception_reaches_the_app_subclass(self):
        class Demo(SICApplication):
            pass

        demo = Demo()
        SICApplication().report_background_exception(RuntimeError("robot stopped"))

        self.assertTrue(demo.shutdown_event.is_set())
        with self.assertRaisesRegex(RuntimeError, "robot stopped"):
            demo.check_health()


if __name__ == "__main__":
    unittest.main()
