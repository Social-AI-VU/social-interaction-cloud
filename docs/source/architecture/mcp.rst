Model Context Protocol (MCP) in SIC
===================================

The `Model Context Protocol (MCP) <https://modelcontextprotocol.io/>`_ is an open protocol for connecting hosts (IDEs, agents, chat apps) to servers that expose tools, resources, and prompts. In SIC, MCP is the bridge between higher-level agents (for example a LangGraph assistant) and robot capabilities already implemented as SIC devices, connectors, and services.

Why MCP in SIC?
---------------

SIC already organizes hardware and algorithms as components with a Redis message layer. MCP adds a stable, vendor-neutral tool surface on top of that stack so that:

* LLM agents can call robot actions through named tools instead of bespoke glue per demo.
* One MCP server subprocess owns the robot connection (and any sensors tied to that server, such as a microphone for speech input) while a separate demo client drives the agent loop.
* External MCP hosts (Cursor, Claude Desktop, custom scripts) can spawn or connect to a robot-specific MCP server entry point.

Layout in the codebase
----------------------

Robot-agnostic shared code lives at the top of ``sic_framework/mcp/``:

* ``mcp_server.py`` — file-only logging, ``run_mcp_server()`` CLI wrapper, ``SICMcpServer`` base class.
* ``mcp_client.py`` — ``McpRobotClientConfig``, ``mcp_stdio_connection()``, robot IP resolution, spawn error hints.
* ``expression_catalog.py`` — shared JSON shape for motion/expression catalogs (``get_expressions`` / ``play_expression`` tools).

Each supported robot has its own package under ``sic_framework/mcp/<robot>/`` (server module, client helpers, and robot-specific catalogs). Demos mirror that layout under ``sic_applications/demos/mcp/<robot>/``.

There are servers for the NAO and Pepper. They share their tools in ``sic_framework/mcp/naoqi/``. See `NAO and Pepper`_ below.

Core ideas: JSON-RPC, tools, and REPL-style use
-----------------------------------------------

JSON-RPC
~~~~~~~~

MCP messages are framed as JSON-RPC 2.0 requests and responses (for example ``tools/list``, ``tools/call``). The client sends a method name and parameters; the server returns structured results or errors. In the SIC demo workflow, JSON-RPC travels over stdio between a LangChain parent process and a spawned MCP server child.

Tools
~~~~~

A tool is a named function the server advertises to clients. Each tool has a JSON schema for arguments. In SIC, tools typically wrap existing SIC requests (LEDs, TTS, motion, speech, and so on). Listing tools is how an agent discovers what it is allowed to do on the robot.

REPL (read-eval-print loop)
~~~~~~~~~~~~~~~~~~~~~~~~~~~

A REPL is an interactive loop: read user input, evaluate it, print output, repeat. A keyboard chat demo is a REPL over typed text: each line becomes a user message to a LangGraph agent, which may call MCP tools before printing the assistant reply. A voice demo uses the same pattern, but the demo client calls a blocking listen tool on the MCP server each turn and passes the transcript to the agent. Neither REPL is part of MCP itself; they are application patterns built on top of MCP tool calls.

Architecture: LangGraph client + stdio MCP server
-------------------------------------------------

This is the workflow used by SIC agent demos today.

#. A demo client (subclass of ``SICApplication``) builds a ``MultiServerMCPClient`` connection dict via ``mcp_stdio_connection()`` and a robot-specific ``McpRobotClientConfig``.
#. LangChain spawns the robot's MCP server module (``python -m sic_framework.mcp.<robot>.<robot>_mcp_server``) with ``--robot-ip``, required ``--log-dir``, and optional ``--stub``.
#. The MCP server connects to the hardware, registers tools, and performs all robot I/O. The parent demo process does not open a parallel device connection for those tool calls.
#. The demo runs a LangGraph agent with MCP tools loaded from that session.

Voice demos and blocking listen tools
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

When speech input is handled on the robot (or on the MCP server process), the blocking listen tool should not be exposed to the LangGraph agent. The demo client calls it explicitly—once per turn, before ``agent.ainvoke``—so turn-taking stays predictable: listen, then think/act. If the agent could call the listen tool itself, it might invoke it at the wrong time (for example while executing other tools, after it already started talking, or several times in one turn), which stalls the session or captures speech you did not intend as a user command. Demos implement this with ``exclude_mcp_tools`` when loading MCP tools for the agent.

Chat demos omit speech configuration on the server spawn; user text comes from the keyboard in the parent process.

Transports
----------

Each robot server is started via ``run_mcp_server()`` and accepts ``--transport``. SIC agent demos always use stdio (subprocess spawn).

.. list-table::
   :widths: 22 38 40
   :header-rows: 1

   * - Transport
     - Used by SIC demos?
     - Notes
   * - ``stdio`` (default)
     - Yes — spawned by ``mcp_stdio_connection()``.
     - stdin/stdout carry JSON-RPC only; nothing else may write to the child's stdout.
   * - ``sse``
     - No (``mcp_sse_connection()`` exists for custom clients).
     - Server listens on HTTP; connect with a URL such as ``http://127.0.0.1:8000/sse``.
   * - ``streamable-http``
     - No.
     - Same idea as SSE over HTTP; choose the transport your external MCP client expects.

.. note::
   URLs are usually plain HTTP on localhost in development (not HTTPS), unless you terminate TLS in a reverse proxy yourself.

Effect on SIC logging
---------------------

SIC's Redis client logger normally prints component and device lines to the terminal. That conflicts with stdio MCP, because stdout must carry only JSON-RPC.

``sic_framework/mcp/mcp_server.py`` configures logging for every robot server and every transport:

* ``--log-dir`` is required; the server writes SIC logs under that directory only.
* The global client log threshold is raised so Redis-forwarded lines are not printed to stdout or stderr.
* ``sic_logging.print`` is patched to append forwarded Redis messages to the log file, not the terminal.

Demos typically pass a per-session directory under ``sic_applications/logs/mcp``. When you run a server entry point by hand, pass any writable directory, for example ``--log-dir /tmp/mcp-logs``.

With stdio, the parent owns the child's stdout for JSON-RPC, so you will not see live SIC logs in the demo terminal unless you ``tail`` the log directory.

.. warning::
   The demo client and MCP server are separate SIC processes. Each may write Redis-forwarded events into its own log files. That is not necessarily two robots—only two subscribers.

Optional: standalone server or external MCP host
------------------------------------------------

You can run a robot MCP server outside the demos—for debugging tools, or for an IDE that speaks MCP. Pass ``--robot-ip``, ``--log-dir``, and optionally ``--stub``. Use ``--transport sse`` (or ``streamable-http``) only if your external client connects over HTTP; SIC demos do not use that path today.

An external host (for example Cursor) can point at the server module with stdio (command + args, including ``--log-dir``). SIC runs inside the server process; the host does not need its own ``SICApplication``.

Installation
------------

Install MCP support with the optional extra:

.. code-block:: bash

   pip install -e "social-interaction-cloud[mcp]"

This includes the packages of the agent demos in ``sic_applications``: LangChain, LangGraph and ``langchain-mcp-adapters``. The demos also need API keys in ``conf/.env`` for the chosen model. Voice demos also need the extra ``google-stt``.

NAO and Pepper
--------------

There is an MCP server for the NAO and one for Pepper. Both robots run NAOqi, so the servers share their code in ``sic_framework/mcp/naoqi/``. A small package per robot has the settings and the list of expressions.

.. list-table::
   :widths: 30 35 35
   :header-rows: 1

   * -
     - NAO
     - Pepper
   * - Package
     - ``sic_framework/mcp/nao/``
     - ``sic_framework/mcp/pepper/``
   * - Command
     - ``run-nao-mcp``
     - ``run-pepper-mcp``
   * - IP address
     - ``--robot-ip``, ``ROBOT_IP`` or ``NAO_IP``
     - ``--robot-ip``, ``ROBOT_IP`` or ``PEPPER_IP``
   * - Expressions
     - ``nao_expressions.py``
     - ``pepper_expressions.py``
   * - Demos in ``sic_applications``
     - ``demos/mcp/nao/``
     - ``demos/mcp/pepper/``
   * - Model of the demos
     - ``--model`` or ``NAO_MCP_AGENT_MODEL``
     - ``--model`` or ``PEPPER_MCP_AGENT_MODEL``

Tools
~~~~~

Defined in ``naoqi_mcp_server.py``:

* Connection: ``connect``, ``shutdown_robot``
* Voice: ``listen_for_speech``. The client calls it, and it is not exposed to the LangGraph agent. It needs ``SIC_ROBOT_STT_CONF`` when the server starts
* Eyes / LEDs: ``set_eye_color_rgb``, ``set_eye_color_name``
* Audio / speech: ``play_audio``, ``say_text``
* Motion catalog: ``get_expressions``, ``play_expression``

The NAO server also has ``shutdown_nao``, an older name of ``shutdown_robot``.

The docstring of a tool is its description for the language model. So it must say what the tool does and when to use it.

Stub mode (``--stub``) logs intended actions to the server log file instead of calling the robot. It needs no robot and no Redis.

Expressions
~~~~~~~~~~~

An expression is a posture or an animation that is installed on the robot. ``play_expression`` accepts the id of the catalog, such as ``anim_stand_gestures_hey_1``, or the short name of an animation, such as ``Hey_1``. Some short names exist in two folders on the robot. The standing gesture is used then.

Chat demo
~~~~~~~~~

You type a command, and the agent uses the tools of the robot. From ``sic_applications``:

.. code-block:: bash

   pip install "social-interaction-cloud[mcp]"
   python demos/mcp/pepper/pepper_mcp_chat_client.py --robot-ip <PEPPER_IP>

Use ``--mcp-server-stub`` to try the agent without a robot. For the NAO, run ``demos/mcp/nao/nao_mcp_chat_client.py``.

Voice demo
~~~~~~~~~~

You speak to the robot. This needs the extra ``google-stt`` and a Google key in ``conf/google/google-key.json``:

.. code-block:: bash

   pip install "social-interaction-cloud[mcp,google-stt]"
   run-google-stt
   python demos/mcp/pepper/pepper_mcp_voice_client.py --robot-ip <PEPPER_IP>

The demo passes the Google STT settings in ``SIC_ROBOT_STT_CONF`` when it starts the server. The server connects ``GoogleSpeechToText`` to the microphone of the robot. In each turn, the client calls ``listen_for_speech`` and passes the text to the agent. The older name ``SIC_NAO_STT_CONF`` still works.

Both demos need ``OPENAI_API_KEY`` in ``conf/.env``, or another model with ``--model``.

Standalone server
~~~~~~~~~~~~~~~~~

.. code-block:: bash

   run-pepper-mcp --robot-ip <PEPPER_IP> --log-dir /tmp/pepper-mcp-logs

Adding a robot
--------------

* A robot with NAOqi: make a package like ``sic_framework/mcp/pepper/``, with its settings, its expressions and one ``NaoqiMcpServer``.
* Another robot: make a package with its own tools, on top of ``mcp_server.py``, ``mcp_client.py`` and ``expression_catalog.py``.

Add a ``run-*-mcp`` command in ``setup.py`` and add the robot to ``tests/test_mcp_servers.py``.
