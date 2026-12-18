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

Starting up the Reachy Mini
-----------------------------

To start up the Reachy Mini, press the button at the back of the black foot. The light turns green. The robot should make some soft motor noises, after which the robot is usually ready for connection. It does not make a custom noise to indicate that it has started up.

.. image:: ../_static/reachy_mini_start_button.png
   :alt: Reachy Mini start button
   :width: 400px

Important: the green light does not automatically mean the robot is turned on. The light is also green when the robot is charging. It is only turned on when the button is pushed in.

IP addresses of the Reachy Minis are found on the bottom of the robot.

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