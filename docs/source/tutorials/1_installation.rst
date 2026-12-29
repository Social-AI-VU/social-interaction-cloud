1: Installation
===============

In this tutorial you make your own project and see your own camera in it. You need a computer with a camera.
You do not need a robot or a key for a service.

You start from `sic-app-template <https://github.com/Social-AI-VU/sic-app-template>`_, a small project that has everything
to run an application with the Social Interaction Cloud (SIC).

What you need
-------------

- **Python 3.10 to 3.14.** We recommend `Python 3.12 <https://www.python.org/downloads/>`_, because all extras of SIC support it.
- **Git.** On Windows, use the `installer of Git <https://git-scm.com/downloads/win>`_ and keep the default settings.
  On macOS, use ``brew install git``. On Ubuntu and Debian, use ``sudo apt install git``.
- **A GitHub account**, to keep your own copy of the project.

Step 1: make your own project
-----------------------------

1. Open `sic-app-template <https://github.com/Social-AI-VU/sic-app-template>`_ on GitHub.
2. Choose **Use this template**, and then **Create a new repository**.
3. Clone your new repository, and go to its folder. Use your own names in these commands:

.. code-block:: bash

   git clone https://github.com/YOUR-NAME/YOUR-PROJECT.git
   cd YOUR-PROJECT

Step 2: install
---------------

Open the block of your system, and run the commands in the folder of your project. They make a virtual environment in ``.venv``,
install SIC in it, and make the file ``conf/.env`` for your settings.

.. admonition:: Windows (PowerShell)
   :class: dropdown

   .. code-block:: powershell

      python -m venv .venv
      .venv\Scripts\Activate.ps1
      pip install -r requirements.txt
      copy conf\.example_env conf\.env

   If Windows does not allow the second line, run this first:

   .. code-block:: powershell

      Set-ExecutionPolicy -Scope Process RemoteSigned

   Redis is already in the project, in ``conf\redis``.

.. admonition:: macOS
   :class: dropdown

   .. code-block:: bash

      brew install redis
      python3 -m venv .venv
      source .venv/bin/activate
      pip install -r requirements.txt
      cp conf/.example_env conf/.env

.. admonition:: Ubuntu and Debian
   :class: dropdown

   .. code-block:: bash

      sudo apt install redis-server libportaudio2 python3-venv
      sudo systemctl disable --now redis-server   # we start Redis ourselves
      python3 -m venv .venv
      source .venv/bin/activate
      pip install -r requirements.txt
      cp conf/.example_env conf/.env

You see ``(.venv)`` at the start of the line when the environment is active. Activate it again in every new terminal.

You do not have to change ``conf/.env`` now. Later you put the keys for services there. Never share this file.

Step 3: start Redis
-------------------

The parts of SIC talk to each other through `Redis <https://redis.io/>`_, so Redis must run when you use SIC.
Start it in the folder of your project, and keep the terminal open:

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - **System**
     - **Command**
   * - Windows
     - ``conf\redis\redis-server.exe conf/redis/redis.conf``
   * - macOS, Ubuntu and Debian
     - ``redis-server conf/redis/redis.conf``

Step 4: run your application
----------------------------

Open a second terminal in the folder of your project. Activate the environment, and start the application:

.. code-block:: bash

   python app.py

**What you should see:** a window with the image of your camera. Press ``q`` in that window to stop.

The message ``Turbojpeg not found, falling back to PIL`` is not a problem. See :ref:`faq-laggy-camera` if you want to
make the camera faster.

If it does not work
-------------------

- ``Cannot connect to Redis``: the message tells the likely cause. Usually Redis is not running yet. See :ref:`faq-redis-connect`.
- ``Address already in use``: see :ref:`faq-redis-in-use`.
- ``The password in DB_PASS is not the password of this Redis server``: see :ref:`faq-redis-password`.
- The image is upside down: update SIC with ``pip install --upgrade social-interaction-cloud``. SIC 2.6.0 and older can do this.
- No window with your camera: see :ref:`faq-camera-not-showing`. On macOS, allow the terminal to use the camera, and start
  the application again.

Get the demos
-------------

The next tutorials use `sic-demos <https://github.com/Social-AI-VU/sic-demos>`_, a collection of examples for every
robot and service. Clone it next to your project, not inside it. The demos have their own file with settings, so make that too.
Start in the folder of your project:

.. code-block:: bash

   cd ..
   git clone https://github.com/Social-AI-VU/sic-demos.git
   cp sic-demos/conf/.example_env sic-demos/conf/.env

The demos can use the environment of your project, so you do not have to install SIC again.

What to do next
---------------

- Open ``app.py`` and read the comments. This is the file that you change to make your own application.
- Continue with :doc:`2_service`.
