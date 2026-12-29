"""
Check that the cameras send their colors in the order blue, green, red (BGR).

A camera with another order gives no error, only wrong colors. The cameras are replaced by a blue image.
"""

import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

from sic_framework.core.sensor_python2 import SICSensor
from sic_framework.devices.common_desktop import desktop_camera
from sic_framework.devices.common_desktop.desktop_camera import DesktopCameraConf, DesktopCameraSensor
from sic_framework.devices.common_naoqi.naoqi_camera import NaoqiCameraConf
from sic_framework.devices.common_reachy_mini.reachy_mini_camera import ReachyMiniCameraConf, ReachyMiniCameraSensor

BLUE_IN_BGR = [255, 0, 0]
BLUE_IN_RGB = [0, 0, 255]


def blue_frame():
    """Make a blue image, as OpenCV and the SDK of the Reachy Mini give it."""
    frame = np.zeros((48, 64, 3), dtype=np.uint8)
    frame[:] = BLUE_IN_BGR
    return frame


def fake_sensor_init(conf):
    def fake_init(self, *args, **kwargs):
        self.params = conf
        self.logger = mock.Mock()
        self._signal_to_stop = threading.Event()

    return mock.patch.object(SICSensor, "__init__", fake_init)


def desktop_color(conf):
    camera = mock.Mock()
    camera.read.return_value = (True, blue_frame())
    with fake_sensor_init(conf), mock.patch.object(desktop_camera.cv2, "VideoCapture", return_value=camera):
        return DesktopCameraSensor().execute().image[0, 0].tolist()


def reachy_color(conf):
    with fake_sensor_init(conf), mock.patch.object(ReachyMiniCameraSensor, "__init__", SICSensor.__init__):
        sensor = ReachyMiniCameraSensor()
    sensor.mini = SimpleNamespace(media=SimpleNamespace(get_frame=blue_frame))
    return sensor.execute().image[0, 0].tolist()


class CameraColorTests(unittest.TestCase):
    def test_computer(self):
        self.assertEqual(desktop_color(DesktopCameraConf()), BLUE_IN_BGR)
        self.assertEqual(desktop_color(DesktopCameraConf(flip_rgb=True)), BLUE_IN_RGB)

    def test_nao_stub(self):
        # The stub gives the settings of a NAO camera to the camera of the computer
        self.assertEqual(desktop_color(NaoqiCameraConf()), BLUE_IN_BGR)

    def test_reachy_mini(self):
        self.assertEqual(reachy_color(ReachyMiniCameraConf()), BLUE_IN_BGR)
        self.assertEqual(reachy_color(ReachyMiniCameraConf(flip_rgb=True)), BLUE_IN_RGB)


if __name__ == "__main__":
    unittest.main()
