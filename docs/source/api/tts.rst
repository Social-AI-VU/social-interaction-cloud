TTS service
===========

The TTS service turns text into speech. It sends the speech in pieces while it is being made, so a robot can start to
speak before the whole sentence is ready. Your application can stop the speech at any moment.

The service can work with several speech servers, called providers. Today there is one: ``local``, a speech server on a
machine of your own. For the voices of ElevenLabs and Google, use the services in :doc:`services`.

Install and start
-----------------

The service needs no extra packages. Install SIC, set the address of the speech server, and start the service:

.. code-block:: bash

   pip install social-interaction-cloud
   run-tts --env-file conf/.env

``conf/.env`` has these settings, on the machine that runs the service:

.. code-block:: bash

   # The address of the speech server. It ends in /v1
   LOCAL_TTS_URL=http://127.0.0.1:8001/v1
   # The key of the speech server. Leave this line out if it needs no key
   LOCAL_MODEL_KEY=the-key-of-the-speech-server

Your application never needs the address or the key. To run the service for everyone in a lab, see
:doc:`../architecture/shared_machine`.

The speech server must accept a recording of the voice with every request, in ``ref_audio`` and ``ref_text``. vLLM-Omni
does this, for example with the model Higgs Audio v3. This is not part of the API of OpenAI, so many other servers cannot do
it.

Example
-------

This application makes a voice from a recording, says a sentence on the speakers of the computer, and stops it when you press
Enter:

.. code-block:: python

   import threading
   import wave

   from sic_framework.core.message_python2 import StopAudioMessage
   from sic_framework.core.sic_application import SICApplication
   from sic_framework.devices.common_desktop.desktop_speakers import SpeakersConf
   from sic_framework.devices.desktop import Desktop
   from sic_framework.services.tts import TTS, RegisterVoiceRequest, TTSConf, TTSRequest

   app = SICApplication()
   app.load_env("conf/.env")  # before the first device or connector

   desktop = Desktop(speakers_conf=SpeakersConf(sample_rate=24000))
   # Add ip="lab-server" if the service runs on a shared machine with that name
   tts = TTS(conf=TTSConf(provider="local", voice="robin"))
   tts.register_callback(desktop.speakers.send_message)  # play each piece as soon as it arrives

   # Make the voice
   with wave.open("robin.wav") as clip:  # 16-bit mono, about 10 seconds
       waveform, rate = clip.readframes(clip.getnframes()), clip.getframerate()
   reply = tts.request(RegisterVoiceRequest("robin", waveform, rate, transcript="The exact text of the recording."))
   print(reply.error or "The voice is ready")

   # Say a sentence
   request = TTSRequest("Hello! Shall we begin? I know a long story about a robot and a very small bird.", stream=True)


   def speak():
       reply = tts.request(request)
       print(reply.error or "All speech has been made")


   threading.Thread(target=speak).start()

   input("Press Enter to stop the speech\n")
   tts.send_message(StopAudioMessage(request.stream_id))  # stop making it
   desktop.speakers.send_message(StopAudioMessage(request.stream_id))  # stop playing it

   app.shutdown()

- ``tts.request()`` returns when all speech has been made. That is earlier than when it has been played. The speakers tell
  when they are finished, see :doc:`../tutorials/listen_and_speak`.
- The reply always has all audio in ``waveform`` and ``sample_rate``. Leave out ``stream=True`` if you only need that.
- ``sample_rate`` in ``TTSConf`` or ``TTSRequest`` asks for audio with another sample rate. Not every model can make that.
  Higgs Audio v3 always gives 24,000 Hz. vLLM-Omni then refuses the request, and the reply has an ``error``. Leave
  ``sample_rate`` out for that model.
- Only the speakers of the computer and the Reachy Mini can play speech in pieces.

Voices
------

The service makes a voice from a recording of somebody who speaks. Choose it with care, because the result sounds like it:

- Use about 10 seconds. The service accepts 1 to 30 seconds.
- Record one person in a quiet room, in the language and the tone that the robot must have.
- Save it as 16-bit mono WAV.
- ``transcript`` must be exactly what the person says.

.. warning::

   A recording of a voice is personal data. Only use one of an adult who gave written consent for this use. Never use the
   voice of a child, and never put a recording in a public repository.

The service keeps a voice in its memory until the application stops, and never writes the recording to disk. So:

- Register your voices each time your application starts, and again after a new ``TTS(...)``.
- The voices of your application are not available to others. But two applications with the same ``SIC_IP`` share one
  service, with its voices and settings. See :ref:`shared-machine-own-name`.
- A second ``TTS(...)`` in the same application with the same ``ip`` replaces the first one. Use one for all your voices,
  and choose the voice with ``TTSRequest(text, voice="robin")``.

Registering can take longer than speaking, because the server prepares the voice. Do it before the conversation starts.

After a restart of the speech server, the first sentence with each voice takes longer, because the server prepares the
recording again (about 5 seconds longer with Higgs Audio v3). You do not have to register the voice again.

Text
----

- Send one sentence at a time, or a few short ones.
- The service removes emojis, because a model can read them aloud or stumble over them. Nothing else in your text changes.
- Some models understand tags such as ``<|emotion:amusement|>``. The provider ``local`` gets them as they are.
- The same sentence can sound a little different each time. Use ``seed`` to choose a reading: the same number normally
  gives the same one.

Stop
----

``StopAudioMessage(stream_id)`` stops one request. Send the same message to the speakers, because they can still have audio
that was not played yet. Every ``TTSRequest`` has its own ``stream_id``.

``StopAudioMessage()`` without an ID stops the request that is running, and all requests that were sent before it. Requests
that you send later work normally. A ``RegisterVoiceRequest`` always continues.

The reply of a stopped request has ``stopped=True`` and the audio so far.

- Make a new ``TTSRequest`` for every sentence. The service and the speakers remember the ID of a stopped request, so the
  same object gives no sound when you send it again.
- The service handles requests one by one. The reply to a stopped request that was still waiting comes when the request
  before it has ended.

Errors
------

A problem with the speech does not raise an exception in your application. The reply then has a description in ``error``,
and the audio that did arrive:

.. code-block:: python

   reply = tts.request(TTSRequest("Hello!", stream=True))
   if reply.error:
       print("No complete speech:", reply.error)

With ``stream=True``, the last chunk has ``is_last=True``, also after an error or a stop.

A wrong provider, or a ``LOCAL_TTS_URL`` that is not set, already gives an error at ``TTS(...)``.

The service waits at most:

- 10 seconds for the first audio, and then 10 seconds for each next piece
- 30 seconds for a new voice

It also stops when your application stops waiting, so that a robot does not say something that is no longer relevant. The
time that a request waits behind others counts too. Set that time with ``timeout``, which is 100 seconds by default:

.. code-block:: python

   try:
       reply = tts.request(TTSRequest("Hello!", stream=True), timeout=20)
   except TimeoutError:
       print("Not ready within 20 seconds")

The service gives up at the same moment. So instead of a ``TimeoutError``, you can also get a reply with an ``error``.

.. list-table::
   :header-rows: 1
   :widths: 45 55

   * - Error
     - Cause and solution
   * - ``This machine has no local speech server: LOCAL_TTS_URL is not set``
     - Set it on the machine that runs the service, or use ``ip=`` to connect to a machine that has a speech server
   * - ``Voice ... is not registered``
     - Send a ``RegisterVoiceRequest`` first, also after you start your application again
   * - ``No answer from the speech server``
     - The speech server does not run, or ``LOCAL_TTS_URL`` is wrong
   * - ``The speech server sent no audio within 10 seconds``
     - The speech server is starting or too busy
   * - ``The speech server does not accept the key``
     - ``LOCAL_MODEL_KEY`` is not the key of the speech server
   * - ``The connection to the speech server broke before the speech was complete``
     - The speech server stopped or had an error halfway. Look in its log

Classes
-------

See "Text-to-Speech Services" in :doc:`services` for all classes and settings.
