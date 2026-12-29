2: Your First Own Application
=============================

In this tutorial you read the application of your project, and change it in three small steps. At the end, it shows a black and
white image of your camera and takes a photo when you press a key.

You need the project from :doc:`1_installation`, with Redis running. You do not need a robot or a key for a service.

How app.py works
----------------

Open ``app.py`` in your project. The application is one class, ``MyApp``. It has four parts:

.. list-table::
   :header-rows: 1
   :widths: 20 80

   * - **Part**
     - **What it does**
   * - ``__init__()``
     - Prepares the application, and calls ``setup()``
   * - ``setup()``
     - Chooses the devices and services, and connects them to your functions
   * - ``on_image()``
     - Receives each new image. A function that SIC calls for you is a *callback*
   * - ``run()``
     - Repeats until you stop the application. Here it shows the images

These two lines in ``setup()`` do the most important work:

.. code-block:: python

   self.desktop = Desktop(camera_conf=DesktopCameraConf(flip=1))
   self.desktop.camera.register_callback(self.on_image)

The first line chooses your computer as the device, with settings for its camera. ``self.desktop.camera`` is a *connector*.
You use it as a remote control: it starts the camera, and passes on what the camera sends. The second line
says: call ``on_image()`` for every new image.

So an image makes this journey::

   camera  ->  on_image()  ->  self.images  ->  run()  ->  window

Why does ``on_image()`` not show the image itself? SIC calls it in another *thread*, a part of the program that runs at the same time
as ``run()``. OpenCV can only show a window reliably from ``run()``. The queue ``self.images`` passes the images safely from one to
the other.

Step 1: change a setting
------------------------

Your image is mirrored now, because of ``flip=1``. Turn that off in ``setup()``:

.. code-block:: python

   self.desktop = Desktop(camera_conf=DesktopCameraConf(flip=None))

Save the file, and start the application again:

.. code-block:: bash

   python app.py

**What you should see:** the image is no longer a mirror. Hold up some text: you can read it in the window.

Step 2: change the image
------------------------

Replace ``on_image()`` by this version. It makes each image black and white before it goes to the queue:

.. code-block:: python

   def on_image(self, message):
       """SIC calls this for every new image, in another thread than run()."""
       if not self.images.full():  # skip images that we cannot show in time
           gray = cv2.cvtColor(message.image, cv2.COLOR_BGR2GRAY)
           self.images.put(gray)

Start the application again.

**What you should see:** a black and white image.

``message.image`` is a normal NumPy array, so you can use everything from OpenCV and NumPy on it. Keep a callback short. While it is
busy, new images have to wait.

Step 3: take a photo
--------------------

The window already looks at the keyboard, to stop when you press ``q``. Find these two lines in ``run()``:

.. code-block:: python

   if cv2.waitKey(1) == ord("q"):
       break

Replace them by these lines. Keep them at the same distance from the left:

.. code-block:: python

   key = cv2.waitKey(1)
   if key == ord("q"):
       break
   if key == ord("s"):
       file_name = time.strftime("photo_%H%M%S.png")
       cv2.imwrite(file_name, image)
       self.logger.info("Saved {}".format(file_name))

This uses ``time``, so add it to the imports at the top of the file, below ``import queue``:

.. code-block:: python

   import time

Start the application again. Click on the window, and press ``s``.

**What you should see:** a line with ``Saved photo_...`` in the terminal, and a new file in the folder of your project.

.. warning::

   Photos of people are personal data. Add this line to the file ``.gitignore``, so that Git does not put them on GitHub:

   .. code-block:: text

      photo_*.png

Step 4: repair the check
------------------------

Your project has a check that starts the application with a fake camera. GitHub runs it after every push. Run it yourself:

.. code-block:: bash

   python -m unittest discover tests -v

**What you should see:** the check fails. That is correct, because it still expects images with colours.
Open ``tests/run_without_camera.py`` and find this line in ``fake_window()``:

.. code-block:: python

   assert image.shape == (48, 64, 3) and abs(int(image.mean()) - 200) < 5

The ``3`` stands for the three colours: blue, green and red. A black and white image does not have them, so remove it:

.. code-block:: python

   assert image.shape == (48, 64) and abs(int(image.mean()) - 200) < 5

Run the check again. It now ends with ``OK``. Change the check each time that you change on purpose what the
application shows.

Save your work on GitHub
------------------------

.. code-block:: bash

   git add app.py tests .gitignore
   git commit -m "Show a black and white image and take photos"
   git push

Try it yourself
---------------

- Show the image at half the size, with ``fx`` and ``fy`` in ``DesktopCameraConf``.
- Let the key ``g`` switch between colour and black and white.
- Put a text on the image with ``cv2.putText()``.

If it does not work
-------------------

- ``IndentationError``: a line has the wrong distance from the left. Compare it with the lines around it.
- Nothing happens when you press ``s``: click on the window with the image first. It does not work in the terminal.
- The window stays away: read the first error in the terminal. For Redis and the camera, see the end of :doc:`1_installation`.

What to do next
---------------

- Continue with :doc:`2_service`, and let an application find faces.
- :doc:`../architecture/building_blocks` explains the parts of SIC, such as connectors and services.
