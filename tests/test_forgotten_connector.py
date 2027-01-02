"""Check that a program stops its components when it no longer has their connectors, on an owned, temporary Redis."""

import subprocess
import sys
import time
import unittest

import test_local_device_exit

# It needs a process of its own, because SICApplication is shared by the whole process
PROGRAM = """
import sys
import time
from sic_framework.core.actuator_python2 import SICActuator
from sic_framework.core.component_manager_python2 import SICComponentManager
from sic_framework.core.connector import SICConnector
from sic_framework.core.message_python2 import SICMessage


class EchoComponent(SICActuator):
    @staticmethod
    def get_inputs():
        return []

    @staticmethod
    def get_output():
        return SICMessage

    def execute(self, request):
        return SICMessage()


class Echo(SICConnector):
    component_class = EchoComponent
    component_group = "EchoTest"


manager = SICComponentManager([EchoComponent], auto_serve=False, component_group="EchoTest", hosted=True)


def main():
    connector = Echo()


{calls}
print("STOPPING {{}}".format(time.time()), flush=True)
"""


class ForgottenConnectorTests(unittest.TestCase):
    check_stop = test_local_device_exit.LocalDeviceExitTests.check_stop

    @classmethod
    def setUpClass(cls):
        # Start a temporary Redis server and set cls.environment
        test_local_device_exit.LocalDeviceExitTests.setUpClass.__func__(cls)

    def check_one_component_stopped(self, calls):
        result = subprocess.run(
            [sys.executable, "-c", PROGRAM.format(calls=calls)], env=self.environment,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", timeout=30,
        )
        end = time.time()
        self.assertEqual(0, result.returncode, result.stdout)
        output = self.check_stop(result.stdout, end)
        self.assertEqual(1, output.count("stopped successfully"), output)

    def test_connector_that_python_removed(self):
        self.check_one_component_stopped("main()")

    def test_connector_that_was_replaced(self):
        # Both connectors have the same channel, so there is only one component to stop
        self.check_one_component_stopped("first = Echo()\nsecond = Echo()")


if __name__ == "__main__":
    unittest.main()
