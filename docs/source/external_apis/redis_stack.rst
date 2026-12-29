Redis Stack
===========

Most applications only need the normal Redis from :doc:`../tutorials/1_installation`.
`Redis Stack <https://redis.io/docs/latest/operate/oss_and_stack/install/install-stack/>`_ is Redis with extra parts.
You need it to search documents by their meaning, for example to let a language model answer questions about your own
documents (RAG). In SIC, these requests of the ``RedisDatastore`` service need it:

- ``IngestVectorDocsRequest``, to store documents
- ``QueryVectorDBRequest``, to search in them

These requests also need extra Python packages, to read PDF files and to make embeddings. Install them where the service runs:

.. code-block:: bash

   pip install "social-interaction-cloud[datastore]"

Redis Stack replaces the normal Redis. Stop the normal Redis first, because both use port 6379.

Start it together with the service
----------------------------------

You need `Docker <https://docs.docker.com/get-started/get-docker/>`_. This command starts Redis Stack in Docker, and then
the datastore service:

.. code-block:: bash

   run-redis --data-dir /path/to/your/data

Redis keeps its data in the folder after ``--data-dir``. Do you have your own password in ``conf/.env``? Then add
``--env-file conf/.env``, and a new container gets that password. Use ``run-redis --help`` to see the other options.

Start it yourself
-----------------

.. code-block:: bash

   docker run -d --name redis-stack -p 127.0.0.1:6379:6379 -p 127.0.0.1:8001:8001 -e REDIS_ARGS="--requirepass changemeplease" -v redis-stack-data:/data redis/redis-stack:latest

Then start the service with ``run-redis --skip-docker``.

With both ways, only your own computer can connect to Redis Stack. To use it with a robot, see
:doc:`../architecture/connection_settings`.

Look at your data
-----------------

Redis Stack comes with RedisInsight, a website to look at the data. Open http://localhost:8001 while Redis Stack runs.

Use it in your application
--------------------------

Give the password of Redis Stack in the configuration:

.. code-block:: python

   redis_conf = RedisDatastoreConf(
       host="127.0.0.1",
       port=6379,
       password="changemeplease",
   )

`demo_RAG.py <https://github.com/Social-AI-VU/sic-demos/blob/main/demos/datastore/demo_RAG.py>`_ is a complete example.
