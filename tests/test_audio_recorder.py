"""AudioRecorder tests with a fake sounddevice backend (no real hardware).

Exercises the pre-roll ring buffer and per-start device re-resolution without
touching PortAudio.
"""
import sys
import threading
from types import SimpleNamespace

import numpy as np
import pytest

import rekounts.audio_recorder as ar
from rekounts import device_utils
from rekounts.audio_recorder import AudioRecorder


class FakeStream:
    def __init__(self, samplerate, channels, dtype, device, callback):
        self.callback = callback
        self.device = device
        self.started = False
        self.closed = False

    def start(self):
        self.started = True

    def stop(self):
        self.started = False

    def close(self):
        self.closed = True

    # helper for tests: push an audio chunk through the callback
    def feed(self, samples):
        chunk = np.full((samples, 1), 0.2, dtype="float32")
        self.callback(chunk, samples, None, None)


class FakeSd:
    def __init__(self, devices):
        self._devices = devices
        self.streams = []

    def query_devices(self):
        return self._devices

    def InputStream(self, **kw):
        s = FakeStream(**kw)
        self.streams.append(s)
        return s


DEVICES = [
    {"name": "Default Mic", "max_input_channels": 2},
    {"name": "USB Mic", "max_input_channels": 1},
    {"name": "Speakers", "max_input_channels": 0},
]


@pytest.fixture
def fake_sd(monkeypatch):
    sd = FakeSd(DEVICES)
    monkeypatch.setattr(ar, "sd", sd)
    monkeypatch.setattr(device_utils, "_open_streams", 0)
    return sd


def test_legacy_mode_opens_on_start_closes_on_stop(fake_sd):
    rec = AudioRecorder(device=None, preroll_seconds=0.0)
    assert fake_sd.streams == []          # nothing open until start
    rec.start()
    assert len(fake_sd.streams) == 1
    stream = fake_sd.streams[0]
    assert stream.started is True
    stream.feed(16000)
    audio = rec.stop()
    assert len(audio) == 16000
    assert stream.closed is True          # mic released on stop


def test_stop_does_not_allocate_two_full_recordings(fake_sd):
    import tracemalloc

    recorder = AudioRecorder()
    recorder.start()
    for _ in range(60):
        fake_sd.streams[-1].feed(16000)
    tracemalloc.start()
    try:
        audio = recorder.stop()
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert audio.shape == (60 * 16000,)
    assert peak < audio.nbytes * 1.5


def test_background_reads_include_preroll_and_never_consume_stop_audio(fake_sd):
    rec = AudioRecorder(preroll_seconds=0.5)
    rec.arm()
    stream = fake_sd.streams[0]
    stream.feed(8000)
    rec.start()
    stream.feed(4000)
    first, position = rec.read_frames(0)
    stream.feed(7000)
    rest, position = rec.read_frames(position)
    assert rec.read_frames(position)[0] == []
    expected = np.concatenate(first + rest).reshape(-1)
    np.testing.assert_array_equal(rec.stop(), expected)
    assert len(expected) == 19000
    assert rec.read_frames(0) == ([], 0)


def test_preroll_keeps_stream_open_and_seeds_recording(fake_sd):
    rec = AudioRecorder(device=None, preroll_seconds=0.5)  # 8000 samples @16k
    rec.arm()
    assert len(fake_sd.streams) == 1
    stream = fake_sd.streams[0]
    # buffer some pre-roll audio before "recording" starts
    stream.feed(4000)
    stream.feed(4000)
    rec.start()                           # should seed with buffered pre-roll
    stream.feed(4000)                     # live recording audio
    audio = rec.stop()
    # pre-roll (~8000, bounded) + 4000 live; at least the live + one pre-roll chunk
    assert len(audio) >= 8000
    assert stream.closed is False         # stream stays open for next dictation
    assert rec._stream is stream


def test_preroll_ring_buffer_is_bounded(fake_sd):
    rec = AudioRecorder(device=None, preroll_seconds=0.5)  # cap ~8000 samples
    rec.arm()
    stream = fake_sd.streams[0]
    for _ in range(20):                   # feed 20 * 2000 = 40000 samples
        stream.feed(2000)
    # ring buffer must not grow unbounded; stays close to the 8000 cap
    assert rec._preroll_samples <= 8000 + 2000


@pytest.mark.parametrize("cancel", [True, False])
def test_only_cancel_discards_preroll_before_the_next_recording(fake_sd, cancel):
    from rekounts.controller import AppController

    rec = AudioRecorder(preroll_seconds=0.5)
    ctrl = AppController(rec, None, None, None)
    assert ctrl.start_recording()
    stream = fake_sd.streams[0]
    stream.feed(2000)  # below the minimum duration, so no transcription
    if cancel:
        ctrl.cancel_recording()
    else:
        ctrl.stop_recording()
    assert not stream.closed
    stream.feed(500)
    rec.start()
    assert len(rec.stop()) == (500 if cancel else 2500)
    rec.close()


def test_start_reresolves_device_each_time(fake_sd):
    current = {"name": None}
    rec = AudioRecorder(device_provider=lambda: current["name"], preroll_seconds=0.0)
    rec.start()
    assert fake_sd.streams[-1].device is None      # system default
    rec.stop()
    current["name"] = "USB Mic"                     # user changes mic in settings
    rec.start()
    assert fake_sd.streams[-1].device == 1          # index of USB Mic, re-resolved
    rec.stop()


def test_missing_named_device_sets_fell_back_flag(fake_sd):
    rec = AudioRecorder(device="Nonexistent Mic", preroll_seconds=0.0)
    assert rec.fell_back_to_default is True
    rec.start()
    assert fake_sd.streams[-1].device is None       # falls back to default index
    rec.stop()


def test_close_releases_stream_and_clears_preroll(fake_sd):
    rec = AudioRecorder(device=None, preroll_seconds=0.5)
    rec.arm()
    fake_sd.streams[0].feed(4000)
    rec.close()
    assert fake_sd.streams[0].closed is True
    assert rec._preroll_samples == 0
    assert len(rec._preroll) == 0


class FrozenDevices(FakeSd):
    def __init__(self):
        super().__init__(DEVICES)
        self.connected = DEVICES
        self.scans = self.failures = 0
        self.ready = True

    def _terminate(self):
        self.ready = False
        self.scans += 1

    def _initialize(self):
        if self.failures:
            self.failures -= 1
            raise RuntimeError("temporary initialization failure")
        self.ready = True
        self._devices = self.connected

    def query_devices(self):
        assert self.ready
        return super().query_devices()

    def InputStream(self, **kw):
        assert self.ready
        return super().InputStream(**kw)


@pytest.fixture
def frozen(monkeypatch):
    sd = FrozenDevices()
    monkeypatch.setattr(ar, "sd", sd)
    monkeypatch.setattr(device_utils, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(device_utils, "_open_streams", 0)
    monkeypatch.setattr(device_utils, "_next_rescan", 0)
    monkeypatch.setattr(device_utils, "_needs_init", False)
    return sd


@pytest.mark.parametrize("failures", [0, 1])
def test_windows_rescan_finds_late_mic_for_this_recording(frozen, failures):
    rec = AudioRecorder(device="NVIDIA Broadcast")
    frozen.failures = failures
    frozen.connected = DEVICES + [{"name": rec.device_name, "max_input_channels": 1}]
    assert frozen.scans == 0
    rec.start()
    assert frozen.streams[-1].device == len(DEVICES)
    assert not rec.fell_back_to_default
    rec.stop()
    rec.start()
    assert frozen.scans == 1
    rec.stop()


def test_missing_mic_rescans_only_after_cooldown(frozen, monkeypatch):
    monkeypatch.setattr(device_utils, "time", SimpleNamespace(monotonic=lambda: now))
    rec = AudioRecorder(device="Missing")
    for now, expected in [(0, 1), (9, 1), (10, 2)]:
        rec.start()
        assert frozen.streams[-1].device is None
        assert frozen.scans == expected
        rec.stop()


@pytest.mark.parametrize("platform,name", [
    ("darwin", "Missing"), ("linux", "Missing"), ("win32", None), ("win32", "USB Mic"),
])
def test_only_windows_with_a_missing_name_rescans(frozen, platform, name):
    device_utils.sys.platform = platform
    rec = AudioRecorder(device=name)
    rec.start()
    rec.stop()
    assert frozen.scans == 0


@pytest.mark.parametrize("preroll", [0, 0.5])
def test_rescan_waits_until_other_stream_closes(frozen, preroll):
    other = AudioRecorder(preroll_seconds=preroll)
    if preroll:
        other.arm()
    else:
        other.start()
    rec = AudioRecorder(device="Missing")
    rec.start()
    rec.stop()
    assert frozen.scans == 0
    other.close()
    rec.start()
    rec.stop()
    assert frozen.scans == 1


def test_failed_rescan_restores_portaudio_for_default_capture(frozen):
    frozen.failures = 1
    rec = AudioRecorder(device="Missing")
    rec.start()
    assert frozen.scans == 1
    assert frozen.ready and frozen.streams[-1].device is None
    rec.stop()


def test_start_retries_initialization_even_during_rescan_cooldown(frozen):
    rec = AudioRecorder(device="Missing")
    frozen.failures = 2
    with pytest.raises(RuntimeError, match="initialization failure"):
        rec.start()
    rec.start()
    assert frozen.ready and frozen.streams[-1].started
    assert frozen.scans == 1
    rec.stop()


def test_settings_mic_test_blocks_rescan_only_while_listening(frozen, monkeypatch):
    from rekounts.ui.settings_page import SettingsPage

    listening, finish = threading.Event(), threading.Event()
    results = []

    def wait():
        listening.set()
        finish.wait(2)

    def read(stream, frames):
        wait()
        return np.zeros((frames, 1), dtype="float32"), False

    monkeypatch.setitem(sys.modules, "sounddevice", frozen)
    monkeypatch.setattr(FakeStream, "read", read, raising=False)
    frozen.rec = lambda *a, **kw: np.zeros(32000, dtype="float32")
    frozen.wait = wait
    page = SimpleNamespace(test_done=SimpleNamespace(emit=results.append))
    worker = threading.Thread(target=SettingsPage._run_test, args=(page, None), daemon=True)
    worker.start()
    try:
        assert listening.wait(2)
        rec = AudioRecorder(device="Missing")
        rec.start()
        rec.stop()
        assert frozen.scans == 0
    finally:
        finish.set()
        worker.join(2)
    assert not worker.is_alive() and "error" not in results[0].lower()
    rec.start()
    rec.stop()
    assert frozen.scans == 1
