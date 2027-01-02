4: Listen and Speak
===================

In this tutorial you make an application that listens to you and says back what it heard. This is the first half of a
conversation with a computer or robot.

- **Listening** uses Whisper, a model that turns speech into text on your own computer. It needs no key, and your voice stays
  on your computer.
- **Speaking** uses Google, which turns text into speech. It needs a key. You can stop after the listening part if you do
  not have one.

You need the project from :doc:`1_installation`, a microphone and speakers. It helps to do :doc:`first_application` and
:doc:`2_service` first.

Step 1: install the packages
----------------------------

Open ``requirements.txt`` in your project. Replace the line of ``social-interaction-cloud`` by the line for your system:

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - **System**
     - **Line in requirements.txt**
   * - Windows, Ubuntu and Debian
     - ``social-interaction-cloud[local-whisper-stt,google-tts]>=2.6.1``
   * - macOS with an Apple chip
     - ``social-interaction-cloud[local-whisper-stt-mac,google-tts]>=2.6.1``

Then activate the environment of your project, and install the packages:

.. code-block:: bash

   pip install -r requirements.txt

Step 2: download the model
--------------------------

You only do this once. On Windows, Ubuntu and Debian, this downloads about 150 MB:

.. code-block:: bash

   python -c "from faster_whisper import WhisperModel; WhisperModel('base')"

On macOS, SIC uses a larger model. This downloads about 1.6 GB:

.. code-block:: bash

   python -c "from huggingface_hub import snapshot_download; snapshot_download('mlx-community/whisper-large-v3-turbo')"

Step 3: listen
--------------

Make a new file ``talk.py`` next to ``app.py``, with this code:

.. code-block:: python

   from sic_framework.core import sic_logging
   from sic_framework.core.sic_application import SICApplication
   from sic_framework.devices.desktop import Desktop
   from sic_framework.services.local_whisper_stt.local_whisper import (
       GetTranscript,
       LocalWhisper,
       LocalWhisperConf,
   )


   class TalkApp(SICApplication):
       """Listens to you, and repeats what you said."""

       def __init__(self):
           super().__init__()
           self.set_log_level(sic_logging.WARNING)
           self.load_env("conf/.env")
           self.setup()

       def setup(self):
           """Choose the devices and services."""
           self.desktop = Desktop()
           self.whisper = LocalWhisper(
               input_source=self.desktop.mic,
               conf=LocalWhisperConf(language="en", model_size="base"),
           )

       def listen(self):
           """Wait for one sentence, and return it as text."""
           reply = self.whisper.request(GetTranscript(timeout=10, phrase_time_limit=15))
           return reply.transcript

       def run(self):
           try:
               while not self.shutdown_event.is_set():
                   print("Say something, or say stop.")
                   text = self.listen()
                   if not text:
                       continue  # nobody said anything
                   print("You said:", text)
                   if "stop" in text.lower():
                       break
           except Exception as error:
               self.logger.error("The application stopped because of an error: {}".format(error))
           finally:
               self.shutdown()


   if __name__ == "__main__":
       TalkApp().run()

Now you need three terminals in the folder of your project. Activate the environment in the last two:

1. Start Redis, as in :doc:`1_installation`. Skip this if it still runs.
2. Start the service with ``run-local-whisper``.
3. Start your application with ``python talk.py``.

**What you should see:** after a few seconds, the application prints ``Say something, or say stop.`` Say a sentence. When you
are silent for a moment, your sentence appears after ``You said:``. Say "stop" to end the application.

How it works
------------

In :doc:`first_application`, SIC called your function for every image. That is a *callback*. Here your application asks a
question and waits for the answer. That is a *request*:

.. code-block:: python

   reply = self.whisper.request(GetTranscript(timeout=10, phrase_time_limit=15))

- The microphone sends its sound to the service all the time, because it is the ``input_source``.
- The request tells the service to listen for one sentence. The service only sends your text back.
- ``timeout`` is how many seconds it waits for you to start. If you say nothing, the text is empty.
- ``phrase_time_limit`` is how many seconds one sentence can take.

Step 4: get a key for Google
----------------------------

Follow :doc:`../external_apis/google_cloud`. For this tutorial you only need the **Cloud Text-to-Speech API**. Google can ask
for a credit card, also when your use is free.

Save the key file as ``conf/google/google-key.json`` in your project.

.. warning::

   Everyone who has this file can use Google at your cost. Never share it. Git ignores the files in ``conf/google``, so it
   does not go to GitHub.

Step 5: speak
-------------

Change ``talk.py`` in four places. First, add these lines at the top of the file:

.. code-block:: python

   import json
   from pathlib import Path

   from sic_framework.core.message_python2 import AudioRequest
   from sic_framework.devices.common_desktop.desktop_speakers import SpeakersConf
   from sic_framework.services.google_tts.google_tts import (
       GetSpeechRequest,
       Text2Speech,
       Text2SpeechConf,
   )

Second, replace ``self.desktop = Desktop()`` in ``setup()`` by these lines:

.. code-block:: python

   # The voices of Google that we use have 24000 sound samples per second
   self.desktop = Desktop(speakers_conf=SpeakersConf(sample_rate=24000))
   key_file = Path(__file__).resolve().parent / "conf" / "google" / "google-key.json"
   self.voice = Text2Speech(
       conf=Text2SpeechConf(
           keyfile_json=json.loads(key_file.read_text()),
           voice_name="en-US-Standard-C",
       )
   )

Third, add a function above ``run()``:

.. code-block:: python

   def say(self, text):
       """Say a text, and wait until it is finished."""
       speech = self.voice.request(GetSpeechRequest(text))
       self.desktop.speakers.request(AudioRequest(speech.waveform, speech.sample_rate))

Last, use it in ``run()``, below ``print("You said:", text)``:

.. code-block:: python

   self.say("You said: " + text)

Open one more terminal, activate the environment, and start the service with ``run-google-tts``. Then start
``python talk.py`` again.

**What you should hear:** your computer says what you said. The application waits until the computer is silent before it
listens again, so it does not hear itself.

Extra: stream and stop audio
----------------------------

``say()`` waits until all speech is ready, and you cannot interrupt it. Some services send speech in small parts. The
speakers of the computer, the Reachy Mini and the NAO can play the first part while the rest is still on its way:

.. code-block:: python

   import uuid

   from sic_framework.core.message_python2 import AudioChunkMessage, StopAudioMessage

   def on_playback(message):
       print(message.stream_id, message.state, message.seconds)

   self.desktop.speakers.register_callback(on_playback)

   stream_id = str(uuid.uuid4())  # a new ID for every stream
   for chunk in chunks:  # 16-bit mono audio
       self.desktop.speakers.send_message(AudioChunkMessage(chunk, 24000, stream_id))
   self.desktop.speakers.send_message(AudioChunkMessage(b"", 24000, stream_id, is_last=True))

- ``send_message`` does not wait. SIC calls ``on_playback`` when the stream is ``started``, and when it is ``finished`` or
  ``stopped``.
- Always send a last chunk with ``is_last=True``. Without it, the speakers wait 10 seconds for more audio before they play
  something else.
- ``StopAudioMessage(stream_id)`` stops one stream. ``StopAudioMessage()`` stops all audio, also the audio of an
  ``AudioRequest``. That request then returns early.

.. note::

   Only these speakers can do this now. The computer needs SIC 2.7.0 or newer, and the Reachy Mini needs SIC 2.7.2 or
   newer. The NAO needs SIC 2.7.3 or newer, on the computer and on the robot.

   - On a wireless Reachy Mini, the sound starts and stops later than ``on_playback`` says. In our test, this was about
     0.6 seconds after the application asked for it.
   - On a NAO with NAOqi 2.8, you hear the sound 0.11 to 0.14 seconds after the application sends the first chunk. After a
     stop, it is silent within 0.14 seconds.
   - Pepper uses the same code, but nobody has tested this on a Pepper. If it does not work on a robot, the log says so,
     and the stream is ``stopped`` at once. An ``AudioRequest`` still works.
   - On NAO and Pepper, ``AudioRequest(..., is_stream=True)`` is an older way to send stereo audio. If you send it in
     small parts, it starts after about a second. ``StopAudioMessage()`` needs about 0.8 seconds to stop it.

Save your work on GitHub
------------------------

.. code-block:: bash

   git add talk.py requirements.txt
   git status
   git commit -m "Listen and speak"
   git push

Look at the output of ``git status`` before you go on. ``google-key.json`` must not be in the list.

Try it yourself
---------------

- Let the computer give its own answer when it hears "hello" or "goodbye".
- Speak another language. Change ``language`` in ``LocalWhisperConf``, for example to ``"nl"``. Then choose a
  ``language_code`` and ``voice_name`` for ``Text2SpeechConf`` from the
  `voices of Google <https://cloud.google.com/text-to-speech/docs/voices>`_.
- On Windows, Ubuntu and Debian, try ``model_size="small"``. It understands you better, but it is slower.

If it does not work
-------------------

- Nothing happens, and after about two minutes you see ``Could not connect to LocalWhisperComponent``: the service does not
  run, or it still downloads the model. Start ``run-local-whisper`` in its own terminal, and check step 2.
- ``Could not connect to Text2SpeechService``: start ``run-google-tts`` in its own terminal.
- It never hears you: check in your system settings which microphone your computer uses. On macOS, allow the terminal to use
  the microphone.
- It misses a very short word, such as "up": say it louder, or come closer to the microphone. Sounds shorter than 0.2
  seconds are ignored, to skip clicks.
- It hears other words than you said: come closer to the microphone, and try a larger model.
- ``No such file or directory`` with ``google-key.json``: check the name and the folder of the key file.
- An error of Google with ``403``: enable the Cloud Text-to-Speech API in your Google project, and wait a few minutes.
- You see text but hear nothing: check the volume, and which speakers your computer uses.
- For errors about Redis, see the end of :doc:`1_installation`.

What to do next
---------------

- Continue with :doc:`language_model`, and let a language model answer you.
- :doc:`3_api_key` shows Dialogflow, another way to understand what people mean.
- :doc:`How to use a service <../api/how_to_use_a_service>` lists the other services for listening and speaking.
