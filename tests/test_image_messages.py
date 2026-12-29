"""Check that images arrive upright and with the right colors when TurboJPEG is not installed."""

import unittest
from unittest import mock

import numpy as np

from sic_framework.core import message_python2
from sic_framework.core.message_python2 import CompressedImageMessage, FakeTurboJpeg, SICMessage


def make_image():
    """Make an image with a different color in each corner, so that every flip or color swap is visible."""
    image = np.zeros((96, 128, 3), dtype=np.uint8)
    image[:48, :64] = (220, 30, 30)
    image[:48, 64:] = (30, 220, 30)
    image[48:, :64] = (30, 30, 220)
    image[48:, 64:] = (200, 200, 200)
    return image


class FallbackImageTests(unittest.TestCase):
    def setUp(self):
        # Use the fallback also when TurboJPEG is installed
        patcher = mock.patch.object(message_python2, "turbojpeg", FakeTurboJpeg())
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_image_is_the_same_after_sending(self):
        image = make_image()

        received = SICMessage.deserialize(CompressedImageMessage(image).serialize()).image

        self.assertEqual(received.shape, image.shape)
        difference = np.abs(received.astype(int) - image.astype(int)).mean()
        self.assertLess(difference, 5)

    def test_jpeg_has_the_color_order_of_turbojpeg(self):
        # The other side can use TurboJPEG, which reads the array as blue, green, red
        from io import BytesIO

        from PIL import Image

        blue = np.zeros((32, 32, 3), dtype=np.uint8)
        blue[:, :, 0] = 255

        red_value, _, blue_value = Image.open(BytesIO(FakeTurboJpeg().encode(blue))).getpixel((16, 16))

        self.assertGreater(blue_value, 200)
        self.assertLess(red_value, 50)


if __name__ == "__main__":
    unittest.main()
