3: Using a Service
==================

A service adds a skill to your application, such as recognizing speech or finding faces. It runs as a separate program next to
your application. In this tutorial you use the face detection service to draw a box around each face that your camera sees.

You need the project and the demos from :doc:`1_installation`. You do not need a robot or a key.

Step 1: start Redis
-------------------

Start Redis in the folder of your project, as in :doc:`1_installation`. Skip this step if it still runs.

Step 2: start the service
-------------------------

Open a new terminal in the folder of your project. Activate the environment, and start the service:

**Windows** (PowerShell)

.. code-block:: powershell

   .venv\Scripts\Activate.ps1
   run-face-detection

**macOS, Ubuntu and Debian**

.. code-block:: bash

   source .venv/bin/activate
   run-face-detection

**What you should see:** no error, and at most the message about ``Turbojpeg``. The service now waits for an application. Its
other messages appear in the terminal of the application that uses it. Keep this terminal open.

Step 3: run the demo
--------------------

Open another terminal in the folder of your project, and activate the environment again. Then go to the demos and start
`demo_desktop_camera_facedetection.py <https://github.com/Social-AI-VU/sic-demos/blob/main/demos/desktop/demo_desktop_camera_facedetection.py>`_:

.. code-block:: bash

   cd ../sic-demos/demos/desktop
   python demo_desktop_camera_facedetection.py

**What you should see:** a window with your camera, and a box around your face. Press ``Ctrl+C`` in the terminal to stop.

- No box? Look straight at the camera and come closer. The service skips faces that are smaller than 110 by 150 pixels.
- Is the image upside down? Update SIC with ``pip install --upgrade social-interaction-cloud``. SIC 2.6.0 and older can do this.

How it works
------------

These lines of the demo connect the camera to the service, and the service to your code:

.. code-block:: python

   self.face_dec = FaceDetection(input_source=self.desktop_cam)
   self.face_dec.register_callback(callback=self.on_faces)

The service receives every image of the camera. SIC calls ``on_faces`` with the faces that the service found.

Other services
--------------

Every service works in the same way: start it in its own terminal, and connect to it in your application.
Most services need extra packages. For example, this installs the packages for language models:

.. code-block:: bash

   pip install --upgrade "social-interaction-cloud[llm]"

Also add ``social-interaction-cloud[llm]`` to the ``requirements.txt`` of your project, so that others can install it too.

Some services need a key or another setting. Put it in ``conf/.env`` of your project, and give that file to the service:

.. code-block:: bash

   run-llm --env-file conf/.env

A service does not read ``conf/.env`` without this option. See :doc:`../architecture/connection_settings`.

:doc:`How to use a service <../api/how_to_use_a_service>` lists the services, with their packages, commands and demos.

Next, make an application that listens and speaks: :doc:`listen_and_speak`.
