Getting started with the Reachy Mini
=================================================

Installation Linux User
----------------------------

If you're a Linux user, follow the official install guide:
 
- `Linux Installation Guide <https://huggingface.co/docs/reachy_mini/SDK/installation#-linux-users>`_

GStreamer installation
----------------------

Install GStreamer according to your platform:
 
- `GStreamer Setup Guide (Linux) <https://huggingface.co/docs/reachy_mini/SDK/gstreamer-installation?gstreamer-install=Linux>`_

SDK and daemon version
----------------------

The ``reachy-mini`` SDK on your computer should have the same version as the daemon running on the robot. If they differ, the SDK warns ``Reachy Mini SDK and daemon versions do not match: SDK=..., daemon=...`` and some features may not work.

SIC needs ``reachy-mini`` 1.14.0 or newer, and pip installs the newest release by default. If the robot's daemon is older than the newest release, install the SDK version that matches the daemon, for example:

.. code-block:: bash

    pip install "reachy-mini[mujoco]==1.14.0"

If the robot's daemon is newer than your SDK, upgrade the SDK to the daemon version.

Starting up the Reachy Mini
-----------------------------

To start up the Reachy Mini, press the button at the back of the black foot. The light turns green. The robot should make some soft motor noises, after which the robot is usually ready for connection. It does not make a custom noise to indicate that it has started up.

.. image:: ../_static/reachy_mini_start_button.png
   :alt: Reachy Mini start button
   :width: 400px

Important: the green light does not automatically mean the robot is turned on. The light is also green when the robot is charging. It is only turned on when the button is pushed in.

IP addresses of the Reachy Minis are found on the bottom of the robot.

Starting the daemon on your computer
------------------------------------

For the modes ``local`` (a Reachy Mini Lite on USB), ``sim`` and ``mockup-sim``, SIC starts the Reachy Mini daemon on your computer. This can take more than a minute, mostly the first time after the installation. SIC waits at most 120 seconds. On a slow computer you can wait longer:

.. code-block:: python

    ReachyMiniDevice.DAEMON_START_TIMEOUT = 300  # before you create the device
    reachy = ReachyMiniDevice(mode="local")

If the start fails, the error says why:

- **The daemon could not start: No Reachy Mini serial port found.** Check that the robot is on and that its USB cable is connected.
- **The daemon stopped by itself.** Often another program uses port 8000, such as the Reachy Mini app or another daemon. Close it and try again.
- **The daemon was not ready.** Try again, or wait longer as shown above.

To see the output of the daemon, run it in a terminal with ``reachy-mini-daemon``. Add ``--sim`` or ``--mockup-sim`` for a simulation.

Reachy Mini control
-----------------------------

For adjusting settings on the Reachy Mini, run `sic_applications\demos\reachy_mini\demo_reachy_mini_settings.py <https://github.com/Social-AI-VU/sic_applications/blob/main/demos/reachy_mini/demo_reachy_mini_settings.py>`_. It can be used for setting the volume and putting the robot into rest position. The robot should always be in rest position when idle.

Reachy Mini LED eyes
-----------------------------
Some Reachy Minis contain LED eyes. You can check whether your Reachy Mini has the eyes by running the settings script mentioned above.

To install the eyes on the robot, ssh into the robot and run these commands:

.. code-block:: bash

    git clone https://github.com/brainwavecollective/reachy-eyes.git ~/reachy-eyes
    cd ~/reachy-eyes
    python3 -m venv .venv
    .venv/bin/pip install pyserial

You can find more documentation on the eyes `here <https://github.com/brainwavecollective/reachy-eyes/tree/main>`_.

To run it with SIC, you have to install the eyes_server.py file on the robot. You can find it at sic_framework/devices/common_reachy_mini/eyes_server.py.

To install on the robot, run:

.. code-block:: bash

    scp eyes_server.py pollen@<robot-ip>:~/reachy-eyes/eyes_server.py

To start the server automatically, run this block at once. It prints nothing if it worked:

.. code-block:: bash

    sudo tee /etc/systemd/system/reachy-eyes.service > /dev/null <<'EOF'
    [Unit]
    Description=Reachy Mini LED eyes HTTP server
    After=network-online.target

    [Service]
    User=pollen
    WorkingDirectory=/home/pollen/reachy-eyes
    ExecStart=/home/pollen/reachy-eyes/.venv/bin/python eyes_server.py
    Restart=always
    RestartSec=5

    [Install]
    WantedBy=multi-user.target
    EOF

Then run these commands:

.. code-block:: bash

    sudo systemctl daemon-reload
    sudo systemctl enable --now reachy-eyes