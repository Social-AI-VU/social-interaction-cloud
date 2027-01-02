Run services on a shared machine
================================

A lab often has one strong computer, such as a GPU server, that everyone uses. This page explains how to run SIC
services there with the **local node**, and how to connect to them from your own laptop.

- Do you manage the shared machine? Start with `What you need`_.
- Do you write an application? Go to `Connect from an application`_.

What it is
----------

The local node is one process that hosts services for everyone. Applications use the normal connectors, such as
``LLM`` and ``TTS``. The addresses and the key of the model servers stay on the shared machine.

.. code-block:: text

   application on a laptop  ->  Redis on the shared machine  ->  local node  ->  model server

Today the node can host three services: ``llm`` for language models, ``nlu`` for the meaning of an answer, and ``tts`` for
speech. The list is in ``sic_framework/node/registry.py``. See also :doc:`../api/local_node`.

What you need
-------------

On the shared machine:

- Linux
- A running Redis with its own long password. See :doc:`connection_settings`. Use only letters and digits, because
  Docker Compose changes a password with a ``$`` in it.
- For ``llm``: a model server that is OpenAI-compatible, such as vLLM
- For ``nlu``: the same model server as for ``llm``. It must support ``structured_outputs``, as vLLM does. See
  :doc:`../api/nlu`
- For ``tts``: a speech server that can copy a voice from a recording, such as vLLM-Omni. See :doc:`../api/tts`

Laptops must be able to reach Redis. By default, Redis only accepts connections from its own computer.
:ref:`redis-with-a-robot` explains how to change that. You can also leave it closed and use `SSH <Test from home
through SSH_>`_.

Start a node
------------

1. Install SIC with the packages of the node:

   .. code-block:: bash

      pip install "social-interaction-cloud[local-node]"

2. Make the file ``node.yaml``. It lists the services and holds no secrets:

   .. code-block:: yaml

      services:
        - llm
        - nlu
        - tts

   Leave out a service if the machine has no model server for it.

3. Make the file ``conf/.env``. It holds passwords, so do not share it or put it in Git:

   .. code-block:: bash

      # The name that applications use in ip=
      SIC_IP=lab-server
      # Redis runs on this same machine
      DB_IP=127.0.0.1
      DB_PASS=the-password-of-redis
      # The address of the model server for llm and nlu
      LOCAL_LLM_URL=http://127.0.0.1:8000/v1
      # The address of the speech server for tts
      LOCAL_TTS_URL=http://127.0.0.1:8001/v1
      # The key of both servers. Leave this line out if they need no key
      LOCAL_MODEL_KEY=the-key-of-the-model-server

4. Start the node:

   .. code-block:: bash

      run-local-node --config node.yaml --env-file conf/.env

A good start ends with lines like these. The real lines start with the date and time:

.. code-block:: text

   INFO Connected to Redis at 127.0.0.1:6379
   ...
   INFO The node is ready. SIC 2.7.0, SIC_IP lab-server
   INFO Group LLM: LLMComponent on channel sic:cm:LLM:lab-server
   INFO Group NLU: NLUComponent on channel sic:cm:NLU:lab-server
   INFO Group TTS: TTSComponent on channel sic:cm:TTS:lab-server

The node does not contact the model servers when it starts. So a mistake in ``LOCAL_LLM_URL`` or ``LOCAL_TTS_URL`` only
shows when an application uses the service.

.. note::
   ``SIC_IP`` **is a name, not a network address.** SIC uses it to find the node in Redis, and never opens a connection
   to it. It does not have to exist in your network. You can choose any name, but every node on the same Redis needs
   its own. The node does not accept an empty name, ``localhost`` or ``127.0.0.1``.

Connect from an application
---------------------------

Ask the person who manages the shared machine for four things: the address of the machine, the password of Redis, the
name of the node and the version of SIC.

Install the same version of SIC on your laptop:

.. code-block:: bash

   pip install "social-interaction-cloud[llm]==<version of the node>"

Put the address and the password in ``conf/.env`` on your laptop:

.. code-block:: bash

   # The network address of the shared machine
   DB_IP=192.168.0.20
   DB_PASS=the-password-of-redis

Do not copy the ``conf/.env`` of the node. ``SIC_IP`` in that file is the name of the node, and your laptop must not
use the same name.

This is a complete application:

.. code-block:: python

   from sic_framework.core.sic_application import SICApplication
   from sic_framework.services.llm import LLM, LLMConf, LLMRequest

   app = SICApplication()
   app.load_env("conf/.env")  # before the first connector

   conf = LLMConf(provider="local", model="gemma4", temp=0.7, max_tokens=60)
   llm = LLM(ip="lab-server", conf=conf)  # the SIC_IP of the node
   reply = llm.request(LLMRequest(prompt="Say hello to a child of eight."))
   print(reply.error or reply.response)

   app.shutdown()

Change ``gemma4`` to a model that your server has. If all is well, you see a short answer of the model.

Two settings are easy to mix up:

.. list-table::
   :header-rows: 1

   * - Setting
     - What it is
     - Example
   * - ``DB_IP`` in ``conf/.env``
     - The network address of the shared machine
     - ``192.168.0.20``
   * - ``ip=`` in the code
     - The name of the node, which is its ``SIC_IP``
     - ``lab-server``

Set ``temp`` yourself, because the default of a model can be too high for a robot. Some models that reason do not
accept ``temp``. See :doc:`../api/llm` for this, for streaming and for all other settings.

For speech, see the example in :doc:`../api/tts`. Use the same ``ip=`` there. For the meaning of an answer, see :doc:`../api/nlu`.

.. _shared-machine-own-name:

Give every laptop its own name
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The node recognizes an application by the IP address of its laptop. Two laptops in different home networks can have the
same address, such as ``192.168.1.10``. They then use the same component in the node, and the requests of one stop
working when the other one stops. The same happens when you run two applications on one laptop.

To prevent this, give each one its own name with ``SIC_IP``. Set it in the terminal before you start the application.
In the example above, ``conf/.env`` is too late for this setting:

.. code-block:: bash

   # Linux and macOS
   export SIC_IP=laptop-of-alice

.. code-block:: powershell

   # Windows PowerShell
   $env:SIC_IP = "laptop-of-alice"

Do not use a name in these two cases:

- Your application also uses services that run on the laptop itself. It only works if they get the same name.
- Redis runs on the laptop, and your application uses a NAO or Pepper. SIC then gives ``SIC_IP`` to the robot as the
  address of Redis. The robot needs a real address there, so a name does not work.

Test from home through SSH
--------------------------

You can use SSH if Redis only accepts connections from the shared machine itself. Keep this command running in a
terminal on your laptop:

.. code-block:: bash

   ssh -N -o ExitOnForwardFailure=yes -L 6379:127.0.0.1:6379 user@lab-server

Here ``lab-server`` is a real address, because SSH connects to it. The command shows nothing when it works.

Then set ``DB_IP=127.0.0.1`` in ``conf/.env`` on your laptop. The ``ip=`` in your code stays the same. Also
:ref:`give your laptop its own name <shared-machine-own-name>`.

If SSH says that the address is already in use, Redis probably runs on your laptop too. Use ``-L 6380:127.0.0.1:6379``
and add ``DB_PORT=6380`` to ``conf/.env``.

This is fine for development, but do not measure speed this way. In one test from a home network, the first piece of a
streamed answer took 268 ms through SSH and 64 ms on the shared machine itself.

Keep it running with Docker
---------------------------

Put these files in one folder, next to ``node.yaml`` and ``conf/.env`` from `Start a node`_.

``Dockerfile``:

.. code-block:: docker

   FROM python:3.11-slim-bookworm
   ARG SIC_VERSION
   RUN pip install --no-cache-dir "social-interaction-cloud[local-node]==${SIC_VERSION}"
   ENV HOME=/tmp PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
   CMD ["run-local-node", "--config", "/conf/node.yaml"]

``compose.yaml``:

.. code-block:: yaml

   name: sic-local-node
   services:
     node:
       image: sic-local-node
       build:
         context: .
         args: {SIC_VERSION: "2.7.0"}
       network_mode: host
       restart: on-failure:3
       read_only: true
       tmpfs: ["/tmp"]
       cap_drop: [ALL]
       security_opt: ["no-new-privileges:true"]
       env_file: conf/.env
       volumes: ["./node.yaml:/conf/node.yaml:ro"]
       healthcheck:
         test: ["CMD", "run-local-node", "--healthcheck"]
         interval: 15s
         timeout: 5s
         start_period: 60s
         retries: 3

Build and start it, and look at the result:

.. code-block:: bash

   docker compose up -d --build --wait
   docker compose ps
   docker compose logs node

``docker compose ps`` shows ``(healthy)`` when the node works. The log has the same lines as in `Start a node`_.

What the settings do:

- ``network_mode: host`` lets the node reach Redis and the model server on ``127.0.0.1``.
- ``restart: on-failure:3`` starts the node again after a problem, at most three times. With ``unless-stopped``, Docker
  would keep trying forever, also when a setting is wrong.
- ``read_only``, ``tmpfs``, ``cap_drop`` and ``security_opt`` limit what a program in the container can do.
- ``healthcheck`` checks Redis and the node. It does not check the model server.

The node runs as root inside this container. To use another user, add for example ``user: "1000:1000"`` below
``image``.

After you restart the shared machine, check with ``docker compose ps`` that the node runs. If it does not, start it
with ``docker compose up -d``.

Stop it
-------

Press Ctrl+C, or use ``docker compose stop`` for Docker. A second Ctrl+C ends the node at once. You can only stop the
node on the shared machine itself, and not from an application.

The exit code tells why the node stopped:

.. list-table::
   :header-rows: 1

   * - Exit code
     - Meaning
   * - 0
     - Someone stopped it
   * - 1
     - A problem that the node could not repair, such as no connection to Redis. Also after a second Ctrl+C
   * - 2
     - A wrong setting. Starting it again does not help

Security
--------

Anyone who has the password of Redis can probably run programs in the node, because SIC messages can contain code. Use a
long password, only use a network that you trust, and keep the limits in ``compose.yaml``. See also the warning in
:doc:`connection_settings`.

If it does not work
-------------------

.. list-table::
   :header-rows: 1
   :widths: 45 55

   * - What you see
     - Cause and solution
   * - ``Could not connect to LLMComponent. Is SIC running on the device (ip:...)?`` after about 30 seconds
     - ``ip=`` in your code is not the ``SIC_IP`` of the node, or the node does not run
   * - ``Cannot connect to Redis at ...``
     - See "When the connection fails" in :doc:`connection_settings`
   * - ``SIC_IP is not set`` or ``SIC_IP is localhost, ...``
     - Set a name in ``conf/.env`` of the node
   * - ``unknown service ... Valid names: llm, nlu, tts``
     - ``node.yaml`` has a service that this version of SIC cannot host
   * - ``NotFoundError`` with ``The model ... does not exist`` in ``reply.error``
     - The server uses another name for the model. Ask for the names with ``AvailableModelsRequest``. See
       :doc:`../api/llm`
   * - The answer is empty and there is no error
     - The model reasons, and used all of ``max_tokens`` for that. Set a higher ``max_tokens`` or turn reasoning off.
       See "Models that reason" in :doc:`../api/llm`
   * - Requests stop working when someone else stops their application
     - Two applications have the same name. See :ref:`shared-machine-own-name`
   * - ``Turbojpeg not found, falling back to PIL``
     - This is not a problem for the node
