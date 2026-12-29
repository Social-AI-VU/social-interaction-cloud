Connection settings
===================

Applications, services and robots find each other through Redis. This page explains how to tell SIC where Redis is.

.. list-table::
   :header-rows: 1

   * - Setting
     - Meaning
     - Default
   * - ``DB_IP``
     - The address of the computer that runs Redis
     - ``127.0.0.1``, this computer
   * - ``DB_PORT``
     - The port of Redis
     - ``6379``
   * - ``DB_PASS``
     - The password of Redis
     - The password in ``conf/redis/redis.conf``

If Redis runs on your own computer with the ``redis.conf`` of SIC, you do not have to set anything.

Which value is used
-------------------

SIC takes the first value that it finds, in this order:

1. An option of the command, such as ``run-redis --host-port``
2. The environment, for example a variable that you set in the terminal or in Docker
3. The file that you load, usually ``conf/.env``
4. The default

So the environment wins over the file.

In an application
-----------------

Put the settings in ``conf/.env``:

.. code-block:: bash

   DB_IP=127.0.0.1
   DB_PASS=my-own-password

Load the file with ``load_env()``, before you create devices and services:

.. code-block:: python

   class MyApp(SICApplication):
       def __init__(self):
           super().__init__()
           self.load_env("conf/.env")  # relative to this Python file
           self.desktop = Desktop()    # connects to Redis

SIC connects to Redis when it is needed for the first time. That is usually when you create the first device or
service. If ``load_env()`` comes later than that, SIC keeps its connection and shows a warning.

``SIC_IP`` is different. It is the name of this computer, and SIC reads it when the application starts. Set it in the
environment, or load the file before you create the application.

For a service
-------------

A service is another program, so it does not know the settings of your application. Give it the file with
``--env-file``:

.. code-block:: bash

   run-llm --env-file conf/.env

All ``run-*`` commands have this option. The path is relative to the folder of your terminal. The service prints the
full path of the file that it loaded. The other settings in the file, such as API keys, are loaded too.

Without the option, a service does not load any file. You can also set the variables in the terminal:

.. code-block:: bash

   # Linux and macOS
   export DB_PASS=my-own-password

.. code-block:: powershell

   # Windows PowerShell
   $env:DB_PASS = "my-own-password"

Changing the password
---------------------

Use the same password in two places: ``requirepass`` in ``conf/redis/redis.conf``, and ``DB_PASS`` in ``conf/.env``.
Then start Redis again.

.. warning::
   Robots do not get the password and port yet. For NAO, Pepper and AlphaMini, keep the default password and port
   6379.

A shared Redis on another computer
----------------------------------

Redis can run on another computer, such as a GPU server that also runs the services. Set ``DB_IP`` to the address of
that computer, and ``DB_PASS`` to its password. Every application and service that works together needs the same
settings. See also :doc:`redis_registries`.

.. warning::
   Anyone who can reach your Redis server and knows its password can probably run programs on the computers that use
   it. Use a long password, and only use Redis in a network that you trust.

Redis in Docker
---------------

A Redis in Docker must listen on all addresses inside its container. With ``bind 127.0.0.1`` in its ``redis.conf``,
nothing outside the container can reach it. Add ``--bind 0.0.0.0`` to the command of the container to solve this. The
``-p`` option of Docker decides who can reach Redis from outside.

``run-redis --redis-conf`` adds this for you. Without ``--redis-conf``, ``run-redis`` uses ``DB_PASS`` as the password
of a new container. It does not change the password of a container that already exists.

A Docker Compose stack that is started with ``services_compose`` has its own Redis. The application then keeps the
settings from before ``load_env()``. See :doc:`docker`.

When the connection fails
-------------------------

SIC tries to connect once and reports the problem within about 5 seconds. The error never shows the password.

.. list-table::
   :header-rows: 1

   * - The error says
     - What to do
   * - Redis is not running at this address
     - Start Redis. If it runs on another computer, check ``DB_IP`` and ``DB_PORT``
   * - There is no answer
     - Check the address, the network and the firewall
   * - This host name is unknown
     - Check ``DB_IP`` for typing mistakes
   * - The password in ``DB_PASS`` is not the password of this Redis server
     - Use the same password in ``conf/.env`` and ``redis.conf``. For a service, add ``--env-file``
   * - Redis is still starting
     - Try again in a moment
   * - Redis refuses the connection
     - Read the original error at the end of the message
   * - The server closes the connection
     - See "Redis in Docker" above. It can also be a Redis that uses TLS

If the connection is lost later, SIC tries again by itself.
