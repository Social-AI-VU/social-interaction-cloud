# SIC tests

The tests need no cloud services, keys or robots. They use Python's standard-library
`unittest` runner. Run all of them from the repository root:

```sh
python -m unittest discover -s tests -p 'test_*.py' -v
```

Some tests need an optional part of SIC or a Redis server. They are skipped when it is
missing, so check the number of skipped tests. To run everything, install the `test` extra:

```sh
pip install -e ".[test]"
```

| Test files | What they check | Needs |
| --- | --- | --- |
| `test_component_*.py`, `test_sic_application_shared_state.py` | Starting, stopping and shared state of components and applications | |
| `test_forgotten_connector.py` | That a program stops its components at the end, also without their connectors | Redis |
| `test_last_log_messages.py` | That a stop shows all log messages that were sent before it, and does not hang | Redis |
| `test_local_device_exit.py` | Programs with a Desktop or NaoStub stop quickly and without errors, and can start the device again | Redis |
| `test_nao_stub.py` | The camera, microphone and speakers of NaoStub, also next to a Desktop in the same program | Redis |
| `test_exit_code.py` | The exit code of a program, and that SSH is still open when a robot is stopped | |
| `test_reachy_mini_daemon.py` | How long SIC waits for the Reachy Mini daemon, and its errors | |
| `test_service_*.py` | How services process messages and what they log | `voice-detection` for one test |
| `test_hidden_keys.py` | That keys and passwords do not appear on screen, in the log file or in errors | bash for one test |
| `test_device_reservation.py` | Who may use a robot when several people share a Redis server | |
| `test_face_detection.py` | That faces are found with the installed version of OpenCV, and the size settings | |
| `test_image_messages.py` | That images arrive upright and with the right colors without TurboJPEG | |
| `test_camera_colors.py` | That the cameras of the computer and Reachy Mini, and the NAO stub, send BGR by default | |
| `test_robot_redis_settings.py` | How robots get the port and password of Redis, and that the password stays secret | bash |
| `test_zip_repository.py` | Which files are copied to a robot with `test_repo`, so that keys are not | |
| `test_redis_settings.py` | Which settings for Redis are used, and the errors when they are wrong | Redis for most tests |
| `test_redis_datastore.py` | That searching in documents works with old and new versions of redis-py | |
| `test_sic_redis_request*.py` | Requests over Redis | Redis for the integration tests |
| `test_local_node*.py` | The local node | `local-node`, and Redis for the integration tests |
| `test_llm_service.py` | The LLM service and its providers | `llm`, and `llm-anthropic` for the Anthropic tests |
| `test_nlu_service.py` | The NLU service: intents, entities, checks on the answer, time limits and errors | `nlu` |
| `test_tts_service.py` | The TTS service: streaming, stopping, time limits and errors, with a fake speech server | |
| `test_dialogflow_errors.py` | Errors of the Dialogflow service | `dialogflow` |
| `test_mcp_servers.py` | The MCP servers of NAO and Pepper in stub mode, their tools and expressions, and connecting again | `mcp`, and Redis for one test |
| `test_voice_detection.py` | The voice detection service | `voice-detection` |
| `test_phrase_recognizer.py` | That the Whisper services notice short words, ignore clicks and do not cut off long sentences | `SpeechRecognition` |
| `test_webserver.py` | Which start page the webserver shows, and the errors when it cannot be shown | `webserver` |
| `test_desktop_speakers.py` | Playing, streaming and stopping audio on the desktop speakers, with a fake audio device | |
| `test_reachy_mini_speakers.py` | Playing, streaming and stopping audio on the Reachy Mini, with a fake SDK | |
| `test_naoqi_speakers.py` | Playing, streaming and stopping audio on NAO and Pepper, with a fake NAOqi and a fake pacat | |
| `test_localvqe.py` | Timing of the echo cancellation service | |

GitHub Actions runs all tests on every push. The job fails if a test is skipped. A new
version is only published to PyPI if the tests pass. If you add tests that need another
extra, add that extra to the `test` extra in `setup.py`.

The integration tests start their own Redis server. They use `redis-server` from PATH, or
the program in `SIC_TEST_REDIS_EXECUTABLE`. The next section shows how to set it.

# Request lifecycle tests

These tests exercise `SICRedisConnection.request()` cleanup without cloud APIs
or robot hardware.

## Unit tests

From the repository root, in an environment with SIC's core dependencies:

```sh
python -m unittest discover -s tests -p 'test_sic_redis_request.py' -v
```

The unit tests call the real request method with mocked registration, publishing
and cleanup. They cover matching replies, timeout, send/wait errors, interruption,
non-blocking calls and validation failures. They do not open a Redis connection.

## Integration tests

The integration suite starts its own Redis process bound to `127.0.0.1` on an
unused port with persistence disabled. It never attaches to an existing server,
flushes a database or sends requests to a shared lab instance. It stops only its
own process and restores the test process's Redis environment settings afterwards.
Each server has a generated test-only password, verified during readiness, to
avoid accidentally using a different process that acquired the selected port.

If `redis-server` is on PATH:

```sh
python -m unittest discover -s tests -p 'test_sic_redis_request*.py' -v
```

Otherwise, point to your local Redis server executable. For example in PowerShell:

```powershell
$env:SIC_TEST_REDIS_EXECUTABLE = 'C:\path\to\redis-server.exe'
python -m unittest discover -s tests -p 'test_sic_redis_request*.py' -v
```

If no executable is available, the integration class is explicitly skipped.
An invalid configured executable or a failed startup is an error, not a skip.

The real-Redis checks cover:

- matching successful replies with no remaining client reply listeners;
- 20 consecutive timeouts with no accumulated callback entries or live threads;
- a successful request on the same connection after a timeout;
- a failure reply when the request handler raises, and a successful request after it;
- cleanup of a real listener when sending raises;
- no reply listener for `block=False`.

For a lightweight isolated Python environment, `uv run --no-project` can provide
the import dependencies without installing device/audio packages globally:

```sh
uv run --no-project --with redis --with six --with numpy --with pillow \
  --with paramiko --with scp --with python-dotenv \
  python -m unittest discover -s tests -p 'test_sic_redis_request*.py' -v
```

These test files target Python 3. The runtime change itself adds no Python 3-only
syntax. Running these tests on one Python version does not establish Python 2
or robot compatibility. There is no new performance claim from this fix.
