"""
NaoStub: A stub implementation of the NAO robot interface for testing and development.

This device provides the same interface as the real NAO robot but uses Desktop sensors/actuators
where possible. For NAO-specific actuators (motion, LEDs, stiffness, etc.), it logs the actions
instead of executing them.

Useful for:
- Testing NAO applications without a physical robot
- Developing NAO applications on a desktop/laptop
- Rapid prototyping of NAO behaviors
"""

import threading

from sic_framework.core.component_manager_python2 import SICComponentManager
from sic_framework.core import utils, sic_logging
from sic_framework.devices.device import SICDeviceManager
from sic_framework.devices.common_nao_stub import (
    NaoStubCamera,
    NaoStubMicrophone,
    NaoStubSpeakers,
    NaoStubMotion,
    NaoStubMotionRecorder,
    NaoStubTTS,
    NaoStubStiffness,
    NaoStubAutonomous,
    NaoStubLEDs,
    NaoStubButtons,
    NaoStubTracker,
    NaoStubLookAt,
    # Actuator/Sensor classes
    NaoStubCameraSensor,
    NaoStubMicrophoneSensor,
    NaoStubSpeakersActuator,
    NaoStubMotionActuator,
    NaoStubMotionRecorderActuator,
    NaoStubTTSActuator,
    NaoStubStiffnessActuator,
    NaoStubAutonomousActuator,
    NaoStubLEDsActuator,
    NaoStubButtonsSensor,
    NaoStubTrackerActuator,
    NaoStubLookAtActuator,
)

# Global flag to ensure only one Desktop component manager is started
_nao_stub_active = False


class NaoStub(SICDeviceManager):
    """
    NAO robot stub implementation.
    
    Provides the same interface as the real NAO robot but uses Desktop sensors/actuators
    where possible. NAO-specific actuators are stubbed with logging.
    
    Mappings:
    - top_camera, bottom_camera -> Desktop camera
    - mic -> Desktop microphone
    - speaker -> Desktop speakers
    - tts, motion, stiffness, autonomous, leds, buttons, tracker, look_at, motion_record -> Stub (logging only)
    
    Example usage:
        nao = NaoStub()
        nao.tts.request(NaoqiTextToSpeechRequest("Hello!"))  # Will log the text
        nao.motion.request(NaoPostureRequest("Stand", 0.5))  # Will log the action
    """
    
    def __init__(self, ip="", sic_version=None, dev_test=False, test_repo=None, top_camera_conf=None, bottom_camera_conf=None, mic_conf=None, speakers_conf=None, tts_conf=None):
        """
        Initialize the NaoStub device.
        
        Args:
            top_camera_conf: Configuration for the desktop camera (optional)
            bottom_camera_conf: The same. Both cameras are one desktop camera, so this replaces top_camera_conf (optional)
            mic_conf: Configuration for the desktop microphone (optional)
            speakers_conf: Configuration for the desktop speakers (optional)
            tts_conf: Not used, because the text-to-speech only logs the text (optional)
        """
        # Initialize as a local device (like Desktop)
        super(NaoStub, self).__init__(ip="127.0.0.1")
        
        # Store configurations
        if top_camera_conf is not None:
            self.configs[NaoStubCamera] = top_camera_conf
        if bottom_camera_conf is not None:
            self.configs[NaoStubCamera] = bottom_camera_conf

        self.configs[NaoStubMicrophone] = mic_conf
        self.configs[NaoStubSpeakers] = speakers_conf
        
        # Get logger
        self.logger = sic_logging.get_sic_logger(
            "NaoStub",
            client_id=self.device_ip,
            redis=self._redis,
            client_logger=False
        )
        
        global _nao_stub_active
        self.manager = None
        
        # Start component manager if not already running
        if not _nao_stub_active:
            stub_components = [
                # Components that use the camera, microphone and speakers of the computer
                NaoStubMicrophoneSensor,
                NaoStubCameraSensor,
                NaoStubSpeakersActuator,
                # Stub components
                NaoStubTTSActuator,
                NaoStubMotionActuator,
                NaoStubMotionRecorderActuator,
                NaoStubStiffnessActuator,
                NaoStubAutonomousActuator,
                NaoStubLEDsActuator,
                NaoStubButtonsSensor,
                NaoStubTrackerActuator,
                NaoStubLookAtActuator,
            ]
            
            # SICApplication stops this manager with stop_device(). Hosted, so that the manager
            # does not stop earlier by itself and does not end the process.
            self.manager = SICComponentManager(
                stub_components,
                client_id=utils.get_ip_adress(),
                auto_serve=False,
                component_group="NaoStub",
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
                name="NaoStubComponentManager-singleton",
                daemon=True
            )
            self.thread.start()
            
            _nao_stub_active = True
        
        self.logger.info("NaoStub initialized - using Desktop sensors/actuators with NAO interface")
    
    def stop_device(self):
        """Stop the stub and all its components."""
        global _nao_stub_active

        # Another NaoStub can have started a manager since this one stopped, so only reset the flag for our own
        if self._stop_hosted_manager():
            _nao_stub_active = False

    # Desktop-backed properties (actual functionality)
    @property
    def top_camera(self):
        """Top camera (maps to Desktop camera)."""
        return self._get_connector(NaoStubCamera)
    
    @property
    def bottom_camera(self):
        """Bottom camera (maps to Desktop camera - same as top)."""
        return self._get_connector(NaoStubCamera)
    
    @property
    def mic(self):
        """Microphone (maps to Desktop microphone)."""
        return self._get_connector(NaoStubMicrophone)
    
    @property
    def speaker(self):
        """Speaker (maps to Desktop speakers)."""
        return self._get_connector(NaoStubSpeakers)
    
    @property
    def tts(self):
        """Text-to-speech (stub - logs the text)."""
        return self._get_connector(NaoStubTTS)
    
    # Stub properties (logging only)
    @property
    def motion(self):
        """Motion actuator (stub - logs actions)."""
        return self._get_connector(NaoStubMotion)
    
    @property
    def motion_record(self):
        """Motion recorder (stub - logs actions)."""
        return self._get_connector(NaoStubMotionRecorder)
    
    @property
    def stiffness(self):
        """Stiffness actuator (stub - logs actions)."""
        return self._get_connector(NaoStubStiffness)
    
    @property
    def autonomous(self):
        """Autonomous behavior (stub - logs actions)."""
        return self._get_connector(NaoStubAutonomous)
    
    @property
    def leds(self):
        """LED actuator (stub - logs actions)."""
        return self._get_connector(NaoStubLEDs)
    
    @property
    def buttons(self):
        """Button sensor (stub - logs registrations)."""
        return self._get_connector(NaoStubButtons)
    
    @property
    def tracker(self):
        """Tracker actuator (stub - logs actions)."""
        return self._get_connector(NaoStubTracker)
    
    @property
    def look_at(self):
        """Look-at actuator (stub - logs actions)."""
        return self._get_connector(NaoStubLookAt)
    
    def motion_streaming(self, input_source=None):
        """
        Motion streaming (stub - logs action).
        
        Args:
            input_source: The input source for motion streaming (optional).
        
        Returns:
            None - motion streaming not supported in stub.
        """
        self.logger.info("NaoStub.motion_streaming: Streaming requested (stub - no actual streaming)")
        self.logger.warning("Motion streaming is not supported in NaoStub")
        return None

