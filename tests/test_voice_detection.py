"""
Tests for the voice detection component with the Silero VAD ONNX model.

The component is created without Redis. The model is loaded from the silero-vad package, so no
network access is needed. Requires the voice-detection extra; skipped without it.
"""

import logging
import unittest
from unittest import mock

import numpy as np

try:
    from sic_framework.core.message_python2 import AudioMessage
    from sic_framework.core.service_python2 import SICMessageDictionary, SICService
    from sic_framework.services.voice_detection.voice_detection import (
        VoiceDetectionComponent,
        VoiceDetectionConf,
    )
except ImportError as e:  # pragma: no cover
    raise unittest.SkipTest("voice-detection extra not installed: {}".format(e))


def make_component():
    def fake_init(self, *args, **kwargs):
        self.params = VoiceDetectionConf()
        self.logger = mock.Mock(wraps=logging.getLogger("test_voice_detection"))

    with mock.patch.object(SICService, "__init__", fake_init):
        return VoiceDetectionComponent()


def run_audio(component, samples, sample_rate, chunk_seconds=0.25):
    """Feed int16 samples in microphone-sized chunks; return the output messages."""
    outputs = []
    chunk = int(sample_rate * chunk_seconds)
    for i in range(0, len(samples), chunk):
        inputs = SICMessageDictionary()
        inputs.add(AudioMessage(samples[i : i + chunk].tobytes(), sample_rate))
        output = component.execute(inputs)
        if output is not None:
            outputs.append(output)
    return outputs


class TestVoiceDetectionOnnx(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.component = make_component()

    def setUp(self):
        self.component.logger.reset_mock()
        self.component.audio_buffer = []
        self.component.current_speech_state = False

    def test_silence_at_16k_is_not_speech(self):
        outputs = run_audio(self.component, np.zeros(16000 * 2, dtype=np.int16), 16000)

        self.assertFalse(any(o.is_speaking for o in outputs))
        self.component.logger.error.assert_not_called()

    def test_silence_at_44k_is_resampled_and_not_speech(self):
        outputs = run_audio(self.component, np.zeros(44100 * 2, dtype=np.int16), 44100)

        self.assertFalse(any(o.is_speaking for o in outputs))
        self.component.logger.error.assert_not_called()

    def test_model_returns_speech_probability_for_a_chunk(self):
        import torch

        probability = self.component.model(torch.zeros(512), 16000)

        self.assertGreaterEqual(float(probability), 0.0)
        self.assertLess(float(probability), 0.5)


if __name__ == "__main__":
    unittest.main()
