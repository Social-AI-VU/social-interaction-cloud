# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

The Social Interaction Cloud (SIC) is a Python framework that connects robots, sensors and AI services. Every part runs as a component and they talk to each other over Redis. It is published on PyPI as `social-interaction-cloud` and imported as `sic_framework`. NarDialPy and sic-demos are built on it, so a change to a public class or message can break them.

## Commands

If this repository is in a shared workspace (in `main/` or `tasks/<name>/`), follow the `CLAUDE.md` of the workspace and use its `tools/task.py`. Otherwise:

```bash
# Install with everything that the tests need
pip install -e ".[dev,test]"

# All tests
python -m unittest discover -s tests -p "test_*.py" -v

# One file, or one test
python -m unittest discover -s tests -p "test_llm_service.py" -v
python -m unittest discover -s tests -p "test_llm_service.py" -k name_of_test -v

# The documentation. Needs the docs extra
cd docs && make html
```

Tests skip themselves when an extra or `redis-server` is missing. Check the number of skipped tests before you say that all tests pass. On Windows, set `SIC_TEST_REDIS_EXECUTABLE` to a `redis-server.exe`. See `tests/README.md`.

Applications and services need Redis. The settings are `DB_IP`, `DB_PORT` and `DB_PASS`, by default `127.0.0.1`, `6379` and the password in `conf/redis/redis.conf`. Services are started with the `run-*` commands in `setup.py`. They only load a settings file with `--env-file`. See `docs/source/architecture/connection_settings.rst`.

## Architecture

More detail: `docs/source/architecture/`, and the README for an overview of folders, services and extras.

```
Application (SICApplication)
  -> Connector, for example LLM or a robot's camera     (core/connector.py)
  -> Redis
  -> SICComponentManager, on the device or in run-*     (core/component_manager_python2.py)
  -> Component: SICSensor, SICActuator or SICService    (core/component_python2.py and others)
  -> Redis -> callbacks of the application, or the input of another component
```

- **Connector and component.** An application only uses the connector. The connector asks a component manager to start the component, and stops it again at the end. `component_class` and `component_group` connect the two. The group and the IP address form the channel of the manager, so the connector and the `SICComponentManager` must use the same `component_group`. If they differ, the connector waits until it times out.
- **Devices.** `Nao`, `Pepper`, `Desktop` and others are device managers (`devices/device.py`). For a robot they install and start SIC over SSH. Their properties, such as `nao.mic`, return connectors. The robot gets the port and password of Redis as environment variables. The password goes through the standard input of SSH, because `ssh_command()` logs its commands.
- **SICApplication** is shared by the whole process. It owns the Redis connection, the shutdown event and the cleanup of connectors and devices. It connects at the first `get_redis_instance()`, usually by the first device or connector, and not in `__init__`. So `load_env()` can still set the address and password. Until then, the logger shows its messages without Redis. At a normal end it only cleans up, so that Python keeps the exit code. Ctrl+C and `shutdown()` end the process with `os._exit()`.
- **Messages and requests.** `send_message()` and `output_message()` send without waiting. `request()` waits for a reply from `on_request()`. If `on_request()` raises an error, it is logged and the reply is a `SICFailureMessage`.
- **Services.** `SICService` waits until it has one message of every input type with about the same `_timestamp`, and then calls `execute()`. It uses only the newest message and drops older ones. Set `PROCESS_ALL_MESSAGES = True` for a service with one input that needs every message, such as audio.
- **Stopping.** Release resources in `_cleanup()`, not in `stop()`. A component with its own loop must check `_signal_to_stop` and set `_stopped` when the loop ends. Otherwise `_cleanup()` is skipped. An actuator with its own loop also needs `HAS_OWN_LOOP = True`. Other actuators stop at once. A device that runs a manager inside the application uses `hosted=True` and stops it in `stop_device()` with `_stop_hosted_manager()`.
- **Shared Redis.** Several users can share one Redis server and robot. See `docs/source/architecture/redis_registries.rst`.
- **Local node.** `sic_framework/node` runs several services in one process for a shared machine. The services that it can host are in `node/registry.py`.

## Rules that are easy to break

- **Python 2.7.** NAO and Pepper run `sic_framework/core`, `devices/nao.py`, `devices/pepper.py`, `devices/device.py`, `devices/naoqi_shared.py`, `devices/audio_playback.py`, `devices/common_naoqi` and `devices/common_pepper` with Python 2.7. Do not use f-strings, type annotations, keyword-only arguments or `super()` without arguments there. Guard imports that only exist in Python 3. `core/sic_compose.py` is the exception: `sic_application.py` replaces it on the robots. The tests run on Python 3 only, so they do not find these mistakes.
- **Comparing types.** Use `is_sic_instance(message, SomeMessage)` and not `isinstance()`. Messages are pickled, and classes are compared by name. So two message classes with the same name are treated as the same class.
- **Older versions.** The two sides can have different SIC versions, and unpickling does not run `__init__`. Give a new field of a message or configuration a default on the class, or read it with `getattr()`, as `SICRequest._timeout` does.
- **Shared messages stay general.** Do not put names of providers such as OpenAI or ElevenLabs in shared messages and services. Settings of LLM providers belong in the table in `services/llm/providers.py`.
- **Optional packages.** Packages of one service go into its own extra in `setup.py`, not into `requirements`. Robots install SIC without dependencies.
- **Formatting.** Many files do not follow Black yet. Keep the style of the file and do not reformat lines that you do not change.
- **Keys.** Never commit, print or read `conf/.env` or key files. A service reads its keys from its own environment.

## Adding a service

1. Start from `services/templates/`. Make a folder in `services/` with the messages, the component, the connector and a `main()` that starts a `SICComponentManager`. Put `@service_command` from `core/commands.py` on `main()`, for `--env-file` and clear errors about Redis.
2. Add an extra and a `run-*` command in `setup.py`.
3. Add a Dockerfile in `sic_framework/docker/services/` if the service must run with Docker. Copy an existing one.
4. Document it: see below.
5. Add tests that need no Redis, keys or network. `tests/test_llm_service.py` shows how to create a component with `SICService.__init__` replaced.

A new sensor or actuator goes in the folder of its device in `devices/`. Add it to the component list and give the device manager a property for it.

## Documentation

- Write reST docstrings, as described in `docs/source/contributions/writing_docstrings_in_reST.rst`.
- Explain new features in the Sphinx pages in `docs/source`. Add a new page to the `toctree` of its section, and a new service to `docs/source/api/services.rst`.
- Add new services to the tables of services and commands in `README.md`.
- GitHub builds the documentation for every pull request that changes `docs/`, `sic_framework/` or `setup.py`. A warning fails the build. Check with `make html SPHINXOPTS="-W --keep-going"`.
- If a documented module imports an optional package at the top of its file, add that package to `autodoc_mock_imports` in `docs/source/conf.py`.

## Testing

- Test as much as needed, but only commit tests that are worth keeping: they protect key functionality, or behavior whose failure would go unnoticed. Say in the pull request what else was checked.
- GitHub runs all tests on every push and fails if one is skipped. If new tests need another extra, add it to the `test` extra in `setup.py` and to the table in `tests/README.md`.
- Changes for a microphone, camera, robot or service with keys also need a live test. Give the user short steps: what to start, what to run, what to do and what a good result looks like. The demos in sic-demos are a good start.
- To try unreleased code on a robot, use `Nao(ip, dev_test=True, test_repo=PATH_TO_THIS_REPOSITORY)`. `Pepper` has the same options. Without them, the robot installs a released version. The folder must be called `social-interaction-cloud`. Only the files in `REPOSITORY_INSTALL_FILES` (`core/utils.py`) are copied, so that keys stay on the computer. If the installation needs another file, add it there.

## The application template

New projects start from [sic-app-template](https://github.com/Social-AI-VU/sic-app-template). Update it too when a change affects how an application starts, stops or loads its settings, the settings in `conf/.example_env`, the settings or version of Redis, the installation steps, or the minimum version of SIC.

## Releases

Raise `version` in `setup.py` in a separate commit. Pushing a tag publishes to PyPI after the tests pass. Release SIC before NarDialPy, sic-app-template and sic-demos. If they need the new version, raise their minimum version.
