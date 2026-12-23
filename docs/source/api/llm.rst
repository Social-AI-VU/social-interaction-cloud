LLM service
===========

The LLM service sends a prompt to a large language model and returns the answer. The same service works with
several servers. You choose the server with the ``provider`` setting in ``LLMConf``.

Install and start it with:

.. code-block:: bash

    pip install social-interaction-cloud[llm]
    run-llm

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
   * - ``nebula``
     - The Nebula platform of the VU / Network Institute
     - ``api_key`` in the configuration, or ``NEBULA_API_KEY`` on the machine that runs the service
   * - ``huggingface``
     - Hugging Face Inference Providers, which passes the request on to a company that runs the model
     - ``api_key`` in the configuration, or ``HF_TOKEN`` on the machine that runs the service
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

For the other providers only the configuration is different:

.. code-block:: python

    conf = LLMConf(provider="openai", model="name-of-an-openai-model", api_key=environ["OPENAI_API_KEY"])

    conf = LLMConf(provider="nebula", model="FAST.gemma3:12b", api_key=environ["NEBULA_API_KEY"])

    conf = LLMConf(provider="huggingface", model="deepseek-ai/DeepSeek-V4.1-Flash:fastest", api_key=environ["HF_TOKEN"],
                   max_tokens=1000)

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

Some models use tokens to reason before they answer. With the default ``max_tokens`` of 100 the answer can then be
cut off or empty, so set a higher limit for those models.

This provider is for models that run online. To use a Hugging Face model on your own machine, start it with a
server such as vLLM and use the provider ``local`` or ``custom``.

GPT and Nebula
--------------

``GPT`` and ``Nebula`` remain available for existing applications, with ``run-gpt`` and ``run-nebula``.
They are the LLM service with a fixed provider. New applications use ``LLM``.
