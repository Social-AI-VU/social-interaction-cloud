# SIC request lifecycle regression tests

These tests exercise `SICRedisConnection.request()` cleanup without cloud APIs
or robot hardware. They use Python's standard-library `unittest` runner.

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
