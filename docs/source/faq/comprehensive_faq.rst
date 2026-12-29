Comprehensive FAQ
==================

Frequently Asked Questions and Solutions for the Social Interaction Cloud framework.

General Troubleshooting Advice:

1. Sometimes there are permission differences between using a shell within an IDE or standalone terminal. Try running the commands in a standalone terminal or using a sudo command.

2. Firewalls can sometimes block network communication. You may need to turn off your firewall.

3. If you are using WSL, WSL uses a virtual IP, which causes connection issues. See the Windows WSL Connection Issues section for more details.


.. note::
   If your issue is not covered here, please check the `troubleshooting forum <https://github.com/Social-AI-VU/social-interaction-cloud/discussions/64>`_.


.. _faq-redis-in-use:

Redis address already in use
----------------------------

.. toggle::

   **Problem:** Redis stops with ``Could not create server TCP listening socket *:6379: bind: Address already in use``.

   **Solution:** Redis probably already runs on this computer. You can often use it as it is. Stop it if you want to start
   it again with other settings.

   Windows (PowerShell):

   .. code-block:: powershell

      Stop-Process -Name redis-server

   macOS:

   .. code-block:: bash

      brew services stop redis   # if Homebrew started it
      pkill redis-server

   Ubuntu and Debian start Redis by themselves after you install it. This stops it, also after a restart of the computer:

   .. code-block:: bash

      sudo systemctl disable --now redis-server
      sudo pkill redis-server   # if it still runs


.. _faq-redis-connect:

Could not connect to Redis server
----------------------------------

.. toggle::

   **Problem:** Your application or service stops with ``Cannot connect to Redis at ...``.

   **Solution:** The error message tells the likely cause. :doc:`../architecture/connection_settings` explains each message.

   1. Check that Redis runs in another terminal. See step 3 of :doc:`../tutorials/1_installation`.
   2. Check ``DB_IP`` in ``conf/.env`` of your project. It is ``127.0.0.1`` when Redis runs on the same computer.
   3. Does the application on your computer work, but can a robot not connect? Then check two things:

      - Redis must accept connections from the network. Start it with
        ``redis-server conf/redis/redis.conf --bind 0.0.0.0``. See :ref:`redis-with-a-robot`.
      - The firewall of your computer must allow connections to Redis on port 6379.

   SIC 2.6.0 and older wait for up to a minute, and then show ``TLS required`` or ``Connection refused``.

   **Shared Redis / multiple clients:** If several machines use the same ``DB_IP``, SIC stores device reservations and data-stream metadata in Redis hashes. See :doc:`../architecture/redis_registries`.


.. _faq-redis-password:

Redis password is wrong
-----------------------

.. toggle::

   **Problem:** You see ``The password in DB_PASS is not the password of this Redis server``. SIC 2.6.0 and older show an
   ``AuthenticationError``.

   **Solution:** Use the same password in these two files, and start Redis again:

   - ``DB_PASS`` in ``conf/.env``
   - ``requirepass`` in ``conf/redis/redis.conf``

   The default password is ``changemeplease``. If you use another one, start each service with the file too, for example
   ``run-face-detection --env-file conf/.env``. The demos read the ``conf/.env`` in the folder of ``sic-demos``.


Device already reserved (multi-client or shared Redis)
------------------------------------------------------

.. toggle::

   **Problem:** ``DeviceReservationError`` or logs say the device is already reserved by another client.

   **Context:** Reservations map device identifier (usually the IP you pass to the device manager) to a **client id**. They prevent two unrelated clients from driving the same robot when sharing one Redis.

   **What to try:**

   1. Ensure only one script per machine “owns” that device, or stop the other client cleanly so its reservation is released.
   2. If the other client crashed, the framework may clear stale reservations when it detects the old client is no longer connected; if stale entries remain, restart Redis or inspect hashes ``cache:reservations`` and ``cache:data_streams`` (see :doc:`../architecture/redis_registries`).
   3. Local development against ``localhost`` / ``127.0.0.1`` skips writing reservations; behavior differs from a real LAN IP.


Could not connect to component
-------------------------------

.. toggle::

   **Problem:** "Could not connect to YourComponentNameHere on device 192.168.0.xxx"

   **Solution:** 
   This could have many different causes, but there are a few things to check:

   1. Check the IP address of the robot is correct. Press the chest button to find out.

   2. Make sure the component is running, if it is not a desktop or robot component. E.g. Dialogflow and Whisper have to be started separately.

   3. You are using the desktop or robot components directly. Use the Nao(ip=...)/Pepper(ip=...)/Desktop() wrappers which will start the components for you.


Cannot connect to robot from IDE terminal
-----------------------------------------

.. toggle::

   **Problem:** Cannot connect to NAO or Pepper robots when running scripts from an IDE terminal (e.g. VSCode), but connection works fine from standalone terminal.

   **Solution:**
   
   Some IDEs such as VSCode sandbox terminal permissions, which can prevent SSH connections to robots. Try one of these solutions:

   **Option 1:** Run the script with ``sudo`` from within VSCode:

   .. code-block:: bash

      sudo python3 your_script.py

   **Option 2:** Run your script from a standalone terminal (outside VSCode) instead of the integrated terminal.

   .. note::
      The permission sandboxing is a security feature of VSCode. If the standalone terminal works,
      the issue is specifically related to VSCode's terminal permissions, not your network or robot configuration.


AlphaMini SSH connection refused
--------------------------------

.. toggle::

   **Problem:** ``ssh u0_a25@<mini-ip> -p 8022`` returns ``Connection refused``.

   **Solution:**

   On AlphaMini, this usually means ``sshd`` is down (not listening), even if OpenSSH is already installed.
   Before reinstalling SSH packages, run the lightweight recovery helper:

   .. code-block:: bash

      python sic-demos/utils/alphamini_restart_ssh.py --mini-id <mini-id>

   Then retry SSH:

   .. code-block:: bash

      ssh u0_a25@<mini-ip> -p 8022

   To intentionally test recovery behavior, first stop ``sshd``:

   .. code-block:: bash

      python sic-demos/utils/alphamini_restart_ssh.py --mini-id <mini-id> --kill-sshd

   Then run the helper again without ``--kill-sshd`` (or start an SIC app using ``Alphamini``)
   and verify that SSH becomes available again.


Windows WSL Connection Issues
------------------------------

.. toggle::

   **Problem:**
   
   If you are using WSL, WSL uses a virtual IP, which prevents the robot from connecting directly.

   **Solution:** 
   
   1. Enable port forwarding to redirect traffic from the native Windows port to the WSL virtual port. To do this, open PowerShell (run as admin) and run the following command (replace WSL_IP with your WSL virtual IP):

   .. code-block:: bash

      netsh interface portproxy add v4tov4 listenport=6379 listenaddress=0.0.0.0 connectport=6379 connectaddress=WSL_IP

   2. In an environment variable, you need to manually pass your native Windows IP for now, because SIC can currently only retrieve the IP of the environment it’s running in—which is the virtual IP, not your native Windows IP:

   .. code-block:: bash

      DB_IP="10.x.x.x"

   3. You can also put this in ``conf/.env``. See :doc:`../architecture/connection_settings`.


Animation wrong path format error
----------------------------------

.. toggle::

   **Problem:** "RuntimeError: Wrong path format (animations/Stand/BodyTalk/BodyTalk_1) which has been converted in: animations/Stand/BodyTalk/BodyTalk_1, it should follow the pattern: package/path"

   **Solution:** 
   BodyTalk/BodyTalk_XX does not work on the NAO’s as of 16/11/2023. The Gestures do work, so try those instead (possible to record your own).


.. _faq-camera-not-showing:

Camera output not showing
-------------------------

.. toggle::

   **Problem:** The camera output does not display on screen.

   **Solution:** 
   First close other programs that use the camera, and allow access to the camera in the settings of your system.

   Solution A: run in own terminal or VS code, not in pycharm terminal.

   Solution B: On MacOS you can only use cv2.imshow from the main thread, not from other threads or callbacks (which use threads).

   Solution C: Test that the opencv module is working by writing a simple Python script that uses it.

   Solution D: If you are using WSL, OpenCV’s `imshow` can’t display an image because WSL doesn’t support GUI applications by default. You probably need to install an X server.


Personal Apple device sensors being used
-----------------------------------------

.. toggle::

   **Problem:** Personal Apple device sensors (camera/microphone) are being used instead of the Desktop's.

   **Solution:**
   On Mac you can turn off "Continuity Camera" or 

   On your iPhone, go to Settings > General > AirPlay & Handoff. Turn off Continuity Camera


.. _faq-desktop-microphone:

Microphone not capturing audio on Desktop
-----------------------------------------

.. toggle::

   **Problem:** Voice or speech demos run, but no microphone audio is captured (or the wrong input device is used), especially on Linux workstations.

   **Solution:**

   1. List available audio devices with sounddevice (installed together with SIC):

      .. code-block:: bash

         python -c "import sounddevice as sd; print(sd.query_devices())"

      Each line shows the device index, the device name and its number of input/output channels
      (for example ``(2 in, 0 out)`` for a microphone). The default input device is marked with ``>``.

   2. Pick the microphone you want and note its index. To see its default sample rate, run:

      .. code-block:: bash

         python -c "import sounddevice as sd; print(sd.query_devices(3)['default_samplerate'])"

      (replace ``3`` with your device index).

   3. Pass those values into ``MicrophoneConf`` so SIC uses the intended microphone:

      .. code-block:: python

         from sic_framework.devices.common_desktop.desktop_microphone import MicrophoneConf
         from sic_framework.devices.desktop import Desktop

         # Example values from the sounddevice output
         mic_conf = MicrophoneConf(
             device_index=3,
             sample_rate=48000,
         )
         desktop = Desktop(mic_conf=mic_conf)

   If the selected device still does not capture audio, list the devices again and check that the index did not change
   (indexes can change when you plug in or remove audio devices).


PortAudio library not found [Linux]
-----------------------------------

.. toggle::

   **Problem:** ``OSError: PortAudio library not found`` when using the desktop microphone or speakers.

   **Solution:** SIC uses sounddevice for desktop audio, which needs the PortAudio system library on Linux
   (on Mac and Windows it is included automatically):

   .. code-block:: bash

      sudo apt install libportaudio2


ImportError: libGL.so.1: cannot open shared object file
-------------------------------------------------------

.. toggle::

   **Problem:** ImportError: libGL.so.1: cannot open shared object file: No such file or directory.

   **Solution:**

   .. code-block:: bash

      sudo apt-get install python3-opencv


Incompatible architecture [Mac]
--------------------------------

.. toggle::

   **Problem:** Have ‘arm64’, need ‘x86_64’, this seems to affect the newer macbooks only.

   Someone once fixed this by trying different answers from `this stackoverflow question <https://stackoverflow.com/questions/71882029/mach-o-file-but-is-an-incompatible-architecture-have-arm64-need-x86-64-i>`_


Could not build wheels for opencv-python
-----------------------------------------

.. toggle::

   **Problem:** Could not build wheels for opencv-python.

   **Solution:**

   Try using an earlier version of opencv-python.

   .. code-block:: bash

      pip install opencv-python==4.8.1.78


.. _faq-laggy-camera:

Very laggy camera output
------------------------

.. toggle::

   **Problem:** The camera output is very laggy.

   **Solution:**

   Install libjpeg-turbo, a library that reads and writes images faster. SIC works without it, and then shows
   ``Turbojpeg not found, falling back to PIL``. You need version 3 or newer. The Python package for it comes with SIC.

   - macOS: ``brew install jpeg-turbo``
   - Windows, Ubuntu and Debian: use the installer for your system from the
     `releases of libjpeg-turbo <https://github.com/libjpeg-turbo/libjpeg-turbo/releases>`_, and keep the default folder.


Image is tinted blue
------------------------

.. toggle::

   **Problem:** Red and blue are swapped, so people look blue.

   **Solution:**

   All cameras send their colors in the order blue, green, red (BGR), and ``cv2.imshow`` expects that order.
   Remove code that swaps the colors, such as ``img[..., ::-1]`` or ``cv2.cvtColor``, before ``cv2.imshow``.

   In SIC 2.6.3 and older, NAO, Pepper and Reachy Mini send RGB. Update SIC, also on the robot.

   PIL and many models expect RGB. See :doc:`../architecture/message_system` for how to convert an image.


Webcam output is flipped
------------------------

.. toggle::

   **Problem:** Webcam output is flipped.

   **Solution:**

   If the image is upside down, update SIC. SIC 2.6.0 and older turn images upside down when TurboJPEG does not work.
   Remove code that you added to turn the image back.

   If the image is mirrored, or your camera is mounted upside down, change the ``flip`` parameter of the camera:

   .. code-block:: python

      # None: do not flip, 1: mirror, 0: upside down, -1: both
      conf = DesktopCameraConf(flip=1)
