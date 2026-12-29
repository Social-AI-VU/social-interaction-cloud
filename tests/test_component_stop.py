"""Check that an actuator releases its resources when it stops, and not before its own loop has ended."""

import threading
import time
import unittest
from unittest.mock import Mock, patch

from sic_framework.core import component_python2
from sic_framework.core.actuator_python2 import SICActuator


class RecordingActuator(SICActuator):
    COMPONENT_STOP_TIMEOUT = 0.5

    def __init__(self):
        super().__init__(redis=Mock())
        self.events = []

    @staticmethod
    def get_inputs():
        return []

    @staticmethod
    def get_output():
        return None

    def execute(self, request):
        return None

    def _cleanup(self):
        self.events.append("cleanup")


class LoopActuator(RecordingActuator):
    HAS_OWN_LOOP = True

    def run_loop(self):
        self._signal_to_stop.wait()
        time.sleep(0.1)
        self.events.append("loop ended")
        self._stopped.set()


class ActuatorStopTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(component_python2.sic_logging, "get_sic_logger")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_actuator_without_a_loop_cleans_up(self):
        actuator = RecordingActuator()
        actuator.stop()
        self.assertEqual(["cleanup"], actuator.events)

    def test_actuator_with_a_loop_cleans_up_after_the_loop(self):
        actuator = LoopActuator()
        thread = threading.Thread(target=actuator.run_loop, daemon=True)
        thread.start()
        actuator.stop()
        thread.join(5)
        self.assertEqual(["loop ended", "cleanup"], actuator.events)

    def test_actuator_does_not_clean_up_while_its_loop_is_busy(self):
        actuator = LoopActuator()  # The loop never runs, so it never says that it ended
        actuator.stop()
        self.assertEqual([], actuator.events)

    def test_actuator_does_not_clean_up_during_a_request(self):
        actuator = RecordingActuator()
        actuator._begin_active_call()
        actuator.stop()
        self.assertEqual([], actuator.events)


if __name__ == "__main__":
    unittest.main()
