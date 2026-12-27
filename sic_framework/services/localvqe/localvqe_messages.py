"""
Messages and configuration of the LocalVQE service.
"""

from sic_framework.core.message_python2 import (
    AudioMessage,
    SICConfMessage,
    SICRequest,
)


class RefAudioMessage(AudioMessage):
    """
    The audio that the speakers play (the reference), as 16 kHz mono 16-bit PCM.

    Send it just before the same audio goes to the speakers. Send nothing while the speakers are silent.
    """


class LocalVQEResetRequest(SICRequest):
    """
    Forget all audio so far, including reference audio that was sent but not played yet.

    Send this when playback stops halfway, for example because the user interrupts the robot.
    """


class LocalVQEConf(SICConfMessage):
    """
    Configuration of the LocalVQE service.

    :param model: "v1.2", "v1.3" or the path of a .gguf file. Default: $LOCALVQE_MODEL, or else "v1.2"
    :type model: str
    :param threads: Number of CPU threads. Default: at most 4
    :type threads: int
    :param noise_gate_dbfs: Replace output below this level by silence. Without it, voice detection can hear speech
                            in the very soft echo that is left. None turns it off.
    :type noise_gate_dbfs: float
    :param reference_delay: Seconds to hold back the reference, for speakers that play late. The echo must arrive
                            between 0 and 1 second after the reference. A NAO plays a stream after about 1.05 s: use 0.5.
    :type reference_delay: float
    """

    def __init__(self, model=None, threads=None, noise_gate_dbfs=-60.0, reference_delay=0.0):
        SICConfMessage.__init__(self)
        self.model = model
        self.threads = threads
        self.noise_gate_dbfs = noise_gate_dbfs
        self.reference_delay = reference_delay
