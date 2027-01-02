Processes and Threads
=======================================

A SIC application is a collection of processes and threads that run across multiple devices, coordinated through Redis messaging.

Process Architecture
--------------------

SIC applications consist of two main types of processes:

**Client-side (SIC Application)**
    - Runs the main application logic
    - Contains Connectors and DeviceManagers
    - Orchestrates component interactions through Redis
    - Handles graceful shutdown and cleanup

**Server-side (Component Managers)**
    - Manages component lifecycle on each device
    - Started by commands like ``run-face-detection`` or by DeviceManagers
    - Can run locally (Desktop) or remotely (NAO, Pepper, etc.)
    - Each Component Manager can host multiple Components but only of specified types.

Each process gets its own RedisConnection instance, which is used to communicate with the Redis server.

Thread Types
------------

**Redis Subscriber Threads**
    These threads listen to Redis channels and handle incoming messages. A message that cannot be read is logged and
    skipped, for example when the sender has another SIC version. An error in a callback of an application still ends
    the thread of that callback. The thread that shows the log messages continues after an error, and reports it on
    stderr. Log files use UTF-8. Characters that the terminal does not support are replaced.


    **Component Handler Threads**
        - Handle incoming messages and requests for components
        - Created by ``register_message_handler()`` and ``register_request_handler()``
        - Named like "ComponentName_message_handler" or "ComponentName_request_handler"
        - Execute component's ``on_message()`` and ``on_request()`` methods

    **Application Callback Threads**
        - Created when applications register callbacks with ``register_callback()``
        - Process component output before sending to other components
        - Named like "ComponentEndpoint_callback"
        - Allow custom processing of component data

    **Request-Reply Threads**
        - Created temporarily when sending requests via ``request()``
        - Subscribe to reply channels and wait for responses
        - Automatically cleaned up after receiving replies

**Component Main Threads**
    - Created when a ComponentManager starts a Component
    - Some such as Sensors enter a loop that continuously produces output; Others just initialize an API (such as GPT, Dialogflow)

**Device Management Threads**   

    **SSH Monitor Threads**
        - Created by DeviceManagers for remote devices
        - Monitor SSH connections and remote process status
        - Detect when remote processes stop unexpectedly

    **Local Component Manager Threads**
        - For local devices (Desktop, Franka), Component Managers run in threads
        - Run as daemon threads to avoid blocking main application

Shutdown Process
----------------

.. image:: /_static/app_shutdown_process.drawio.svg
   :alt: Application Shutdown Process
   :align: center

``SICApplication`` stops everything when the program ends, with ``app.shutdown()``, ``sys.exit()`` or Ctrl+C. For each
device it first stops the components and then calls ``stop_device()``. It also stops the components of services. This
works even if the program no longer has the connector, for example because it was a local variable of ``main()``. For
this, ``SICApplication`` keeps every connector until its component is stopped. Call ``stop_component()`` on a connector
that a long program no longer needs.

A program that crashes hard or is killed cannot stop its components. They stay in the service until the same application
starts them again.

**Exit codes**
    - ``sys.exit(3)`` gives exit code 3, and an uncaught exception gives 1, as in every Python program
    - ``app.shutdown()`` and Ctrl+C give exit code 0
    - ``app.shutdown()`` also ends the process when it is called while an exception is on its way, as in
      ``finally: app.shutdown()``. It then shows the traceback and gives exit code 1, or keeps the code of ``sys.exit()``
    - ``app.shutdown()`` gives exit code 1 after an error in the background, such as a SIC program on a robot that
      stops by itself. SIC logs the error and sets the shutdown event, so that the main loop can end
    - ``app.check_health()`` raises an error from the background in the main program. After that, the program handles
      it like any other error, and ``app.shutdown()`` does not count it anymore
    - A program that ends without ``app.shutdown()`` gives exit code 0 after an error in the background. Call
      ``app.check_health()`` after the main loop to get exit code 1
    - An error that the program catches itself does not change the exit code. Use ``sys.exit(1)`` to report it

**Order of the exit handlers**
    - At a normal end, ``SICApplication`` cleans up in an ``atexit`` handler. Python runs the newest handler first
    - ``register_device()`` registers this handler again. So a device is stopped before the libraries that it
      imported earlier close their connections, such as ``paramiko`` for SSH

**Last log messages**
    - Log messages go through Redis. At the end, ``SICApplication`` waits until all messages that were sent before that
      moment are shown and written to the log file
    - It waits at most 2 seconds, so that a blocked terminal cannot keep the program open. Messages that are not shown
      by then are lost

**Local devices**
    - The Component Manager of a local device, such as Desktop, runs inside the application
    - It is created with ``hosted=True``, so that it does not stop by itself or end the process
    - The device must stop its manager in ``stop_device()``, with ``_stop_hosted_manager()``. This also marks the
      connectors to that manager as stopped, so that the application does not wait for them at the end
    - Only the first device of a kind has a manager. When it stops, the parts of the other devices of that kind stop too
    - After ``stop_device()``, make a new device to use its parts again. The old device and its connectors stay stopped

**Components**
    - ``stop()`` waits until ``_stopped`` is set and the current requests and messages are finished. Then it calls ``_cleanup()``
    - If this takes longer than ``COMPONENT_STOP_TIMEOUT``, ``_cleanup()`` is skipped and a warning is logged
    - Sensors and services set ``_stopped`` when their loop ends
    - Actuators usually have no loop and stop at once. An actuator that runs a loop in its own thread must set
      ``HAS_OWN_LOOP = True`` on the class, check ``_signal_to_stop`` in the loop and set ``_stopped`` when the loop ends
