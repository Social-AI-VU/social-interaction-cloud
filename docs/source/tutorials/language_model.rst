5: Talk with a Language Model
=============================

In this tutorial you have a conversation with your computer. You say something, a large language model (LLM) thinks of an
answer, and your computer says it.

You continue with ``talk.py`` from :doc:`listen_and_speak`. You also need a key of OpenAI, Anthropic or Hugging Face. Did you
skip the speaking part of that tutorial? Then you can read the answers in the terminal.

Step 1: choose a provider and get a key
---------------------------------------

The language model runs on the computers of a company, the *provider*. Choose one, and make a key on its website:

.. list-table::
   :header-rows: 1
   :widths: 18 42 40

   * - **Provider**
     - **Make a key**
     - **Line for conf/.env**
   * - OpenAI
     - `API keys of OpenAI <https://platform.openai.com/api-keys>`__
     - ``OPENAI_API_KEY=your-key``
   * - Anthropic
     - `API keys of Anthropic <https://platform.claude.com/settings/keys>`__
     - ``ANTHROPIC_API_KEY=your-key``
   * - Hugging Face
     - `Tokens of Hugging Face <https://huggingface.co/settings/tokens>`__, with the permission
       "Make calls to Inference Providers"
     - ``HF_TOKEN=your-key``
   * - Mistral
     - `Console of Mistral <https://console.mistral.ai>`__
     - ``MISTRAL_API_KEY=your-key``

Put the line of your provider in ``conf/.env`` of your project, with your own key.

.. warning::

   Everyone who has your key can use the model at your cost. Never put it in your code, and never share ``conf/.env``.
   Set a limit for the costs on the website of your provider, if it has one.

Step 2: install the packages
----------------------------

Open ``requirements.txt`` in your project. Add ``llm`` to the names between the brackets, or ``llm-anthropic`` if you use
Anthropic. For example:

.. code-block:: text

   social-interaction-cloud[local-whisper-stt,google-tts,llm]>=2.6.1

Activate the environment of your project, and install the packages:

.. code-block:: bash

   pip install -r requirements.txt

With ``llm-anthropic``, this can take several minutes on Windows. The first start of ``run-llm`` is then slow too.

Step 3: let the model answer
----------------------------

Change ``talk.py`` in four places. First, add this line to the imports at the top:

.. code-block:: python

   from sic_framework.services.llm import LLM, LLMConf, LLMRequest

Second, add these lines at the end of ``setup()``:

.. code-block:: python

   self.llm = LLM(
       conf=LLMConf(
           provider="openai",
           model="gpt-6-luna",
           reasoning_effort="none",
           max_tokens=150,
           system_message="You are a friendly robot. Answer in one or two short sentences.",
       )
   )

This is for OpenAI. For another provider, change these settings:

.. list-table::
   :header-rows: 1
   :widths: 22 24 32 22

   * - **Setting**
     - **Anthropic**
     - **Hugging Face**
     - **Mistral**
   * - ``provider``
     - ``"anthropic"``
     - ``"huggingface"``
     - ``"mistral"``
   * - ``model``
     - ``"claude-haiku-5-5"``
     - ``"deepseek-ai/DeepSeek-V4.1-Flash:fastest"``
     - ``"mistral-small-2603"``
   * - ``reasoning_effort``
     - ``"none"``
     - Remove this line
     - ``"none"``
   * - ``max_tokens``
     - ``150``
     - ``1000``
     - ``150``

Third, add a function above ``run()``:

.. code-block:: python

   def think(self, text):
       """Ask the language model for an answer."""
       reply = self.llm.request(LLMRequest(prompt=text))
       if reply.error or not reply.response:
           print("No answer:", reply.error or reply.finish_reason)
           return "Sorry, I have no answer."
       return reply.response

Last, change ``run()``. Replace all lines from ``print("You said:", text)`` up to and including ``break`` by these lines. Leave out
the line with ``self.say()`` if you skipped the speaking part:

.. code-block:: python

   print("You said:", text)
   if "stop" in text.lower():
       break
   answer = self.think(text)
   print("Robot:", answer)
   self.say(answer)

Start Redis, ``run-local-whisper`` and ``run-google-tts``, as in :doc:`listen_and_speak`. Open one more terminal, activate the
environment, and start the service for language models. It reads your key from ``conf/.env``:

.. code-block:: bash

   run-llm --env-file conf/.env

Then start ``python talk.py``, and ask a question.

**What you should see:** your question after ``You said:``, and an answer after ``Robot:``. Your computer also says the answer.

How it works
------------

Every sentence goes through three services:

.. code-block:: text

   microphone -> Whisper -> text -> language model -> answer -> Google -> speakers

- ``system_message`` tells the model who it is and how to answer. The person who talks with it does not see this text.
- ``max_tokens`` limits the length of an answer. A token is a part of a word.
- ``reasoning_effort="none"`` lets the model answer without reasoning first. That is faster, so it suits a conversation.
  Not every model can do this.

Step 4: give it a role
----------------------

Change ``system_message``, and start ``talk.py`` again. For example:

.. code-block:: python

   system_message="You are a robot in a museum about space. You like to ask questions. Answer in one or two short sentences.",

Keep the sentence about short answers. The answers are spoken, and long answers are tiring to listen to.

Step 5: let it remember
-----------------------

Say "My name is Sam", and then ask "What is my name?" The model does not know. It only gets your last sentence, and it
remembers nothing by itself. Your application must send the earlier sentences each time.

Add this line at the end of ``setup()``:

.. code-block:: python

   self.conversation = []

Then replace the function ``think()`` by this one:

.. code-block:: python

   def think(self, text):
       """Ask the language model for an answer, and remember the conversation."""
       reply = self.llm.request(LLMRequest(prompt=text, context_messages=self.conversation))
       if reply.error or not reply.response:
           print("No answer:", reply.error or reply.finish_reason)
           return "Sorry, I have no answer."
       self.conversation.append({"role": "user", "content": text})
       self.conversation.append({"role": "assistant", "content": reply.response})
       return reply.response

**What you should see:** the model now knows your name. It forgets the conversation when you stop the application.

Before you use this with other people
-------------------------------------

- **The text goes to a company.** Whisper keeps the voice on your computer, but the provider gets everything that people say, as
  text. Google gets the answers. Tell people this before they start, and ask them not to say private things.
- **A study needs more.** Check the rules of your university and your data management plan first, certainly for a study with
  children. :doc:`../api/llm` tells more about the providers.
- **The model can be wrong.** It can make things up, or say something that does not suit your study. Test it well, and stay
  nearby when people talk with it.
- **Write down the model that you used.** Another model gives other answers.

Save your work on GitHub
------------------------

.. code-block:: bash

   git add talk.py requirements.txt
   git status
   git commit -m "Talk with a language model"
   git push

Look at the output of ``git status`` before you go on. ``conf/.env`` must not be in the list.

Try it yourself
---------------

- Let the robot start the conversation with a question.
- Let the model end the conversation in a friendly way when you say "stop".
- Try another model, and compare how fast it answers and what it says.

If it does not work
-------------------

- ``Could not connect to LLMComponent``: start ``run-llm --env-file conf/.env`` in its own terminal, and wait until it runs.
- ``provider 'openai' needs a key``, or the name of your provider: check the name of the key in ``conf/.env``. Also check that
  you started ``run-llm`` with ``--env-file conf/.env``.
- ``The server does not accept the key``: compare the key in ``conf/.env`` with the website of your provider. Start ``run-llm``
  again after each change.
- An error about ``quota``, ``credit`` or ``billing``: add credit to your account at the provider.
- ``needs an extra package``: use ``llm-anthropic`` in step 2, and start ``run-llm`` again.
- ``No answer: length``: the model used all its tokens before it could answer. Make ``max_tokens`` higher.
- For errors about listening, speaking or Redis, see the end of :doc:`listen_and_speak`.

What to do next
---------------

- Continue with :doc:`nao` if you have a NAO, or with :doc:`reachy_mini` if you have a Reachy Mini.
- Do you want to decide yourself what the robot says, and when? `Tell a story with Nardial <https://github.com/Social-AI-VU/nardial/tree/main/docs/tutorial>`_
  shows how to write a structured conversation.
- :doc:`../api/llm` explains all settings, other providers, and how to use a model on your own server.
- `demo_desktop_llm.py <https://github.com/Social-AI-VU/sic-demos/blob/main/demos/desktop/demo_desktop_llm.py>`_ shows how to receive
  an answer while the model still writes it.
