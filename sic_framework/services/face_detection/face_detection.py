import threading
from pathlib import Path

import cv2
import numpy as np

from sic_framework.core.commands import service_command
from sic_framework.core import sic_logging
from sic_framework.core.utils_cv2 import draw_bbox_on_image
from sic_framework.core.component_manager_python2 import SICComponentManager
from sic_framework.core.service_python2 import SICService
from sic_framework.core.connector import SICConnector
from sic_framework.core.message_python2 import (
    BoundingBox,
    BoundingBoxesMessage,
    CompressedImageMessage,
    CompressedImageRequest,
    SICConfMessage,
    SICMessage,
)


class FaceDetectionConf(SICConfMessage):
    """
    Face detection configuration.

    All sizes are in pixels of the image that the service receives.

    :param minW: Minimum width of a face. Smaller faces are left out.
    :type minW: int
    :param minH: Minimum height of a face. Smaller faces are left out.
    :type minH: int
    :param min_confidence: How certain the detector must be that something is a face, from 0 to 1.
    :type min_confidence: float
    :param max_image_size: Larger images are first scaled down until their longest side has this size. That is faster,
        and faces that fill a large image are only found this way. Use a higher value to find small faces in large
        images, together with a lower minW and minH. Use None to never scale down.
    :type max_image_size: int | None
    """

    # Also on the class, for configurations made by an older SIC version
    min_confidence = 0.7
    max_image_size = 640

    def __init__(self, minW=110, minH=150, min_confidence=0.7, max_image_size=640):
        SICConfMessage.__init__(self)

        # Define min window size to be recognized as a face_img
        self.minW = minW
        self.minH = minH
        self.min_confidence = min_confidence
        self.max_image_size = max_image_size


class FaceDetectionComponent(SICService):
    """
    Finds faces with the YuNet model, which runs on the CPU with OpenCV.
    """

    def __init__(self, *args, **kwargs):
        super(FaceDetectionComponent, self).__init__(*args, **kwargs)
        model_path = Path(__file__).parent.resolve() / "face_detection_yunet_2026may.onnx"
        # The size is set again for every image
        self.detector = cv2.FaceDetectorYN.create(str(model_path), "", (320, 320))
        # Messages and requests arrive in different threads, and the detector remembers the size of the image
        self._detector_lock = threading.Lock()

    @staticmethod
    def get_inputs():
        return [CompressedImageMessage, CompressedImageRequest]

    @staticmethod
    def get_conf():
        return FaceDetectionConf()

    @staticmethod
    def get_output():
        """
        Will return a BoundingBoxesMessage.
        """
        return [BoundingBoxesMessage]

    def on_message(self, message):
        self.output_message(self.detect(message.image))

    def on_request(self, request):
        return self.detect(request.image)

    def detect(self, image):

        if self._signal_to_stop.is_set():
            # return the image as is
            return BoundingBoxesMessage([])
        
        # The model works equally well with RGB and BGR images
        img = np.ascontiguousarray(image, dtype=np.uint8)
        height, width = img.shape[:2]

        scale = 1.0
        if self.params.max_image_size:
            scale = min(1.0, float(self.params.max_image_size) / max(height, width))
        if scale < 1.0:
            size = (max(1, int(round(width * scale))), max(1, int(round(height * scale))))
            img = cv2.resize(img, size, interpolation=cv2.INTER_AREA)

        with self._detector_lock:
            self.detector.setInputSize((img.shape[1], img.shape[0]))
            self.detector.setScoreThreshold(float(self.params.min_confidence))
            _, detections = self.detector.detect(img)

        faces = []
        # Each detection has the box, ten values for the eyes, nose and mouth, and the confidence
        for detection in detections if detections is not None else []:
            # Plain Python numbers, because a robot cannot always read the number types of a newer numpy
            x, y, w, h = [int(round(float(value) / scale)) for value in detection[:4]]
            if w >= self.params.minW and h >= self.params.minH:
                faces.append(BoundingBox(x, y, w, h, confidence=float(detection[14])))

        return BoundingBoxesMessage(faces)

    def stop(self, *args):
        """
        Stop the face detection component.
        """
        super(FaceDetectionComponent, self).stop(*args)


class FaceDetection(SICConnector):
    component_class = FaceDetectionComponent
    component_group = "FaceDetection"


@service_command
def main():
    SICComponentManager([FaceDetectionComponent], component_group="FaceDetection")


if __name__ == "__main__":
    main()