"""
franka.py

This module provides the Franka device class and starts Franka-related components automatically.
"""

import threading

from sic_framework import SICComponentManager, utils
from sic_framework.devices.device import SICDeviceManager
from sic_framework.devices.common_franka.franka_motion import (
    FrankaMotion,
    FrankaMotionActuator,
)
from sic_framework.devices.common_franka.franka_motion_recorder import (
    FrankaMotionRecorder,
    FrankaMotionRecorderActuator,
)

franka_active = False

class Franka(SICDeviceManager):
    """
    Franka device interface that automatically starts the component manager
    in a background thread on first initialization.
    """

    def __init__(self, motion_conf=None):
        """
        Initialize the Franka device with the given motion configuration
        :param motion_conf: Configuration for the Franka motion component
        """
        super().__init__(ip="127.0.0.1")
        self.manager = None
        self.configs[FrankaMotion] = motion_conf

        global franka_active
        if not franka_active:
            # SICApplication stops this manager with stop_device(). Hosted, so that the manager
            # does not stop earlier by itself and does not end the process.
            self.manager = SICComponentManager(
                franka_component_list,
                client_id=utils.get_ip_adress(),
                auto_serve=False,
                component_group="Franka",
                hosted=True,
            )
            
            # SICApplication only has a weak reference to the device. The use of self in this thread keeps the
            # device alive, so that it is also stopped when the program no longer uses it.
            def managed_serve():
                try:
                    self.manager.serve()
                finally:
                    # Ensure cleanup happens even if serve exits unexpectedly
                    self.manager.stop_component_manager()
            
            # Run serve in a thread
            self.thread = threading.Thread(
                target=managed_serve,
                name="FrankaComponentManager-singleton",
                daemon=True
            )
            self.thread.start()

            franka_active = True

    def stop_device(self):
        """
        Stop the Franka device and all its components.
        """
        global franka_active

        # Another Franka can have started a manager since this one stopped, so only reset the flag for our own
        if self._stop_hosted_manager():
            franka_active = False

    @property
    def motion_recorder(self):
        """
        Get the Franka motion recorder connector.
        :return: The FrankaMotionRecorder connector.
        """
        return self._get_connector(FrankaMotionRecorder)

    @property
    def motion(self):
        """
        Get the Franka motion connector.
        :return: The FrankaMotion connector.
        """

        return self._get_connector(FrankaMotion)


franka_component_list = [FrankaMotionRecorderActuator, FrankaMotionActuator]


if __name__ == '__main__':
    SICComponentManager(franka_component_list, component_group="Franka")
