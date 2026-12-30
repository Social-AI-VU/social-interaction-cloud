6: Your Application on a NAO
============================

In this tutorial you make an application for the NAO. It speaks, stands up, waves, and shows what its camera sees.
You write and try the whole application without the robot first, on your own computer.

You need the project from :doc:`1_installation`. It helps to do :doc:`first_application` first. From step 3 you also need:

- A NAO, and a place on the floor with free space around it.
- A network for your computer and the robot together. Use the network of your lab or your own router. Many guest and
  university networks block connections between devices.

You do not need a key. The NAO has its own voice.

Step 1: write the application without the robot
-----------------------------------------------

``NaoStub`` is a stand-in for the NAO. It does not move or speak, but writes in the terminal what the robot would do. Its
camera is the camera of your computer. So you can find mistakes in your code before you use the robot.

You need SIC 2.7.1 or newer. Open ``requirements.txt`` in your project, and change the number after ``>=`` to ``2.7.1``. Keep the
names between the brackets, if you have them. For example:

.. code-block:: text

   social-interaction-cloud>=2.7.1

Activate the environment, and install it:

.. code-block:: bash

   pip install -r requirements.txt

Make a new file ``nao_app.py`` next to ``app.py``, with this code:

.. code-block:: python

   from sic_framework.core import sic_logging
   from sic_framework.core.sic_application import SICApplication
   from sic_framework.devices.common_naoqi.naoqi_autonomous import NaoRestRequest
   from sic_framework.devices.common_naoqi.naoqi_motion import (
       NaoPostureRequest,
       NaoqiAnimationRequest,
   )
   from sic_framework.devices.common_naoqi.naoqi_text_to_speech import (
       NaoqiTextToSpeechRequest,
   )
   from sic_framework.devices.nao_stub import NaoStub


   class NaoApp(SICApplication):
       """Lets a NAO speak and wave."""

       def __init__(self):
           super().__init__()
           self.set_log_level(sic_logging.INFO)
           self.load_env("conf/.env")
           self.setup()

       def setup(self):
           """Start the robot. This is a stand-in for the robot."""
           self.nao = NaoStub()

       def run(self):
           try:
               self.greet()
           except Exception as error:
               self.logger.error("The application stopped because of an error: {}".format(error))
           finally:
               self.nao.autonomous.request(NaoRestRequest())
               self.shutdown()

       def greet(self):
           """Stand up, say hello and wave."""
           self.nao.motion.request(NaoPostureRequest("Stand", 0.5))
           self.nao.tts.request(NaoqiTextToSpeechRequest("Hello, I am a NAO robot."))
           self.nao.motion.request(NaoqiAnimationRequest("animations/Stand/Gestures/Hey_1"))


   if __name__ == "__main__":
       NaoApp().run()

Start Redis, as in :doc:`1_installation`. Open a second terminal, activate the environment, and start the application:

.. code-block:: bash

   python nao_app.py

**What you should see:** the terminal shows these texts between the other messages, and the application stops:

.. code-block:: text

   NaoStub.motion: NaoPostureRequest
   NaoStub.tts: Would say 'Hello, I am a NAO robot.'
   NaoStub.motion: NaoqiAnimationRequest
   NaoStub.autonomous: NaoRestRequest

How it works
------------

- Each part of the robot has its own name, such as ``nao.motion``, ``nao.tts`` and ``nao.autonomous``. ``tts`` means text to
  speech.
- Each action is a *request*. The application waits until the action is finished, and then does the next one.
- ``0.5`` is the speed of the movement, from 0 to 1. A NAO can fall when it moves too fast.
- ``NaoRestRequest`` lets the robot crouch and turns its motors off. It is in ``finally``, so it also happens after an error.
  A robot that keeps standing gets warm, and can fall.

Step 2: see what the robot sees
-------------------------------

Now you show the camera, and let the robot wave with a key. First, add these lines at the top of the file:

.. code-block:: python

   import queue

   import cv2

Second, add these lines at the end of ``setup()``:

.. code-block:: python

   self.images = queue.Queue(maxsize=1)
   self.nao.top_camera.register_callback(self.on_image)

Third, add these two functions above ``greet()``:

.. code-block:: python

   def on_image(self, message):
       """SIC calls this for every new image."""
       if not self.images.full():
           self.images.put(message.image)

   def show_camera(self):
       """Show the camera, and wave with the key w."""
       while not self.shutdown_event.is_set():
           try:
               image = self.images.get(timeout=0.1)
           except queue.Empty:
               continue
           cv2.imshow("What the robot sees", image)
           key = cv2.waitKey(1)
           if key == ord("q"):
               break
           if key == ord("w"):
               request = NaoqiAnimationRequest("animations/Stand/Gestures/Hey_1")
               self.nao.motion.request(request, block=False)
       cv2.destroyAllWindows()

Last, add this line in ``run()``, below ``self.greet()``:

.. code-block:: python

   self.show_camera()

Start ``python nao_app.py`` again.

**What you should see:** after the greeting, a window opens with the camera of your computer. Click on that window, and press
``w``. The terminal shows ``NaoStub.motion: NaoqiAnimationRequest`` again. Press ``q`` to stop.

With ``block=False``, the application does not wait for the movement. Without it, the image would stand still while the robot
waves.

Step 3: let the robot reach your computer
-----------------------------------------

A part of SIC runs on the NAO itself. That part must reach Redis on your computer. Normally, Redis only accepts connections
from your own computer. You change that in three steps.

**1. Choose your own password.** The normal password is public. Use the same new password in these two files:

- ``conf/redis/redis.conf``: the text after ``requirepass``
- ``conf/.env``: the text after ``DB_PASS=``

**2. Start Redis for the network.** Stop Redis with ``Ctrl+C``, and start it again with ``--bind 0.0.0.0`` at the end:

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - **System**
     - **Command**
   * - Windows
     - ``conf\redis\redis-server.exe conf/redis/redis.conf --bind 0.0.0.0``
   * - macOS, Ubuntu and Debian
     - ``redis-server conf/redis/redis.conf --bind 0.0.0.0``

**3. Allow Redis in your firewall.** Windows and macOS can ask this when Redis starts. Choose to allow it. If nothing asks,
look in the settings of your firewall. Redis uses port 6379.

.. warning::

   Other people in the network can now try to connect to your Redis. Only do this in a network that you trust. When you are
   done, stop Redis and start it without ``--bind 0.0.0.0``.

Start ``python nao_app.py`` again. It must still work with the stand-in. If it does not, check the password first.

Step 4: use the real robot
--------------------------

Prepare the robot:

1. Read the rules in :doc:`../getting_started/getting_started_nao`.
2. Put the NAO on the floor, in a crouch. Keep free space around it, and stay close so that you can catch it.
3. Press the button on its chest to turn it on. This takes a few minutes.
4. Press the button once more. The robot says its IP address, for example ``192.168.0.10``.

Then change two things in ``nao_app.py``. First, replace the line that imports ``NaoStub`` by this one:

.. code-block:: python

   from sic_framework.devices import Nao

Second, replace the line with ``NaoStub()`` in ``setup()`` by this one, with the IP address of your robot:

.. code-block:: python

   self.nao = Nao(ip="192.168.0.10")

Start ``python nao_app.py`` again. The first time, SIC installs itself on the robot. This can take a few minutes, and the robot
needs internet for it. The same happens after you update SIC on your computer.

**What you should see:** the NAO stands up, says hello and waves. Then a window opens with the view of the robot. Click on that
window, and press ``w`` to let it wave again. Press ``q`` to stop. The robot then crouches.

If you stop the application with ``Ctrl+C``, the robot can stay on its feet. Press the button on its chest twice to let it rest.

Save your work on GitHub
------------------------

.. code-block:: bash

   git add nao_app.py requirements.txt
   git commit -m "Let a NAO speak and wave"
   git push

Do not add ``conf/redis/redis.conf``, because your password is in it.

Try it yourself
---------------

- Let the robot move its arms while it speaks: ``NaoqiTextToSpeechRequest("I like to talk.", animated=True)``.
- Let it speak Dutch: ``NaoqiTextToSpeechRequest("Hallo!", language="Dutch")``. The language must be installed on the robot.
- Let it find faces: use ``self.nao.top_camera`` as the ``input_source`` of :doc:`the face detection service <2_service>`.
- Have a conversation with the robot. Take ``talk.py`` from :doc:`language_model`, use ``self.nao.mic`` instead of the
  microphone of ``self.desktop``, and let ``self.nao.tts`` say the answers.

Start each service with ``--env-file conf/.env``, for example ``run-face-detection --env-file conf/.env``. Otherwise it does not
know your new password.

If it does not work
-------------------

- ``Could not connect to DesktopCameraSensor``: your SIC is older than 2.7.1. Install the new version, see step 1.
- No window with the camera of your computer: see :ref:`faq-camera-not-showing`.
- ``The password in DB_PASS is not the password of this Redis server``: see :ref:`faq-redis-password`.
- ``Redis only accepts connections from this computer``: start Redis with ``--bind 0.0.0.0``, see step 3.
- ``Could not connect to device on ip``: check the IP address, and check that the robot and your computer are in the same network.
- ``Could not start SIC on remote device``: the robot cannot reach Redis. Check your firewall, see step 3.
- ``Failed to install sic``: check that the robot has internet.
- ``is already reserved by another client``: somebody else uses this robot.
- For other errors about Redis, see :doc:`../architecture/connection_settings`.

What to do next
---------------

- Continue with :doc:`4_motion` to play, record and replay movements.
- `More demos for the NAO <https://github.com/Social-AI-VU/sic-demos/tree/main/demos/nao>`_ show the buttons, the lights and
  listening.
- :doc:`../api/devices` lists all parts of the robot that you can use.
