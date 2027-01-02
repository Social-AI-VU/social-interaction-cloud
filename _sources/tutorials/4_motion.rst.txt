7: Motion of the NAO
====================

In this tutorial the NAO plays movements that it already knows. Then you make your own movement: you move the arms of the
robot by hand, record that, and let the robot repeat it.

You need ``nao_app.py`` from :doc:`nao`, and a NAO that can reach your computer. See steps 3 and 4 of that tutorial. Put the
robot on the floor with free space around it, and stay close so that you can catch it.

Step 1: play a movement
-----------------------

There are two kinds of movements:

- A *posture* is a position of the whole body, such as standing or sitting.
- An *animation* is a movement, such as waving.

Add this function above ``greet()`` in ``nao_app.py``:

.. code-block:: python

   def show_moves(self):
       """Sit down, stand up and play an animation."""
       self.nao.motion.request(NaoPostureRequest("Sit", 0.5))
       self.nao.motion.request(NaoPostureRequest("Stand", 0.5))
       self.nao.motion.request(NaoqiAnimationRequest("animations/Stand/Gestures/Enthusiastic_4"))

Then use it in ``run()``. Replace the lines ``self.greet()`` and ``self.show_camera()`` by this one:

.. code-block:: python

   self.show_moves()

Start ``python nao_app.py``.

**What you should see:** the robot sits down, stands up, makes a gesture, and crouches.

- The postures are ``"Stand"``, ``"StandInit"``, ``"StandZero"``, ``"Sit"``, ``"SitRelax"``, ``"Crouch"``, ``"LyingBack"`` and
  ``"LyingBelly"``.
- The number ``0.5`` is the speed. With a high speed, the robot can fall or give an error.
- The `list of animations <http://doc.aldebaran.com/2-4/naoqi/motion/alanimationplayer-advanced.html#animationplayer-list-behaviors-nao>`_
  has all names. Let the robot stand before an animation with ``Stand`` in its name, and sit before one with ``Sit``.

Step 2: record your own movement
--------------------------------

First, add these lines at the top of the file:

.. code-block:: python

   import time

   from sic_framework.devices.common_naoqi.naoqi_motion_recorder import (
       NaoqiMotionRecorderConf,
       NaoqiMotionRecording,
       PlayRecording,
       StartRecording,
       StopRecording,
   )
   from sic_framework.devices.common_naoqi.naoqi_stiffness import Stiffness

Second, replace the line with ``Nao(...)`` in ``setup()`` by this one. Use the IP address of your robot:

.. code-block:: python

   self.nao = Nao(ip="192.168.0.10", motion_record_conf=NaoqiMotionRecorderConf(use_sensors=True))

Third, add this function above ``greet()``:

.. code-block:: python

   def record(self, filename, seconds=10):
       """Record how somebody moves the arms of the robot, and save it in a file."""
       arms = ["LArm", "RArm"]
       self.nao.motion.request(NaoPostureRequest("Stand", 0.5))
       self.nao.stiffness.request(Stiffness(stiffness=0.0, joints=arms))

       self.nao.motion_record.request(StartRecording(arms))
       self.logger.info("Move the arms of the robot now, and not too fast")
       time.sleep(seconds)
       recording = self.nao.motion_record.request(StopRecording())

       self.nao.stiffness.request(Stiffness(stiffness=0.7, joints=arms))
       recording.save(filename)

Last, replace the line ``self.show_moves()`` in ``run()`` by this one:

.. code-block:: python

   self.record("my_wave.motion")

Start ``python nao_app.py``. The robot stands up, and its arms become loose. Move them when the terminal says so. You have
10 seconds.

**What you should see:** the file ``my_wave.motion`` in the folder of your project.

How it works
------------

- *Stiffness* is how strongly the motors hold a joint. With ``0.0`` you can move the arms by hand. With ``0.7`` the robot can
  move them itself. Do not make the legs loose while the robot stands, because it then falls.
- ``use_sensors=True`` records where the arms really are. Without it, SIC records where the robot wanted its arms to be, so your
  own movement is not in the recording.
- ``LArm`` and ``RArm`` are *chains*, groups of joints. The
  `page about the body of the NAO <http://doc.aldebaran.com/2-8/family/nao_technical/bodyparts_naov6.html#nao-chains>`_ has all names.

Step 3: replay your movement
----------------------------

Add this function above ``greet()``:

.. code-block:: python

   def replay(self, filename):
       """Play a movement from a file."""
       self.nao.motion.request(NaoPostureRequest("Stand", 0.5))
       recording = NaoqiMotionRecording.load(filename)
       self.nao.motion_record.request(PlayRecording(recording))

Then replace the line ``self.record("my_wave.motion")`` in ``run()`` by this one:

.. code-block:: python

   self.replay("my_wave.motion")

Keep your hands away from the arms, and start ``python nao_app.py``.

**What you should see:** the robot stands up and repeats your movement. You can replay the file as often as you like.

.. warning::

   Only load recordings that you made yourself, or that you got from somebody you trust. A file from somebody else can run
   programs on your computer.

Save your work on GitHub
------------------------

.. code-block:: bash

   git add nao_app.py my_wave.motion
   git commit -m "Record and replay a movement"
   git push

Try it yourself
---------------

- Let the robot speak while it moves. Use ``block=False`` in the request to ``self.nao.tts``.
- Play your recording slower: ``PlayRecording(recording, playback_speed=0.5)``.
- Record the head with ``"Head"``.

If it does not work
-------------------

- The arms stay stiff: wait until the terminal says that you can move them.
- The robot does not repeat your movement: check that ``use_sensors=True`` is in ``setup()``, and record again.
- ``No such file or directory: 'my_wave.motion'``: do step 2 first, and start the application in the folder of your project.
- The robot cannot connect: see the end of :doc:`nao`.

Video
-----

This video shows the older demos `demo_nao_motion.py <https://github.com/Social-AI-VU/sic-demos/blob/main/demos/nao/demo_nao_motion.py>`_
and `demo_nao_motion_recorder.py <https://github.com/Social-AI-VU/sic-demos/blob/main/demos/nao/demo_nao_motion_recorder.py>`_.
They do the same as this tutorial.

.. raw:: html

   <iframe width="560" height="315" src="https://www.youtube.com/embed/7FYppAlqSuE?si=uYDKxA4roJYFl_mp" title="YouTube video player" frameborder="0" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" referrerpolicy="strict-origin-when-cross-origin" allowfullscreen></iframe>

What to do next
---------------

- `demo_nao_puppeteering.py <https://github.com/Social-AI-VU/sic-demos/blob/main/demos/nao/demo_nao_puppeteering.py>`_ moves one
  robot by moving the other. You need two robots.
- :doc:`further_reading` has more demos.
