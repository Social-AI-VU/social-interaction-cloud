8: Your Application on a Reachy Mini
====================================

In this tutorial you make an application for the Reachy Mini. It moves its head, plays an emotion, shows what its camera sees,
and speaks. You start with a simulation, so you do not need the robot for most steps.

You need the project from :doc:`1_installation`. It helps to do :doc:`first_application` first. For the speaking part you
need the Google key of :doc:`listen_and_speak`.

Step 1: install the packages
----------------------------

The Reachy Mini needs Python 3.11, 3.12 or 3.13. Check the version in the environment of your project:

.. code-block:: bash

   python --version

On Ubuntu and Debian, install GStreamer first. See :doc:`../getting_started/getting_started_reachymini`.

Open ``requirements.txt`` in your project. Add ``reachy-mini`` to the names between the brackets. For example:

.. code-block:: text

   social-interaction-cloud[local-whisper-stt,google-tts,llm,reachy-mini]>=2.6.3

If you did not do the earlier tutorials, use ``social-interaction-cloud[reachy-mini]>=2.6.3``. Then activate the environment, and
install the packages:

.. code-block:: bash

   pip install -r requirements.txt

This installs about 1 GB, so it can take ten minutes or more.

Step 2: move the head
---------------------

Make a new file ``robot.py`` next to ``app.py``, with this code:

.. code-block:: python

   from sic_framework.core import sic_logging
   from sic_framework.core.sic_application import SICApplication
   from sic_framework.devices.common_reachy_mini.reachy_mini_motion import (
       ReachyMiniAnimationRequest,
       ReachyMiniHeadRequest,
   )
   from sic_framework.devices.reachy_mini import ReachyMiniDevice


   class RobotApp(SICApplication):
       """Lets a Reachy Mini move."""

       def __init__(self):
           super().__init__()
           self.set_log_level(sic_logging.INFO)
           self.load_env("conf/.env")
           self.setup()

       def setup(self):
           """Start the robot. This is a simulation."""
           self.reachy = ReachyMiniDevice(mode="sim")

       def run(self):
           try:
               self.look_around()
           except Exception as error:
               self.logger.error("The application stopped because of an error: {}".format(error))
           finally:
               self.shutdown()

       def look_around(self):
           """Look left, look right, and look ahead again."""
           self.reachy.motion.request(ReachyMiniHeadRequest(yaw=30, duration=1))
           self.reachy.motion.request(ReachyMiniHeadRequest(yaw=-30, duration=1))
           self.reachy.motion.request(ReachyMiniHeadRequest(yaw=0, duration=1))


   if __name__ == "__main__":
       RobotApp().run()

Start Redis, as in :doc:`1_installation`. Open a second terminal, activate the environment, and start the application:

.. code-block:: bash

   python robot.py

**What you should see:** the start can take up to two minutes. Then a window opens with the simulated robot.
It wakes up, looks to its left and right, and the application stops.

Messages such as ``No Reachy Mini Audio Sink card found`` are not a problem in the simulation. It uses the speakers of your
computer.

How it works
------------

- ``ReachyMiniDevice`` stands for the robot, like ``Desktop`` stands for your computer. With ``mode="sim"``, SIC starts a
  simulation.
- Each movement is a *request*. The application waits until the movement is finished, and then does the next one.
- ``yaw`` is how far the head turns, in degrees. A positive number is to the left of the robot. ``pitch`` lets it look down or
  up, and ``roll`` tilts the head.
- ``duration`` is how many seconds the movement takes. A larger number is slower.
- The robot also makes small movements by itself, as if it breathes.

Step 3: play an emotion
-----------------------

The Reachy Mini has more than 80 emotions and some dances. Add this line below ``self.look_around()`` in ``run()``:

.. code-block:: python

   self.reachy.motion.request(ReachyMiniAnimationRequest("cheerful1"))

**What you should see:** the robot looks around, and then moves cheerfully and makes a sound. The first time, it downloads the
emotions from the internet.

Other names are ``"sad1"``, ``"surprised1"`` and ``"dances/simple_nod"``.
`demo_reachy_mini_animations.py <https://github.com/Social-AI-VU/sic-demos/blob/main/demos/reachy_mini/demo_reachy_mini_animations.py>`_
shows how to get all names.

Step 4: see what the robot sees
-------------------------------

Now you show the camera of the robot, and move its head with keys. First, add these lines at the top of the file:

.. code-block:: python

   import queue

   import cv2

   from sic_framework.devices.common_reachy_mini.reachy_mini_camera import ReachyMiniCameraConf

Second, replace the line with ``ReachyMiniDevice(mode="sim")`` in ``setup()`` by these lines:

.. code-block:: python

   self.images = queue.Queue(maxsize=1)
   # flip_rgb=False gives the order of colours that the window of OpenCV expects
   self.reachy = ReachyMiniDevice(mode="sim", camera_conf=ReachyMiniCameraConf(flip_rgb=False))
   self.reachy.camera.register_callback(self.on_image)

Third, add these two functions above ``look_around()``:

.. code-block:: python

   def on_image(self, message):
       """SIC calls this for every new image."""
       if not self.images.full():
           self.images.put(message.image)

   def show_camera(self):
       """Show the camera, and turn the head with the keys l (left), r (right) and m (middle)."""
       directions = {ord("l"): 30, ord("r"): -30, ord("m"): 0}
       while not self.shutdown_event.is_set():
           try:
               image = self.images.get(timeout=0.1)
           except queue.Empty:
               continue
           cv2.imshow("What the robot sees", image)
           key = cv2.waitKey(1)
           if key == ord("q"):
               break
           if key in directions:
               request = ReachyMiniHeadRequest(yaw=directions[key], duration=1)
               self.reachy.motion.request(request, block=False)
       cv2.destroyAllWindows()

Last, add this line in ``run()``, below the line with the emotion:

.. code-block:: python

   self.show_camera()

**What you should see:** after the emotion, a second window opens with the view of the robot. The simulated robot stands in an
empty room, so you only see a floor with squares. Click on that window, and press ``l``, ``r`` and ``m`` to turn the head. Press ``q``
to stop.

With ``block=False``, the application does not wait for the movement. Without it, the image would stand still while the head
turns.

Step 5: let it speak
--------------------

The Reachy Mini has speakers, but no voice of its own. You use the voice of Google from :doc:`listen_and_speak`. Add these
lines at the top of the file:

.. code-block:: python

   import json
   from pathlib import Path

   from sic_framework.core.message_python2 import AudioRequest
   from sic_framework.services.google_tts.google_tts import (
       GetSpeechRequest,
       Text2Speech,
       Text2SpeechConf,
   )

Add these lines at the end of ``setup()``:

.. code-block:: python

   key_file = Path(__file__).resolve().parent / "conf" / "google" / "google-key.json"
   self.voice = Text2Speech(
       conf=Text2SpeechConf(
           keyfile_json=json.loads(key_file.read_text()),
           voice_name="en-US-Standard-C",
       )
   )

Add a function above ``look_around()``:

.. code-block:: python

   def say(self, text):
       """Say a text with the speakers of the robot, and wait until it is finished."""
       speech = self.voice.request(GetSpeechRequest(text))
       self.reachy.speakers.request(AudioRequest(speech.waveform, speech.sample_rate))

Then use it in ``run()``, above ``self.look_around()``:

.. code-block:: python

   self.say("Hello, I am Reachy Mini.")

Start ``run-google-tts`` in its own terminal, and start ``python robot.py`` again.

**What you should hear:** the robot says hello, and moves its head while it speaks. In the simulation, the sound comes from
your computer.

Step 6: use a real robot
------------------------

There are two kinds of Reachy Mini. Change only the part ``mode="sim"`` in ``setup()``:

.. list-table::
   :header-rows: 1
   :widths: 35 65

   * - **Robot**
     - **Replace mode="sim" by**
   * - Reachy Mini, with a battery and wifi
     - ``mode="wireless", robot_ip="192.168.0.10"``, with the IP address of your robot
   * - Reachy Mini Lite, with a USB cable
     - ``mode="local"``

Also let the robot go to its rest position at the end. Add this line in ``run()``, below ``self.show_camera()``:

.. code-block:: python

   self.reachy.rest()

Then prepare the robot:

1. Put it on a table, with free space around its head and antennas.
2. Turn it on. :doc:`../getting_started/getting_started_reachymini` shows how, and where you find the IP address.
3. For a robot with wifi, connect your computer to the same network as the robot.

Start ``python robot.py`` again. The robot now does what you saw in the simulation. You do not have to change the settings of
Redis, because all parts of SIC run on your computer.

Save your work on GitHub
------------------------

.. code-block:: bash

   git add robot.py requirements.txt
   git commit -m "Move a Reachy Mini"
   git push

Try it yourself
---------------

- Move the antennas with ``ReachyMiniAntennaRequest``.
- Give each emotion that you like its own key.
- Let the robot find faces: use ``self.reachy.camera`` as the ``input_source`` of :doc:`the face detection service <2_service>`.
- Have a conversation with the robot. Take ``talk.py`` from :doc:`language_model`, and use ``self.reachy.mic`` and
  ``self.reachy.speakers`` instead of those of ``self.desktop``.
- Interrupt the robot while it speaks. The end of :doc:`listen_and_speak` shows how to stream and stop audio. Use
  ``self.reachy.speakers`` there too.

If it does not work
-------------------

- ``The Reachy Mini daemon was not ready``: start the application again. The first start is the slowest. The page
  :doc:`../getting_started/getting_started_reachymini` shows how to wait longer.
- ``The Reachy Mini daemon stopped by itself``: close the Reachy Mini app, and other applications that use the robot.
- ``reachy-mini-daemon not found on PATH``: activate the environment of your project in this terminal.
- The camera window stays away in the simulation: do not use ``headless=True``. The simulation then has no camera.
- Nothing happens when you press a key: click on the window with the view of the robot first.
- The application cannot find the real robot: check the IP address and the network. Look whether the button on the robot is
  pushed in.
- For errors about Redis, see the end of :doc:`1_installation`. For the voice, see the end of :doc:`listen_and_speak`.

What to do next
---------------

- `More demos for the Reachy Mini <https://github.com/Social-AI-VU/sic-demos/tree/main/demos/reachy_mini>`_ show listening, face
  detection and the lights in its eyes.
- :doc:`../api/devices` lists all parts of the robot that you can use.
