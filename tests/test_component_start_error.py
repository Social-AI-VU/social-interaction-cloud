"""Check that an application sees why a component did not start, without a Redis server."""

import unittest
from unittest.mock import patch

from sic_framework.core import component_manager_python2 as cm
from sic_framework.core import connector as connector_module
from sic_framework.core.connector import SICConnector
from sic_framework.core.message_python2 import SICMessage


class ErrorWithTwoArguments(Exception):
    """Can be pickled but not unpickled, like the errors of some API clients."""

    def __init__(self, message, status):
        super().__init__(message)
        self.status = status


class FailingComponent:
    """Stands in for a component that raises an error in its __init__."""

    COMPONENT_STARTUP_TIMEOUT = 1
    error = ValueError("the reason")

    def __init__(self, **kwargs):
        raise self.error

    @classmethod
    def get_component_name(cls):
        return cls.__name__


class FailingConnector(SICConnector):
    component_class = FailingComponent
    component_group = "Failing"


class ComponentStartErrorTests(unittest.TestCase):
    def setUp(self):
        self.start_patch(cm, "SICRedisConnection")
        self.start_patch(cm.sic_logging, "get_sic_logger")
        self.start_patch(connector_module.sic_logging, "get_sic_logger")

        app = self.start_patch(connector_module, "SICApplication").return_value
        app.client_ip = "10.0.0.1"
        app.get_redis_instance.return_value.request.side_effect = self.answer_request

        self.manager = cm.SICComponentManager(
            [FailingComponent], auto_serve=False, component_group="Failing", hosted=True
        )

    def start_patch(self, target, name):
        patcher = patch.object(target, name)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def answer_request(self, channel, request, **kwargs):
        """Pass a start request to the manager and send its reply back as Redis would, in bytes."""
        if isinstance(request, cm.SICStartComponentRequest):
            return SICMessage.deserialize(self.manager.start_component(request).serialize())
        raise TimeoutError("no component to ping")

    def assert_start_fails_with(self, error):
        with patch.object(FailingComponent, "error", error):
            with self.assertRaisesRegex(RuntimeError, "the reason"):
                FailingConnector()

    def test_application_sees_the_reason(self):
        self.assert_start_fails_with(ValueError("the reason"))

    def test_application_sees_the_reason_of_an_error_that_cannot_be_unpickled(self):
        self.assert_start_fails_with(ErrorWithTwoArguments("the reason", 401))


if __name__ == "__main__":
    unittest.main()
