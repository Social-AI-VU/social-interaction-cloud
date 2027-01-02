NLU service
===========

The NLU service finds the meaning of an answer in its text. Your application sends what the person said, and the meanings
that are possible. It gets back:

- the **intent**: which of the meanings fits
- the **entities**: the words or values that you asked for

For example, the robot asks "Wat is je lievelingsdier?" and the child says "ik vind honden het leukst". The intent is
``names_animal``, and the entity ``animal`` is ``honden``.

The service only works with text. It does not listen, so use it after a speech recognition such as Whisper.

Dialogflow or NLU
-----------------

.. list-table::
   :header-rows: 1
   :widths: 20 40 40

   * -
     - Dialogflow
     - NLU
   * - Input
     - Speech. It does speech recognition and intents in one step
     - Text, from every speech recognition
   * - Intents and entities
     - In an agent, which somebody makes and trains before
     - In each request of your application
   * - Where it runs
     - At Google
     - On a machine of your own
   * - ``confidence``
     - Yes
     - ``None`` with the provider ``local``

Install and start
-----------------

The service can work in several ways, called providers. Today there is one: ``local``, a language model on a machine of your
own. Its server must be OpenAI-compatible and support ``structured_outputs``, such as vLLM.

.. code-block:: bash

   pip install "social-interaction-cloud[nlu]"
   run-nlu --env-file conf/.env

``conf/.env`` has these settings, on the machine that runs the service. They are the same as for the provider ``local`` of
:doc:`llm`:

.. code-block:: bash

   # The address of the model server. It ends in /v1
   LOCAL_LLM_URL=http://127.0.0.1:8000/v1
   # The key of the model server. Leave this line out if it needs no key
   LOCAL_MODEL_KEY=the-key-of-the-model-server

Your application never needs the address or the key, and does not need the extra ``[nlu]``. To run the service for everyone
in a lab, see :doc:`../architecture/shared_machine`.

.. note::

   What the person said goes over Redis to the machine that runs the service, and from there to its model server. The
   service does not write it in its log. The model server has a log of its own, so check its settings before a study.

Example
-------

.. code-block:: python

   from sic_framework.core.sic_application import SICApplication
   from sic_framework.services.nlu import NLU, NLUConf, NLURequest

   app = SICApplication()
   app.load_env("conf/.env")  # before the first connector

   # Add ip="lab-server" if the service runs on a shared machine with that name
   nlu = NLU(conf=NLUConf(provider="local"))

   reply = nlu.request(NLURequest(
       "ik vind honden het leukst",
       question="Wat is je lievelingsdier?",
       intents={
           "names_animal": ["een kat", "ik hou van paarden"],
           "dont_know": ["weet ik niet"],
       },
       entities={"animal": "the animal that the person likes"},
   ))

   if reply.error:
       print("Something went wrong:", reply.error)
   elif reply.intent is None:
       print("Not understood. Ask the question again.")
   else:
       print(reply.intent, reply.entities)  # names_animal {'animal': 'honden'}

   app.shutdown()

Without ``model``, the service uses the model of the server. If the server has more than one, set the name in ``NLUConf`` or
``NLURequest``.

A second ``NLU(...)`` in the same application with the same ``ip`` replaces the first one. Use one for all your questions.
If one question needs other settings, put them in its ``NLURequest``.

Intents
-------

``intents`` has a name for each possible meaning, with examples of answers.

- Choose names that say what the answer means, such as ``names_animal``. The model reads them too.
- Give two to five short examples, in the language of the person. The list can also be empty.
- Use examples that differ from each other. Do not try to list every possible answer.
- Make sure that two intents do not mean almost the same.
- Always give the ``question`` of the robot. "Tuurlijk!" only has a meaning together with the question.
- Only give the meanings that are possible at this moment. A short list is faster and gives fewer mistakes.
- The name ``none`` is not possible, because the service uses it itself.

Entities
--------

There are two kinds:

.. code-block:: python

   entities={
       "animal": "the animal that the person likes",  # words that the person said
       "size": ["small", "large"],  # one value from a list
   }

- With a **description**, the value has the words of the person, next to each other and with the mistakes of the speech
  recognition. The service leaves out words that the person did not say, because a model can make something up.
- With a **list**, the value is always one from the list. The person can use other words, such as "a huge one" for ``large``.
- An entity that was not found is not in ``reply.entities``. So use ``reply.entities.get("animal")``.
- Each entity has one value. For "dogs and cats", you can get one of the two.

A request with entities takes longer than one with only intents. Leave ``entities`` out if you do not need them.

What ``None`` means
-------------------

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - Result
     - Meaning
   * - ``error`` has a text
     - Something went wrong, such as a server that does not answer. The other fields say nothing
   * - ``intent`` is ``None``, without an ``error``
     - No intent fits, or the text was empty. Your application can ask the question again. ``entities`` can still have a
       value
   * - ``intent`` is ``None``, in a request without ``intents``
     - This is always so. Look at ``entities``
   * - ``confidence`` is ``None``
     - The provider cannot tell how sure it is. This is always so for ``local``

A language model can choose a wrong intent, and ``local`` cannot say how sure it is. Ask for a confirmation before something
important.

Time
----

The service waits at most 5 seconds for the model server, with a second attempt included. It also stops when your application
stops waiting, which is the ``timeout`` of ``nlu.request()``. You then get an ``error``. Only a server that sends its answer in
slow pieces can take longer.
