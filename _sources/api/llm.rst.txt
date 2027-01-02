LLM service
===========

The LLM service sends a prompt to a large language model and returns the answer. The same service works with
several servers. You choose the server with the ``provider`` setting in ``LLMConf``.

Install and start it with:

.. code-block:: bash

    pip install social-interaction-cloud[llm]
    run-llm

For the Claude models of Anthropic, install ``social-interaction-cloud[llm-anthropic]`` instead. It has everything of
``[llm]`` too. ``run-llm`` then needs some seconds more to start, and the first time after installing up to a few minutes.

Providers
---------

.. list-table::
   :header-rows: 1
   :widths: 15 45 40

   * - **Provider**
     - **Where requests go**
     - **Key**
   * - ``local``
     - The model server that the machine running the service knows, for example a vLLM server in the lab. Its address is in the environment variable ``LOCAL_LLM_URL`` on that machine.
     - ``LOCAL_MODEL_KEY`` on that machine, if the server needs one. Your application never needs the address or the key.
   * - ``openai``
     - OpenAI
     - ``api_key`` in the configuration, or ``OPENAI_API_KEY`` on the machine that runs the service
   * - ``anthropic``
     - Anthropic, for the Claude models. Needs the extra ``[llm-anthropic]``.
     - ``api_key`` in the configuration, or ``ANTHROPIC_API_KEY`` on the machine that runs the service
   * - ``google``
     - Google, for the Gemini models. Not for applications for people under 18. See `Google`_.
     - ``api_key`` in the configuration, or ``GEMINI_API_KEY`` on the machine that runs the service
   * - ``nebula``
     - The Nebula platform of the VU / Network Institute, for a Pro account
     - ``api_key`` in the configuration, or ``NEBULA_API_KEY`` on the machine that runs the service
   * - ``nebula-try``
     - The Nebula server for trial accounts
     - The same as for ``nebula``. A key works on the server of its own account.
   * - ``huggingface``
     - Hugging Face Inference Providers, which passes the request on to a company that runs the model
     - ``api_key`` in the configuration, or ``HF_TOKEN`` on the machine that runs the service
   * - ``mistral``
     - Mistral
     - ``api_key`` in the configuration, or ``MISTRAL_API_KEY`` on the machine that runs the service
   * - ``mistral-eu``
     - The server of Mistral that processes requests in the EU and EFTA countries. See `Mistral`_.
     - The same as for ``mistral``
   * - ``custom``
     - The OpenAI-compatible server in ``base_url``
     - ``api_key`` in the configuration, if the server needs one

A key in the configuration travels to the service over Redis. A key in the environment of the service does not.

Examples
--------

A model on a machine in the lab:

.. code-block:: python

    from sic_framework.services.llm import LLM, LLMConf, LLMRequest

    conf = LLMConf(provider="local", model="gemma4", max_tokens=60, temp=0.7,
                   extra_body={"chat_template_kwargs": {"enable_thinking": False}})
    llm = LLM(ip="gx10-lab", conf=conf)   # ip= is the SIC_IP of the machine that runs the service
    reply = llm.request(LLMRequest(prompt="Zeg hallo tegen een kind van acht."))
    print(reply.response)

``extra_body`` holds options for one specific model. The service passes them to the server as they are.

To run the service on such a machine, see :doc:`../architecture/shared_machine`.

For the other providers only the configuration is different:

.. code-block:: python

    conf = LLMConf(provider="openai", model="gpt-6-luna", api_key=environ["OPENAI_API_KEY"],
                   reasoning_effort="none")

    conf = LLMConf(provider="anthropic", model="claude-haiku-5-5", api_key=environ["ANTHROPIC_API_KEY"],
                   reasoning_effort="none")

    conf = LLMConf(provider="google", model="gemini-3.5-flash-lite", api_key=environ["GEMINI_API_KEY"],
                   reasoning_effort="minimal")

    conf = LLMConf(provider="nebula", model="FAST.gemma3:12b", api_key=environ["NEBULA_API_KEY"])

    conf = LLMConf(provider="huggingface", model="deepseek-ai/DeepSeek-V4.1-Flash:fastest", api_key=environ["HF_TOKEN"],
                   max_tokens=1000)

    conf = LLMConf(provider="mistral", model="mistral-small-2603", api_key=environ["MISTRAL_API_KEY"],
                   reasoning_effort="none")

    conf = LLMConf(provider="custom", model="my-model", base_url="http://192.168.0.10:8000/v1")

Ask the server which models it has:

.. code-block:: python

    from sic_framework.services.llm import AvailableModelsRequest

    print(llm.request(AvailableModelsRequest()).models)

To receive the answer in pieces while it is being written, register a callback and set ``stream=True``.
Pieces have ``is_stream_chunk`` set to ``True``. The last message has the complete answer.

.. code-block:: python

    def on_response(message):
        if message.is_stream_chunk:
            print(message.response, end="", flush=True)

    llm.register_callback(on_response)
    llm.request(LLMRequest(prompt="Tell me a story.", stream=True))

Models that reason
------------------

Many current models reason before they answer. You do not see that text, but it takes time and counts towards
``max_tokens``. With the default of 100 tokens the answer can then be cut off or empty.

- For a spoken conversation, set ``reasoning_effort`` to the lowest value that the model accepts, such as ``"none"``
  or ``"low"``. The values differ per model.
- If the model has to reason, set a higher ``max_tokens``, for example 1000.
- ``finish_reason`` in the response is ``"length"`` if ``max_tokens`` cut the answer off, and usually ``"stop"``
  if the answer is complete.
- Leave ``temp`` empty for these models, because some reject it. The model then uses its own default.
- ``"none"`` turns reasoning off for ``openai`` and ``anthropic``. Not every model allows that. Claude Haiku 5.5 does, but
  Claude Opus 5.6 and Claude Sonnet 5.6 always reason. The response then has an ``error``, and you can use ``"low"``.
- For the Gemini 3 and Gemini 4 models of ``google``, ``"none"`` gives an ``error``. Use ``"minimal"`` or ``"low"``. See
  `Google`_.
- For ``mistral`` and ``mistral-eu``, ``"none"`` works with Mistral Small 4 (``mistral-small-2603``). Mistral Large 4
  always reasons and accepts ``"low"``, ``"medium"`` and ``"high"``.
- The same value does not mean the same amount of reasoning for models of different companies.
- For the other providers it depends on the model and the server. Some models need an option in ``extra_body``, as in the
  first example above.

``reasoning_effort`` in ``LLMConf`` belongs to the model in ``LLMConf``. A request that names another model has to
give its own.

Prompt caching
--------------

A server can remember the start of a prompt that it has read before. It then reads the next prompt faster, and
OpenAI charges less for that part. This only works for the part at the start that is exactly the same as before.

- Put text that never changes, such as the role of the robot, the rules and background information, in
  ``system_message`` in ``LLMConf``.
- Add new turns at the end of ``context_messages`` and leave the earlier ones as they are.
- Put text that changes, such as the time or what the robot sees, in ``prompt``. In a system message it makes
  everything after it new to the server.

.. code-block:: python

    conf = LLMConf(provider="openai", model="gpt-6-luna", reasoning_effort="none",
                   system_message=LONG_BACKGROUND_STORY)
    llm = LLM(conf=conf)
    reply = llm.request(LLMRequest(prompt="Who are you?"))
    print(reply.cached_tokens)

``cached_tokens`` in the response is the number of tokens that came from the cache. It is ``None`` if the server
does not tell, and usually 0 for the first request.

.. list-table::
   :header-rows: 1
   :widths: 20 80

   * - **Provider**
     - **Caching**
   * - ``openai``
     - Works by itself. With GPT-5.6 or later, the first time costs 1.25 times the normal price for that part, and after
       that a tenth or less. The cache lasts at least 30 minutes.
   * - ``anthropic``
     - Only with ``cache_prompt=True`` in ``LLMConf``. See below.
   * - ``google``
     - Works by itself, but Google does not promise it. Gemini 4 models only cache a prompt of at least 4,096 tokens.
       ``cached_tokens`` is ``None`` if nothing came from the cache.
   * - ``mistral`` and ``mistral-eu``
     - Works best with a ``prompt_cache_key``. See `Mistral`_.
   * - ``local`` and ``custom``
     - A setting of the server. vLLM has it on by default. Start vLLM with ``--enable-prompt-tokens-details`` to get
       ``cached_tokens``.
   * - ``nebula``, ``nebula-try`` and ``huggingface``
     - Depends on the server that runs the model.

OpenAI only caches a prompt of at least 1,024 tokens, which is about 700 English words. For a shorter prompt, and most
prompts for a robot are shorter, caching does nothing. A small model, a low ``reasoning_effort``, short answers and
``stream=True`` then help more.

``GPT`` puts ``role_messages`` before the system message, so use ``context_messages`` for the conversation there.

Anthropic
---------

The settings and the answers are the same as for the other providers, with these differences:

- ``temp`` is not possible. Anthropic removed it for all its models, so a request with ``temp`` gives an ``error``.
- ``response_format`` only accepts the type ``json_schema``. Every object in the schema needs
  ``"additionalProperties": False``.
- ``cache_prompt=True`` lets Anthropic remember the system message in ``LLMConf`` and the conversation so far, for 5
  minutes after the last request. The first time, that part of the prompt costs 1.25 times the normal price. After
  that it costs a tenth or less. Prompts below a minimum length are not remembered. That is 512 tokens for the newest
  models and up to 4,096 for older ones.
  Other providers ignore this setting. Use it to save money, not time: in a test with Claude Haiku 5.5 and prompts of
  2,300 to 16,800 tokens, answers from the cache did not start sooner.
- ``finish_reason`` is ``"refusal"`` if the model did not want to answer. The text is then empty or stops halfway, and
  there is no ``error``. The service never switches to another model by itself, so that in a study you always know which
  model answered.

Check the rules on keeping data before you use these models in a study, certainly in one with children. Anthropic keeps
the prompts and answers of Claude Opus 5.6 and of the Claude Fable models for 30 days, except for organizations with a
special agreement. Compare this with your data management plan, and see
https://platform.claude.com/docs/en/manage-claude/api-and-data-retention.

Google
------

.. warning::

   Do not use this provider in an application or a study for children. The terms of Google do not allow it in an
   application that is directed towards people under 18, or that they are likely to use. You must be 18 or older to use
   it yourself too.

- For users in the European Economic Area, Switzerland or the United Kingdom, the terms only allow the paid service. Use
  a key of a Google Cloud project with billing.
- In the paid service, Google does not use the prompts and answers to improve its products. It does keep them for a
  limited time to find abuse, and does not say how long. They can be stored in any country. Compare this with your data
  management plan.
- ``reasoning_effort="none"`` gives an ``error`` for the Gemini 3 and Gemini 4 models. Google would silently use
  ``"minimal"`` instead, and in a study you must know what the model did.
- ``"minimal"`` is the lowest effort, but not every model accepts it. If you get an ``error``, use ``"low"``.
- ``gemini-3.5-flash-lite`` with ``"minimal"`` suits a spoken conversation. In a test in December 2026 it used no tokens to
  reason, and the first text came after about 0.4 seconds. ``gemini-helium`` still reasoned with ``"minimal"``, and
  took 1 to 1.5 seconds. For such a model, set a higher ``max_tokens``, for example 1000.

The rules can change. Read the `terms of the Gemini API <https://ai.google.dev/gemini-api/terms>`__ before you start a
study.

The service uses the OpenAI-compatible API of Google, which Google calls beta.

Mistral
-------

The settings and the answers are the same as for the other providers. ``mistral`` and ``mistral-eu`` use the same key,
but not the same server:

- ``mistral-eu`` processes the requests in the EU and EFTA countries. It costs 1.1 times the normal price, and its
  models can differ. Use ``AvailableModelsRequest`` to see which ones it has.
- This is about the processing of requests only. Mistral can store some data about your account in other places.

The last message must come from the user. A request with an assistant message at the end and no ``prompt`` gives an
``error``.

Mistral Large 4 can use 100 tokens for reasoning alone, even with ``reasoning_effort="low"``. The answer is then empty,
so set a higher ``max_tokens``.

To make it more likely that Mistral uses its cache, give each conversation a name of its own:

.. code-block:: python

    conf = LLMConf(provider="mistral", model="mistral-small-2603", reasoning_effort="none",
                   extra_body={"prompt_cache_key": "conversation-1"})

Do not use the name of a person for this.

Check the rules on data before you use these models in a study, certainly in one with children:

- Mistral can use prompts and answers to train its models, unless you turn that off. The switch is in the admin panel,
  under Privacy. Check it for a paid account too.
- Mistral keeps prompts and answers for 30 days to look for abuse, according to its privacy policy of September 2026.
- An organization with a paid account can ask Mistral to keep no prompts and answers. This is called zero data retention.
  Using ``mistral-eu`` does not turn it on.

Compare this with your data management plan. See the `privacy policy <https://legal.mistral.ai/terms/privacy-policy>`__,
the `data processing agreement <https://legal.mistral.ai/terms/data-processing-addendum>`__ and
`zero data retention <https://docs.mistral.ai/admin/monitor-comply/zero-data-retention>`__.

Errors
------

A wrong key, an unknown model or a lost connection does not raise an exception in your application. The response
then has a description in ``error``. The text is empty, or the part of a stream that did arrive.

.. code-block:: python

    reply = llm.request(LLMRequest(prompt="Tell me a story."))
    if reply.error:
        print("No answer:", reply.error)

The service waits at most 90 seconds for the server, and tries once more if the connection fails. It also stops when
your application stops waiting, so that the next request does not have to wait for an old one. Set that time with
``timeout``, which is 100 seconds by default:

.. code-block:: python

    try:
        reply = llm.request(LLMRequest(prompt="Tell me a story."), timeout=20)
    except TimeoutError:
        print("No answer within 20 seconds")

A stream stops at that time too. Its last message then has the text so far and an ``error``.

Hugging Face
------------

Create a fine-grained token on Hugging Face with the permission "Make calls to Inference Providers".

Several companies can run the same model. The end of the model name decides which one answers:

- ``:fastest`` takes the company with the highest speed.
- ``:cheapest`` takes the company with the lowest price.
- A name, such as ``:novita``, takes that company.
- Without an ending, Hugging Face chooses.

Hugging Face can switch to another company when one is down or busy. Name the company if you need to know who
answers and who receives the text, for example in a study.

This provider is for models that run online. To use a Hugging Face model on your own machine, start it with a
server such as vLLM and use the provider ``local`` or ``custom``.

GPT and Nebula
--------------

.. warning::

   ``GPT``, ``Nebula``, ``run-gpt`` and ``run-nebula`` are deprecated. They still work, but will be removed in SIC 3.0.
   Use ``LLM`` and ``run-llm`` instead.

They are the LLM service with a fixed provider. To move an application to ``LLM``:

1. Install ``social-interaction-cloud[llm]`` instead of ``[openai-gpt]`` or ``[nebula]``.
2. Start ``run-llm`` instead of ``run-gpt`` or ``run-nebula``. In a ``docker-compose.yml``, use
   ``docker/services/llm/Dockerfile``.
3. Change the code:

.. code-block:: python

    # Before
    gpt = GPT(conf=GPTConf(openai_key=environ["OPENAI_API_KEY"]))
    reply = gpt.request(GPTRequest("Hello"))

    # After
    llm = LLM(conf=LLMConf(provider="openai", model="gpt-6-luna", reasoning_effort="none",
                           api_key=environ["OPENAI_API_KEY"]))
    reply = llm.request(LLMRequest("Hello"))

.. code-block:: python

    # Before
    nebula = Nebula(conf=LLMConf(api_key=environ["NEBULA_API_KEY"], model="a-model"))

    # After
    llm = LLM(conf=LLMConf(provider="nebula", model="a-model", temp=0.7, api_key=environ["NEBULA_API_KEY"]))

``LLM`` leaves a few choices to you that ``GPT`` and ``Nebula`` made:

- **Model:** ``LLM`` has no default model. ``GPT`` uses ``gpt-6-luna`` without reasoning.
- **Temperature:** ``LLM`` uses the default of the model. ``Nebula`` uses 0.7, and so does ``GPT`` if you name another
  model than ``gpt-6-luna``. Set ``temp=0.7`` to keep that.
- **Order of messages:** ``LLM`` puts the system message before ``role_messages``. ``GPT`` puts it after.
- **Usage data:** ``LLM`` only sends ``usage_data`` with ``return_usage_data=True``. ``GPT`` always sends it, and also
  adds ``raw_response`` to an answer that is not streamed.

OpenAI shuts down ``gpt-4o``, ``gpt-4o-mini``, ``gpt-4.1`` and ``gpt-4.1-mini`` on 14 January 2027. A ``GPTConf``
without a model now uses ``gpt-6-luna`` without reasoning. An application that names one of the old models has to
choose another one.
