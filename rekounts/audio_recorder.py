import threading
from collections import deque

import numpy as np
import sounddevice as sd

from rekounts.device_utils import (
    NO_MICROPHONE, audio_lock, close_input_stream, ensure_current, has_input,
    inputs_changed, open_input_stream, rescan_if_idle, resolve_input_device,
)

SAMPLE_RATE = 16000  # faster-whisper expects 16 kHz mono


def _resolve(name):
    """Resolve a mic NAME to a device index.

    The host-API table is passed along when the backend exposes one: it lets
    device_utils prefer the DirectSound copy of an endpoint over the MME/WASAPI/
    WDM-KS duplicates (only DirectSound and MME can capture at our 16 kHz) and
    refuse to open ASIO or pseudo devices.
    """
    ensure_current(sd)
    try:
        hostapis = [dict(h) for h in sd.query_hostapis()]
    except Exception:
        hostapis = None
    return resolve_input_device(name, sd.query_devices(), hostapis)


class AudioRecorder:
    """Captures microphone audio for a dictation.

    Two capture modes:

    * Legacy (``preroll_seconds <= 0``): a fresh input stream is opened on
      ``start()`` and closed on ``stop()`` - the mic is only held while
      recording.
    * Pre-roll (``preroll_seconds > 0``): the input stream is kept open
      continuously and the most recent ``preroll_seconds`` of audio are held in
      a bounded, RAM-only ring buffer. ``start()`` seeds the recording with that
      buffer so the first syllable isn't clipped. The buffered audio is never
      written to disk and is dropped on ``close()``. Keeping the stream open
      means the OS mic-in-use indicator stays lit, so pre-roll is opt-in.

    The device name is re-resolved on every ``start()`` (and, in pre-roll mode,
    the stream is reopened if the resolved device changed) so live settings
    changes take effect on the next recording without recreating the recorder.
    ``resync_device()`` applies a mic change to the pre-roll stream immediately
    instead of waiting for that next ``start()``.

    Reopening the stream always drops the pre-roll ring: those chunks came from
    a different device (or across a discontinuity), and seeding a recording with
    them is how a fresh dictation ended up opening with audio from the
    microphone the user had just switched away from.
    """

    def __init__(self, device=None, sample_rate=SAMPLE_RATE, preroll_seconds=0.0,
                 device_provider=None):
        # `device` is a static device NAME (str) or None (system default).
        # `device_provider`, if given, is a callable returning the *current*
        # configured device name; it wins over `device` so settings changes are
        # picked up on the next start() without rebuilding the recorder.
        self._device = device
        self._device_provider = device_provider
        self.sample_rate = sample_rate
        self.preroll_seconds = max(0.0, float(preroll_seconds or 0.0))

        self._lock = threading.Lock()
        self._frames = []            # frames for the in-progress recording
        self._recording = False
        self._stream = None
        self._open_device_index = None  # device index the open stream uses

        # Bounded ring buffer of recent chunks (pre-roll). RAM only.
        self._preroll = deque()
        self._preroll_samples = 0

        with audio_lock:
            self._resolve_device()

    # --- device resolution -------------------------------------------------
    def _resolve_name(self):
        if self._device_provider is not None:
            try:
                return self._device_provider()
            except Exception:
                pass
        return self._device

    def _resolve_device(self, *, rescan=False):
        """Re-resolve the configured device NAME to an index. Cheap; called on
        every start() so device/settings changes take effect."""
        name = self._resolve_name()
        self.device_name = name
        idx = _resolve(name)
        if rescan and name and idx is None and rescan_if_idle(sd):
            idx = _resolve(name)
        self._device_index = idx
        self.fell_back_to_default = name is not None and idx is None
        return idx

    # --- stream plumbing ---------------------------------------------------
    def _callback(self, indata, frames, time, status):
        chunk = indata.copy()
        with self._lock:
            if self._recording:
                self._frames.append(chunk)
            if self.preroll_seconds > 0:
                self._preroll.append(chunk)
                self._preroll_samples += len(chunk)
                max_samples = int(self.preroll_seconds * self.sample_rate)
                # Trim from the front but keep at least `max_samples` retained.
                while (self._preroll
                       and self._preroll_samples - len(self._preroll[0]) >= max_samples):
                    self._preroll_samples -= len(self._preroll.popleft())

    def _open_stream(self, idx):
        self._close_stream()
        # Every reopen is an audio discontinuity, and after a device change the
        # buffered chunks were captured on a DIFFERENT microphone. Seeding the
        # next recording with them made a fresh dictation open with up to
        # `preroll_seconds` of audio from the mic the user just moved away from.
        self._drop_preroll()
        self._stream = open_input_stream(
            sd,
            samplerate=self.sample_rate, channels=1, dtype="float32",
            device=idx, callback=self._callback,
        )
        self._open_device_index = idx

    def _open_for_recording(self, idx):
        """Open the microphone, with one more try after looking for it again: one
        that was unplugged and plugged back in is a new device to Windows."""
        try:
            self._open_stream(idx)
            return
        except Exception:
            if rescan_if_idle(sd):
                idx = self._resolve_device()
            elif has_input(sd):
                raise
        if not has_input(sd):
            raise RuntimeError(NO_MICROPHONE)
        self._open_stream(idx)

    def _drop_preroll(self):
        with self._lock:
            self._preroll.clear()
            self._preroll_samples = 0

    def _close_stream(self):
        if self._stream is not None:
            try:
                close_input_stream(self._stream)
            except Exception:
                pass
        self._stream = None
        self._open_device_index = None

    def arm(self) -> None:
        """Open the continuous input stream so pre-roll audio is buffered before
        the user starts a recording. Idempotent; a no-op when pre-roll is off.
        Call once at startup so even the first dictation has pre-roll."""
        if self.preroll_seconds <= 0:
            return
        with audio_lock:
            idx = self._resolve_device()
            if self._stream is not None and self._open_device_index == idx:
                return
            self._open_stream(idx)

    def resync_device(self) -> bool:
        """Move the always-open pre-roll stream onto the CURRENTLY configured
        microphone, right now. Returns whether the stream was reopened.

        Called when the user changes the mic in settings. Without it the
        continuous stream kept capturing from the old device until the next
        ``start()``, so the pre-roll the next dictation opens with came from the
        microphone the user had just moved away from.

        Deliberately a no-op in three cases, each of which would cost the user
        audio rather than save it:

        * pre-roll off — there is no open stream to move, and ``start()``
          already resolves the device fresh;
        * a recording is in flight — reopening mid-clip would truncate it, so
          the change is left for the next ``start()`` (the caller announces it);
        * the device did not actually change — reopening drops the pre-roll
          buffer, so a needless reopen would cost the next dictation its
          first syllable.
        """
        with audio_lock:
            if self.preroll_seconds <= 0 or self._stream is None or self._recording:
                return False
            idx = self._resolve_device()
            if self._open_device_index == idx:
                return False
            self._open_stream(idx)
            return True

    # --- recording ---------------------------------------------------------
    def start(self) -> None:
        with audio_lock:
            if (self._stream is not None and inputs_changed()
                    and (self._resolve_name() is None or self.fell_back_to_default)):
                # The pre-roll stream still uses the old default microphone, and
                # the list cannot be read again while any stream is open. One
                # that was chosen by name stays, with what it has buffered.
                self._close_stream()
            idx = self._resolve_device(rescan=True)
            if self.preroll_seconds > 0:
                if self._stream is None or self._open_device_index != idx:
                    self._open_for_recording(idx)
                with self._lock:
                    self._frames = list(self._preroll)
                    self._recording = True
            else:
                with self._lock:
                    self._frames = []
                    self._recording = True
                self._open_for_recording(idx)

    def _end_capture(self, *, discard=False):
        with self._lock:
            self._recording = False
            frames = self._frames
            self._frames = []
            if discard:
                # The same chunks also seed the next recording. Clear both
                # under the callback lock so fresh pre-roll can start at once.
                self._preroll.clear()
                self._preroll_samples = 0
        # In pre-roll mode keep the stream open for the next recording; in legacy
        # mode release the mic as soon as we stop.
        if self.preroll_seconds <= 0:
            with audio_lock:
                self._close_stream()
        return frames

    def cancel(self) -> None:
        self._end_capture(discard=True)

    def stop(self) -> np.ndarray:
        frames = self._end_capture()
        if not frames:
            return np.zeros(0, dtype="float32")
        return np.concatenate(frames, axis=None)

    def read_frames(self, offset: int):
        """Snapshot new immutable capture blocks for background transcription.

        Only copies references under the capture lock. Concatenation, voice
        detection and inference happen on the worker, never in the mic callback.
        ``stop`` still returns the complete recording for finalization/fallback.
        """
        with self._lock:
            return self._frames[offset:], len(self._frames)

    def close(self) -> None:
        """Fully release the mic and drop all buffered audio from RAM."""
        with audio_lock:
            self._close_stream()
            with self._lock:
                self._recording = False
                self._frames = []
                self._preroll.clear()
                self._preroll_samples = 0

    def current_level(self, window_frames: int = 8) -> float:
        """RMS amplitude of the most recent captured chunks (0.0 if none).
        Cheap; used to drive the live level meter."""
        from rekounts.audio_utils import rms_level
        with self._lock:
            if not self._frames:
                return 0.0
            recent = np.concatenate(self._frames[-window_frames:], axis=0).flatten()
        return rms_level(recent)

    def duration(self, audio: np.ndarray) -> float:
        return len(audio) / self.sample_rate
