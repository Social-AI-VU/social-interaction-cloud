How to use a service
=======================================

The social interaction cloud has many components available for you to speed up creating social interactions with the robots.

.. list-table::
   :header-rows: 1
   :widths: 25 15 15 15 15 15

   * - **Service**
     - **Command**
     - **Source**
     - **Demo files**
     - **Install**
     - **Notes**
   * - **Dialogflow** for creating conversational agents using google's framework. This provides a flow chart like dialog management and speech recognition.
     - ``run-dialogflow``
     - `dialogflow <https://github.com/Social-AI-VU/social-interaction-cloud/blob/main/sic_framework/services/dialogflow/dialogflow.py>`_
     - `demo_desktop_microphone_dialogflow.py <https://github.com/Social-AI-VU/sic-demos/blob/main/demos/desktop/demo_desktop_microphone_dialogflow.py>`_ or `demo_nao_dialogflow <https://github.com/Social-AI-VU/sic-demos/blob/main/demos/nao/demo_nao_dialogflow.py>`_
     - ``pip install social-interaction-cloud[dialogflow]``
     -  
   * - **Face detection** using OpenCV and the YuNet model, which is fast and can run on a laptop CPU. Use ``FaceDetectionConf`` to set the minimum size of a face
     - ``run-face-detection``
     - `face_detection <https://github.com/Social-AI-VU/social-interaction-cloud/blob/main/sic_framework/services/face_detection/face_detection.py>`_ 
     - `demo_desktop_camera_facedetection.py <https://github.com/Social-AI-VU/sic-demos/blob/main/demos/desktop/demo_desktop_camera_facedetection.py>`_ 
     - None, no extra dependencies are needed
     -  
   * - **LLM** for answers from a large language model: OpenAI, Anthropic, Google, Nebula, Hugging Face, or a model on your own server.
     - ``run-llm``
     - `llm <https://github.com/Social-AI-VU/social-interaction-cloud/tree/main/sic_framework/services/llm>`_
     - `demo_desktop_llm.py <https://github.com/Social-AI-VU/sic-demos/blob/main/demos/desktop/demo_desktop_llm.py>`_
     - ``pip install social-interaction-cloud[llm]``
     - See :doc:`llm`. It replaces ``run-gpt`` and ``run-nebula``, which are deprecated.
   * - **OpenAI Whisper** a powerful speech to text model, capable of running both local and in the cloud. Cloud usage requires a credit card. Start and end recognition is performed using python's `SpeechRecognition <https://pypi.org/project/SpeechRecognition/>`_ 
     - ``run-whisper``
     - `openai_whisper_stt <https://github.com/Social-AI-VU/social-interaction-cloud/blob/main/sic_framework/services/openai_whisper_stt/whisper_stt.py>`_ 
     - `demo_desktop_microphone_whisper.py <https://github.com/Social-AI-VU/sic-demos/blob/main/demos/desktop/demo_desktop_microphone_whisper.py>`_ 
     - ``pip install social-interaction-cloud[whisper-speech-to-text]``
     - An openai api key can be created here: https://platform.openai.com/api-keys 
   * - **Google Text to speech** using google cloud API. Requires a credit card. 
     - ``run-google-tts``
     - `google_tts <https://github.com/Social-AI-VU/social-interaction-cloud/blob/main/sic_framework/services/google_tts/google_tts.py>`_ 
     - `demo_desktop_google_tts.py <https://github.com/Social-AI-VU/sic-demos/blob/main/demos/desktop/demo_desktop_google_tts.py>`_ 
     - ``pip install social-interaction-cloud[google-tts]``
     - A credential keyfile has to be configured\: See https://console.cloud.google.com/apis/api/texttospeech.googleapis.com/. A credit card is required.
   * - **TTS** for speech from a model on your own server. The speech arrives in pieces, and you can stop it at any moment.
     - ``run-tts``
     - `tts <https://github.com/Social-AI-VU/social-interaction-cloud/tree/main/sic_framework/services/tts>`_
     - See the example in :doc:`tts`
     - None, no extra dependencies are needed
     - Needs a speech server, such as vLLM-Omni, and a recording of the voice.
   * - Natural language understanding (**NLU**), a joint learning model of intent and slot classification with BERT.
     -  
     - `nlu <https://github.com/Social-AI-VU/social-interaction-cloud/tree/nlu_component/sic_framework/services/nlu>`_ 
     - a simple demo with ASR+NLU pipeline `demo_desktop_asr_nlu.py <https://github.com/Social-AI-VU/sic-demos/blob/d50347aea5ae08c8665a5dbb558332f47126f878/demos/desktop/demo_desktop_asr_nlu.py>`_.
     - git clone & checkout the development branch **nlu_component** ``pip install ."[whisper-speech-to-text,nlu]"``
     -  
   * - **Templates** for creating your own components
     -  
     - `templates <https://github.com/Social-AI-VU/social-interaction-cloud/tree/main/sic_framework/services/templates>`_ 
     - 
     - 
     - 

    


