"""Check the camera, microphone and speakers of NaoStub next to a Desktop, on an owned, temporary Redis server."""

import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import uuid

import redis

REPOSITORY = Path(__file__).resolve().parents[1]

# It needs a process of its own, because SICApplication is shared by the whole process. The camera and the audio are
# fake. The number of the camera or microphone is the value of its data, so that mixed data is noticed.
PROGRAM = """
import json
import sys
import threading
import time
from unittest.mock import MagicMock

import cv2
import numpy as np

written = []


def fake_camera(device_id, *args):
    def read():
        time.sleep(0.05)
        return True, np.full((48, 64, 3), device_id, dtype=np.uint8)

    camera = MagicMock()
    camera.read.side_effect = read
    return camera


def fake_microphone(device, **kwargs):
    def read(frames):
        time.sleep(0.05)
        return bytes([device]) * 2 * frames, False

    stream = MagicMock()
    stream.read.side_effect = read
    return stream


def fake_speakers(device, **kwargs):
    stream = MagicMock(latency=0)
    stream.write.side_effect = lambda waveform: written.append([device, len(waveform)])
    return stream


cv2.VideoCapture = fake_camera
sys.modules["sounddevice"] = MagicMock(RawInputStream=fake_microphone, RawOutputStream=fake_speakers)

from sic_framework.core.message_python2 import AudioRequest
from sic_framework.devices.common_desktop.desktop_camera import DesktopCameraConf
from sic_framework.devices.common_desktop.desktop_microphone import MicrophoneConf
from sic_framework.devices.common_desktop.desktop_speakers import SpeakersConf
from sic_framework.devices.desktop import Desktop
from sic_framework.devices.nao_stub import NaoStub


def receive(connector, get_value):
    # Return the different values in the first 10 messages
    values = []
    enough = threading.Event()

    def callback(message):
        values.append(int(get_value(message)))
        if len(values) == 10:
            enough.set()

    connector.register_callback(callback)
    enough.wait(10)
    return sorted(set(values))


def play(connector):
    # Return how much audio each device has played
    written.clear()
    connector.request(AudioRequest(bytes(8000), 44100), timeout=10)
    time.sleep(0.5)  # a second component that plays the same audio can be later
    played = {}
    for device, size in written:
        played[device] = played.get(device, 0) + size
    return played


desktop = Desktop(DesktopCameraConf(device_id=10), MicrophoneConf(device_index=11), SpeakersConf(device_index=12))
nao = NaoStub(top_camera_conf=DesktopCameraConf(device_id=20), mic_conf=MicrophoneConf(device_index=21),
              speakers_conf=SpeakersConf(device_index=22))
# Start all of them first, because they can only disturb each other when they run at the same time
connectors = [desktop.camera, nao.top_camera, desktop.mic, nao.mic, desktop.speakers, nao.speaker]
result = {
    "desktop camera": receive(desktop.camera, lambda message: message.image[0, 0, 0]),
    "top camera": receive(nao.top_camera, lambda message: message.image[0, 0, 0]),
    "bottom camera": receive(nao.bottom_camera, lambda message: message.image[0, 0, 0]),
    "desktop mic": receive(desktop.mic, lambda message: message.waveform[0]),
    "mic": receive(nao.mic, lambda message: message.waveform[0]),
    "desktop speakers": play(desktop.speakers),
    "speaker": play(nao.speaker),
}
print("RESULT " + json.dumps(result), flush=True)
"""


class NaoStubTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        executable = os.environ.get("SIC_TEST_REDIS_EXECUTABLE") or shutil.which("redis-server")
        if not executable:
            raise unittest.SkipTest("Set SIC_TEST_REDIS_EXECUTABLE or install redis-server to run integration tests")
        folder = tempfile.TemporaryDirectory(prefix="sic-nao-stub-tests-")
        cls.addClassCleanup(folder.cleanup)
        # Select an unused port and never attach to an existing/shared server.
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        password = uuid.uuid4().hex
        process = subprocess.Popen(
            # The server picks its role from the name it was started with, so do not follow the symlink.
            [str(Path(executable).absolute()), "--bind", "127.0.0.1", "--port", str(port), "--save", "",
             "--appendonly", "no", "--requirepass", password],
            cwd=folder.name,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        cls.addClassCleanup(process.wait, 10)
        cls.addClassCleanup(process.terminate)

        path = os.pathsep.join(filter(None, [str(REPOSITORY), os.environ.get("PYTHONPATH")]))
        cls.environment = dict(os.environ, DB_IP="127.0.0.1", DB_PORT=str(port), DB_PASS=password, PYTHONPATH=path,
                               PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
        with redis.Redis(port=port, password=password, socket_connect_timeout=0.2) as client:
            for _ in range(50):
                try:
                    client.ping()
                    return
                except redis.exceptions.RedisError:
                    time.sleep(0.1)
        raise RuntimeError("Temporary Redis did not become ready")

    def test_next_to_desktop(self):
        program = subprocess.run(
            [sys.executable, "-c", PROGRAM], env=self.environment,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", timeout=100,
        )
        self.assertEqual(0, program.returncode, program.stdout)
        results = [line for line in program.stdout.splitlines() if line.startswith("RESULT ")]
        self.assertEqual(1, len(results), program.stdout)
        # Each part only gives its own data, and audio is played once
        self.assertEqual(json.loads(results[0][len("RESULT "):]), {
            "desktop camera": [10],
            "top camera": [20],
            "bottom camera": [20],
            "desktop mic": [11],
            "mic": [21],
            "desktop speakers": {"12": 8000},
            "speaker": {"22": 8000},
        })


if __name__ == "__main__":
    unittest.main()
