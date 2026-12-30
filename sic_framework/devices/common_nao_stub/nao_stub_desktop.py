"""
NAO stub camera, microphone and speakers, which use the ones of the computer.

They need their own component group, because NaoStub has its own component manager. They also need their own component
classes. The name of the class is part of the channel of a component, so with the classes of Desktop, a Desktop and a
NaoStub in one application would get each other's images and audio.
"""

from sic_framework.core.connector import SICConnector
from sic_framework.devices.common_desktop.desktop_camera import DesktopCameraSensor
from sic_framework.devices.common_desktop.desktop_microphone import DesktopMicrophoneSensor
from sic_framework.devices.common_desktop.desktop_speakers import DesktopSpeakersActuator


class NaoStubCameraSensor(DesktopCameraSensor):
    """Sends the images of the camera of the computer."""


class NaoStubMicrophoneSensor(DesktopMicrophoneSensor):
    """Sends the audio of the microphone of the computer."""


class NaoStubSpeakersActuator(DesktopSpeakersActuator):
    """Plays audio on the speakers of the computer."""


class NaoStubCamera(SICConnector):
    component_class = NaoStubCameraSensor
    component_group = "NaoStub"


class NaoStubMicrophone(SICConnector):
    component_class = NaoStubMicrophoneSensor
    component_group = "NaoStub"


class NaoStubSpeakers(SICConnector):
    component_class = NaoStubSpeakersActuator
    component_group = "NaoStub"
