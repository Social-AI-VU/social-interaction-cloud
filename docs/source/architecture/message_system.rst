Messaging System
=======================================

This section will guide you through the building blocks of the Social Interaction Cloud framework.

The messaging system is the backbone of the Social Interaction Cloud framework.
It is used to send and receive messages between components.

The messaging system is based on the Redis database.

The messaging system is used to send and receive messages between components.

Colors of images
----------------

A color image is a NumPy array with the shape ``(height, width, 3)``. The channels are in the order blue, green, red (BGR).
All cameras send this order by default, so the same code gives the same colors on a computer and on every robot.

OpenCV also uses BGR, so you can show an image directly:

.. code-block:: python

   cv2.imshow("Camera", message.image)

PIL and many models for images expect RGB. Convert the image first:

.. code-block:: python

   rgb_image = cv2.cvtColor(message.image, cv2.COLOR_BGR2RGB)

If you send an image to a service yourself, use BGR too. An image from ``cv2.imread`` is already in BGR.

.. note::

   In SIC 2.6.3 and older, NAO, Pepper and Reachy Mini send RGB. If your application swaps the colors of these cameras, remove that when you update.
   For the Reachy Mini and the computer, you can still ask for RGB with ``flip_rgb=True`` in ``ReachyMiniCameraConf`` or ``DesktopCameraConf``.
