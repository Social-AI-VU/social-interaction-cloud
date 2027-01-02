from setuptools import find_packages, setup
import io
import sys

# Basic (bare minimum) requirements for local machine
requirements = [
    "numpy",
    "opencv-python>=4.8.1.78",  # the oldest version tested with the face detection model
    "paramiko",
    "Pillow",
    "sounddevice",
    "PyTurboJPEG",
    "redis",
    "scp",
    "six",
    "dotenv",
]

# Dependencies specific to each component or server.
# NOTE: Older setuptools on Python 2.7 is very strict about extras syntax.
# To keep installs working on Pepper/NAO (Python 2), we disable extras_require there.
if sys.version_info[0] == 2:
    extras_require = {}
else:
    extras_require = {
        "dev": [
            "black==26.10.1",
            "isort==5.13.2",
            "pre-commit==4.0.1",
            "twine",
            "wheel",
        ],
        "dialogflow": [
            "google-cloud-dialogflow",
        ],
        "dialogflow-cx": [
            "google-cloud-dialogflow-cx",
        ],
        "google-stt": [
            "google-cloud-speech",
        ],
        "google-tts": [
            "google-cloud-texttospeech",
        ],
        "face-detection-dnn": [
            "matplotlib",
            "pandas",
            "pyyaml",
            "torch",
            "torchvision",
            "tqdm",
            "requests",
        ],
        "face-recognition": [
            "scikit-learn",
            "torch",
            "torchvision",
        ],
        "object-detection": [
            "ultralytics",
        ],
        "datastore": [
            "openai>=1.58.0",  # makes the embeddings for vector search
            "pypdf",
        ],
        "llm": [
            "openai>=1.58.0",
        ],
        "nlu": [
            "openai>=1.58.0",
        ],
        "llm-anthropic": [
            "openai>=1.58.0",
            "anthropic>=2.0.0,<3",  # a new major version can use a new version of the API
        ],
        "openai-gpt": [
            "openai>=1.58.0",
            "python-dotenv",
        ],
        "webserver": [
            "Flask",
            "Flask-SocketIO",
        ],
        "whisper-speech-to-text": [
            "openai>=1.52.2",
            "SpeechRecognition>=3.11.0",
            "openai-whisper",
            "soundfile",
            "python-dotenv",
        ],
        "alphamini": [
            "alphamini",
            "protobuf==3.20.3",
            "websockets==13.1",
        ],
        # There is another dependency needed for Franka but it requires manual installation- panda-python
        # See Installation point 3 for instructions on installing the correct version: https://socialrobotics.atlassian.net/wiki/spaces/CBSR/pages/2412675074/Getting+started+with+Franka+Emika+Research+3#Installation%3A
        "franka": [
            "pyspacemouse",
            "scipy",
            "numpy<2.0.0",  # numpy 2.0.0 is not compatible with panda_py
        ],
        "docs": [
            "sphinx",
            "sphinx-togglebutton",
            "sphinx-rtd-theme",
            "sphinx-copybutton",
            # The API pages need these two for real. The other optional packages are mocked in docs/source/conf.py
            "mcp>=1.0,<2",  # FastMCP is gone in version 2
            "openai>=1.58.0",
        ],
        "voice-detection": [
            "silero-vad>=6.3,<7",
            "onnxruntime",
            "torch",  # needed by silero-vad
            "torchaudio",  # used for resampling
            "numpy",
        ],
        "nebula": [
            "openai>=1.58.0",
            "python-dotenv",
        ],
        "sortformer": [
            "pandas",
            "torch==2.14.1+cu130",
            "torchvision==0.29.1+cu130",
            "nemo_toolkit[asr]==2.7.3",
            "huggingface-hub==0.36.0",
        ],  # requires a flag to set the URL, e.g. pip install .[asr] --extra-index-url https://download.pytorch.org/whl/cu130
        "reachy-mini": [
            "reachy-mini[mujoco]>=1.14.0",
        ],
        "elevenlabs-tts": [
            "requests",
            "websockets==13.1",
        ],
        "localvqe": [
            "numpy",
            "sic-localvqe-native>=0.1.0,<0.2",  # compiled library, built by native/localvqe
        ],
        "mcp": [
            "langchain-mcp-adapters>=0.1.0",
            "langchain>=0.3",
            "langchain-openai>=0.2",
            "langgraph>=1.0",
            "mcp>=1.0",
            "python-dotenv>=1.0.0",
        ],
        "local-whisper-stt": [
            "faster-whisper",
            "SpeechRecognition>=3.11.0",
        ],
        "local-whisper-stt-mac": [
            "mlx-whisper",
            "SpeechRecognition>=3.11.0",
        ],
    }
    # The local node needs the packages of every service that it can host
    extras_require["local-node"] = ["pyyaml"] + extras_require["llm"]
    # Everything that the tests need. Without these packages, tests are skipped
    extras_require["test"] = (
        extras_require["dialogflow"]
        + extras_require["llm-anthropic"]
        + extras_require["local-node"]
        + extras_require["mcp"]
        + extras_require["voice-detection"]
        + extras_require["webserver"]
        + ["SpeechRecognition>=3.11.0"]  # the speech detection of the Whisper services, without a model
    )

setup(
    name="social-interaction-cloud",
    version="2.7.5",
    author="Mike Ligthart",
    author_email="m.e.u.ligthart@vu.nl",
    license="Apache-2.0",
    long_description=io.open("README.md", encoding="utf-8").read(),
    long_description_content_type="text/markdown",
    packages=find_packages(),
    package_data={
        "sic_framework": [
            "docker/**",
        ],
        "sic_framework.services.face_detection": [
            "face_detection_yunet_2026may.onnx",
            "face_detection_yunet_LICENSE.txt",
        ],
        "lib.libturbojpeg.lib32": [
            "libturbojpeg.so.0",
        ],
    },
    install_requires=requirements,
    extras_require=extras_require,
    # TODO this doesn't work with Python 2.7
    # python_requires=">=2.7, !=3.0.*, !=3.1.*, !=3.2.*, !=3.3.*, !=3.4.*, !=3.5.*, !=3.6.*, !=3.7.*, !=3.8.*, !=3.9.*, <3.13",
    entry_points={
        "console_scripts": [
            "run-dialogflow=sic_framework.services.dialogflow:main",
            "run-dialogflow-cx=sic_framework.services.dialogflow_cx:main",
            "run-face-detection=sic_framework.services.face_detection:main",
            "run-llm=sic_framework.services.llm.llm_service:main",
            "run-nlu=sic_framework.services.nlu.nlu_service:main",
            "run-gpt=sic_framework.services.llm.openai_gpt:main",
            "run-whisper=sic_framework.services.openai_whisper_stt:main",
            "run-webserver=sic_framework.services.webserver.webserver_service:main",
            "run-google-tts=sic_framework.services.google_tts.google_tts:main",
            "run-elevenlabs-tts=sic_framework.services.elevenlabs_tts.elevenlabs_tts:main",
            "run-tts=sic_framework.services.tts.tts_service:main",
            "run-google-stt=sic_framework.services.google_stt.google_stt:main",
            "run-object-detection=sic_framework.services.object_detection:main",
            "run-voice-detection=sic_framework.services.voice_detection:main",
            "run-localvqe=sic_framework.services.localvqe.localvqe_service:main",
            "run-nebula=sic_framework.services.llm.nebula:main",
            "run-redis=sic_framework.services.datastore.redis_datastore:main",
            "run-sortformer=sic_framework.services.streaming_sortformer.stm_sortformer:main",
            "run-nao-mcp=sic_framework.mcp.nao.nao_mcp_server:main",
            "run-pepper-mcp=sic_framework.mcp.pepper.pepper_mcp_server:main",
            "run-local-whisper=sic_framework.services.local_whisper_stt.local_whisper:main",
            "run-local-node=sic_framework.node.host:main",
        ],
    },
)
