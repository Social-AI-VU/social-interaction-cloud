"""
audio_playback.py

This module contains the AudioPlayback class, which speakers use to play audio while it is still arriving, and to stop it.

It must work with Python 2.7, because the speakers of NAO and Pepper can use it too.
"""

import collections
import threading
import time

from sic_framework.core.message_python2 import AudioPlaybackMessage

# Python 2.7 has no monotonic clock
_now = getattr(time, "monotonic", time.time)

BYTES_PER_SAMPLE = 2


class Sound(object):
    """
    Audio that is played as one whole: a request, a message or a stream of chunks.

    :param channels: The number of interleaved channels in the audio
    :type channels: int
    :param stream_id: The ID of the stream, or None for a request or message
    :type stream_id: str
    """

    def __init__(self, channels=1, stream_id=None):
        self.stream_id = stream_id
        self.channels = channels
        self.frame_size = BYTES_PER_SAMPLE * channels
        self.is_complete = False  # no more audio will arrive
        self.is_stopped = False
        self.seconds = 0.0  # the duration of the audio that was given to the device
        self.error = None
        self.done = threading.Event()  # set when the sound has ended, for any reason

        self._parts = collections.deque()
        self._position = 0  # in the first part
        self._incomplete_frame = b""

    def add(self, waveform, sample_rate):
        """
        Add audio to the end of this sound.

        An incomplete frame at the end is kept for the next time. Dropping it would shift all later bytes
        of the stream, which turns them into noise.

        :param waveform: 16-bit audio, with interleaved channels
        :type waveform: bytes
        :param sample_rate: The sample rate of the audio
        :type sample_rate: int
        """
        waveform = self._incomplete_frame + bytes(waveform)
        end = len(waveform) - len(waveform) % self.frame_size
        self._incomplete_frame = waveform[end:]
        if end:
            self._parts.append((waveform[:end], sample_rate))

    def take_block(self, seconds):
        """
        Take the next block of audio out of this sound.

        :param seconds: The maximum duration of the block
        :type seconds: float
        :return: The audio and its sample rate, or None if there is no audio now
        :rtype: tuple[bytes, int] | None
        """
        if not self._parts:
            return None
        waveform, sample_rate = self._parts[0]
        size = max(1, int(sample_rate * seconds)) * self.frame_size
        block = waveform[self._position : self._position + size]
        self._position += size
        if self._position >= len(waveform):
            self._parts.popleft()
            self._position = 0
        return block, sample_rate


class AudioPlayback(object):
    """
    A queue of audio, and a thread that plays it in small blocks.

    Sounds are played in the order in which they arrive. Between two blocks, the thread checks if it has to stop.
    The methods can be used from every thread. They do not wait until audio has been played.

    :param write: Plays a block of audio: ``write(waveform, sample_rate, channels)``. It must wait while the device has
        enough audio, because a stop only drops the audio that ``clear`` can drop.
    :type write: function
    :param clear: Drops the audio that the device has received but not played yet
    :type clear: function
    :param get_delay: Returns how many seconds of audio the device holds during playback
    :type get_delay: function
    :param output_message: Sends the AudioPlaybackMessages about streams
    :type output_message: function
    :param signal_to_stop: The thread ends when this event is set
    :type signal_to_stop: threading.Event
    :param stopped: This event is set when the thread has ended
    :type stopped: threading.Event
    :param logger: The logger of the speaker
    :type logger: logging.Logger
    :param finish: Called when the device has all audio of a sound, for a device that must know this. It must not wait.
    :type finish: function
    """

    BLOCK_SECONDS = 0.03

    CHUNK_TIMEOUT = 10.0
    """
    How many seconds to wait for the next chunk of a stream. Then the stream is stopped, so that an application that
    crashed does not block the speaker.
    """

    MAX_ENDED_STREAMS = 100
    """How many IDs of ended streams to remember, to ignore chunks that arrive too late."""

    _POLL_SECONDS = 0.1

    def __init__(self, write, clear, get_delay, output_message, signal_to_stop, stopped, logger, finish=None):
        self._write = write
        self._clear = clear
        self._get_delay = get_delay
        self._output_message = output_message
        self._signal_to_stop = signal_to_stop
        self._stopped = stopped
        self._logger = logger
        self._finish = finish

        # Protects everything below, and wakes up the thread
        self._changed = threading.Condition()
        self._queue = collections.deque()
        self._ending = []  # streams of which the device still plays the last part, with the time when it ends
        self._ended_streams = collections.deque(maxlen=self.MAX_ENDED_STREAMS)
        self._clear_requested = False
        self._is_closed = False

        # Only used by the thread
        self._last_written = None
        self._waiting_since = None

        self._thread = threading.Thread(target=self._run, name="AudioPlayback")
        self._thread.daemon = True

    def start(self):
        """Start the thread that plays the audio."""
        self._thread.start()

    def play(self, waveform, sample_rate, channels=1):
        """
        Add audio that is already complete to the queue.

        :param waveform: 16-bit audio, with interleaved channels
        :type waveform: bytes
        :param sample_rate: The sample rate of the audio
        :type sample_rate: int
        :param channels: The number of channels in the audio
        :type channels: int
        :return: The sound. Wait for its ``done`` event to know when the device has all of it, or when it was stopped.
        :rtype: Sound
        """
        sound = Sound(channels)
        sound.add(waveform, sample_rate)
        sound.is_complete = True
        with self._changed:
            if self._is_closed:
                sound.done.set()
            else:
                self._queue.append(sound)
                self._changed.notify_all()
        return sound

    def play_chunk(self, chunk):
        """
        Add a chunk to its stream. The first chunk of a stream puts the stream in the queue.

        :param chunk: The chunk
        :type chunk: AudioChunkMessage
        """
        if chunk.stream_id is None:
            self._logger.warning("Ignoring an audio chunk without a stream_id")
            return

        with self._changed:
            if self._is_closed or chunk.stream_id in self._ended_streams:
                return
            for sound in self._queue:
                if sound.stream_id == chunk.stream_id:
                    break
            else:
                sound = Sound(stream_id=chunk.stream_id)
                self._queue.append(sound)

            sound.add(chunk.waveform, chunk.sample_rate)
            if chunk.is_last:
                sound.is_complete = True
                self._ended_streams.append(chunk.stream_id)
            self._changed.notify_all()

    def stop(self, stream_id=None):
        """
        Stop a stream, or everything that is playing or waiting.

        :param stream_id: The stream to stop. None stops all audio, including requests.
        :type stream_id: str
        """
        with self._changed:
            sounds = list(self._queue) + [sound for _, sound in self._ending]
            for sound in sounds:
                if stream_id is None or sound.stream_id == stream_id:
                    self._mark_stopped(sound)
            if stream_id is None:
                # Also when the queue is empty, because the device can still play the last part of a request
                self._clear_requested = True
            elif stream_id not in self._ended_streams:
                self._ended_streams.append(stream_id)
            self._changed.notify_all()

    def _mark_stopped(self, sound):
        sound.is_stopped = True
        if sound.stream_id is not None and sound.stream_id not in self._ended_streams:
            self._ended_streams.append(sound.stream_id)

    def _run(self):
        try:
            while not self._signal_to_stop.is_set():
                self._handle_stops()
                self._handle_finished_streams()
                self._play_next_block()
        except Exception as e:
            self._logger.exception(e)
        finally:
            with self._changed:
                self._is_closed = True
                sounds = list(self._queue)
                self._queue.clear()
            # Requests that still wait must return, or the component cannot clean up
            for sound in sounds:
                sound.done.set()
            self._stopped.set()

    def _handle_stops(self):
        with self._changed:
            stopped = [sound for sound in self._queue if sound.is_stopped]
            stopped += [sound for _, sound in self._ending if sound.is_stopped]
            clear = self._clear_requested or any(sound is self._last_written for sound in stopped)
            self._clear_requested = False
            if stopped:
                self._queue = collections.deque(sound for sound in self._queue if not sound.is_stopped)
                self._ending = [(end, sound) for end, sound in self._ending if not sound.is_stopped]

        if clear and self._last_written is not None:
            for sound in stopped:
                if sound is self._last_written:
                    sound.seconds = max(0.0, sound.seconds - self._get_delay())
            self._last_written = None
            try:
                self._clear()
            except Exception as e:
                self._logger.error("Could not clear the audio of the speaker: {}".format(e))

        for sound in stopped:
            self._end(sound, AudioPlaybackMessage.STOPPED)

    def _handle_finished_streams(self):
        with self._changed:
            now = _now()
            finished = [sound for end, sound in self._ending if end <= now and not sound.is_stopped]
            self._ending = [(end, sound) for end, sound in self._ending if sound not in finished]
        for sound in finished:
            self._end(sound, AudioPlaybackMessage.FINISHED)

    def _play_next_block(self):
        with self._changed:
            if self._clear_requested:
                return
            if not self._queue:
                self._changed.wait(self._time_to_wait())
                return
            sound = self._queue[0]
            if sound.is_stopped:
                return

            block = sound.take_block(self.BLOCK_SECONDS)
            if block is None and not sound.is_complete:
                self._wait_for_chunk(sound)
                return
            self._waiting_since = None
            if block is None:
                self._queue.popleft()
                if sound.stream_id is not None:
                    delay = self._get_delay() if sound.seconds else 0
                    self._ending.append((_now() + delay, sound))

        if block is None:
            if self._finish is not None:
                try:
                    self._finish()
                except Exception as e:
                    self._logger.error("Could not finish the audio of the speaker: {}".format(e))
            if sound.stream_id is None:
                self._end(sound)
            return

        waveform, sample_rate = block
        is_first = not sound.seconds
        try:
            self._write(waveform, sample_rate, sound.channels)
        except Exception as e:
            self._fail(sound, e)
            return
        self._last_written = sound
        sound.seconds += float(len(waveform)) / (sound.frame_size * sample_rate)
        if is_first:
            self._report(sound, AudioPlaybackMessage.STARTED)

    def _wait_for_chunk(self, sound):
        if self._waiting_since is None:
            self._waiting_since = _now()
        if _now() - self._waiting_since > self.CHUNK_TIMEOUT:
            self._logger.warning(
                "Stopping audio stream {}: no audio arrived for {} seconds, and the last chunk was not "
                "marked with is_last".format(sound.stream_id, self.CHUNK_TIMEOUT)
            )
            self._waiting_since = None
            self._mark_stopped(sound)
        else:
            self._changed.wait(self._time_to_wait())

    def _time_to_wait(self):
        """Wait until the next stream has finished, but keep checking if the component has to stop."""
        if not self._ending:
            return self._POLL_SECONDS
        first_end = min(end for end, _ in self._ending)
        return min(self._POLL_SECONDS, max(0.001, first_end - _now()))

    def _fail(self, sound, error):
        """End a sound that the device could not play. A request gives the error to the application."""
        sound.error = error
        self._logger.error("Could not play audio: {}".format(error))
        with self._changed:
            if sound in self._queue:
                self._queue.remove(sound)
            self._mark_stopped(sound)
        self._end(sound, AudioPlaybackMessage.STOPPED)

    def _end(self, sound, state=None):
        if state is not None:
            self._report(sound, state)
        sound.done.set()

    def _report(self, sound, state):
        if sound.stream_id is None:
            return
        try:
            self._output_message(AudioPlaybackMessage(sound.stream_id, state, sound.seconds))
        except Exception as e:
            self._logger.error("Could not send the state of audio stream {}: {}".format(sound.stream_id, e))
