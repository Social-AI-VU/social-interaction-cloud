"""
Check that the face detection service finds a face with the installed version of OpenCV.

These tests use the real model. They must fail, and not skip, when OpenCV no longer supports it.
The component is created with SICService.__init__ replaced, which skips Redis.
"""

import os
import threading
import unittest
from unittest import mock

import cv2
import numpy as np

from sic_framework.core.service_python2 import SICService
from sic_framework.services.face_detection.face_detection import FaceDetectionComponent, FaceDetectionConf

PHOTO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "face.jpg")
# A point between the eyes and the mouth in the photo
NOSE = (225, 125)


def make_component(conf):
    def fake_init(self, *args, **kwargs):
        self.params = conf
        self._signal_to_stop = threading.Event()

    with mock.patch.object(SICService, "__init__", fake_init):
        return FaceDetectionComponent()


class FaceDetectionTests(unittest.TestCase):
    def setUp(self):
        self.photo = cv2.imread(PHOTO)

    def assert_one_face_at(self, faces, x, y):
        self.assertEqual(len(faces), 1)
        face = faces[0]
        self.assertTrue(face.x < x < face.x + face.w and face.y < y < face.y + face.h, str(face))

    def test_finds_the_face_in_images_of_different_sizes(self):
        component = make_component(FaceDetectionConf(minW=50, minH=50))

        # The largest is scaled down inside the service, and its box must be scaled back
        for factor in (1, 3, 1.25):
            with self.subTest(factor=factor):
                image = cv2.resize(self.photo, None, fx=factor, fy=factor)
                faces = component.detect(image).bboxes
                self.assert_one_face_at(faces, NOSE[0] * factor, NOSE[1] * factor)
                self.assertGreater(faces[0].confidence, 0.7)
                self.assertIs(type(faces[0].x), int)

    def test_finds_nothing_in_an_empty_image(self):
        component = make_component(FaceDetectionConf(minW=1, minH=1))

        self.assertEqual(component.detect(np.zeros((480, 640, 3), dtype=np.uint8)).bboxes, [])

    def test_leaves_out_faces_that_are_too_small(self):
        component = make_component(FaceDetectionConf(minW=50, minH=300))

        self.assertEqual(component.detect(self.photo).bboxes, [])

    def test_accepts_a_configuration_of_an_older_version(self):
        conf = FaceDetectionConf(minW=50, minH=50)
        del conf.min_confidence, conf.max_image_size

        self.assert_one_face_at(make_component(conf).detect(self.photo).bboxes, *NOSE)


if __name__ == "__main__":
    unittest.main()
