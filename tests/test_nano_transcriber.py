"""The Nano engine's own logic: pieces that overlap, and how they are joined.

No model is needed. The fake below "hears" a script: one word per half second,
and - like the real one - it ends every piece with a full stop and starts every
piece with a capital, whether or not the sentence was over.
"""
import re
import threading

import numpy as np
import pytest

from rekounts import nano_transcriber
from rekounts.incremental import BackgroundTranscription
from rekounts.nano_model import MAX_WINDOW_SAMPLES, SAMPLE_RATE
from rekounts.nano_transcriber import (
    OVERLAP_SAMPLES, NanoTranscriber, Segment, has_long_silence, speech_only,
    stitch,
)
from rekounts.transcriber import TranscriptionCancelled

RATE = SAMPLE_RATE
WORD = RATE // 2


# ------------------------------------------------------------------- stitching
@pytest.mark.parametrize(("left", "right", "joined"), [
    # The false full stop and the false capital both sit outside the middle.
    ("It is weird that you have to.", "That you have to it is more of a game",
     "It is weird that you have to it is more of a game"),
    # A word cut in half at either edge belongs to neither text.
    ("we should formulate a unique way or anoth", "ate a unique way or another way",
     "we should formulate a unique way or another way"),
    # Different punctuation does not hide that the words are the same.
    ("Hey, let's go. It's a fun", "Let's go! It's a fun game.",
     "Hey, let's go. It's a fun game."),
])
def test_overlapping_texts_join_without_a_trace(left, right, joined):
    assert " ".join(stitch(left, right)) == joined


def test_the_join_prefers_a_word_both_passes_wrote_the_same():
    # One pass ended a sentence at "brother", the other did not. Joining right
    # after that word would pair a full stop with a lowercase "that".
    left, right = stitch("two of me and my brother. That was good",
                         "me and my brother, that was good fun")
    assert f"{left} {right}" in (
        "two of me and my brother, that was good fun",
        "two of me and my brother. That was good fun")


def test_a_slow_speaker_leaves_only_a_word_or_two_in_the_overlap():
    assert " ".join(stitch("I went to the.", "To the store.")) == "I went to the store."
    assert " ".join(stitch("I bought a.", "A house.")) == "I bought A house."


@pytest.mark.parametrize(("left", "right"), [
    ("I think we should wait for the report", "Nobody said I think so today at all"),
    ("and then we went home", "the invoice is ready"),
    # Four words in a row, but in the middle of both: a phrase said twice, not
    # the same moment heard twice. Joining there would swallow twelve words.
    ("I think that we should wait for the report before we decide anything",
     "Nobody at the meeting said that we should wait any longer than this"),
    ("", "hello there"), ("hello there", ""),
])
def test_texts_that_do_not_overlap_are_never_joined(left, right):
    # A wrong join would silently swallow the words in between.
    assert stitch(left, right) is None


# --------------------------------------------------------------- the transcriber
class Script:
    """Audio whose sample value says which word is being spoken; 0 is silence.

    The values start at 0.6, already loud enough that the app's volume step
    leaves every one of them as it is.
    """

    def __init__(self, words):
        self.words = words
        numbers = np.arange(1, len(words) + 1, dtype="float32")
        self.audio = np.repeat(0.6 + numbers / 2000, WORD).astype("float32")
        self.calls = []

    def transcribe(self, audio, language=None, *, clean=False, cancelled=None):
        self.calls.append((len(audio), language, clean))
        spoken = [round((v - 0.6) * 2000) for v in dict.fromkeys(audio.tolist()) if v]
        if not spoken:
            return "", 0.99
        text = " ".join(self.words[n - 1] for n in spoken).rstrip(".,")
        return text[:1].upper() + text[1:] + ".", 1e-9


def engine(script, **attrs):
    trans = object.__new__(NanoTranscriber)
    trans.model, trans.language, trans.beam_size = script, "en", 5
    trans.hotwords_provider = None
    trans._lock = threading.Lock()
    for name, value in attrs.items():
        setattr(trans, name, value)
    return trans


@pytest.fixture(autouse=True)
def hear_everything(monkeypatch):
    """Stand-in for the voice detector: whatever is not zero is speech."""
    def heard(audio, vad=None):
        return audio[audio != 0]
    monkeypatch.setattr(nano_transcriber, "speech_only", heard)


def words(n):
    return [f"word{i}" for i in range(1, n + 1)]


def spoken(result):
    return re.findall(r"word\d+", result.lower())


def test_a_short_dictation_is_one_piece():
    script = Script(words(8))
    assert engine(script).transcribe(script.audio) == "Word1 " + " ".join(words(8)[1:]) + "."
    assert len(script.calls) == 1


@pytest.mark.parametrize("seconds", [31, 60, 200])
def test_a_long_dictation_keeps_every_word_once_and_reads_as_one_sentence(seconds):
    script = Script(words(2 * seconds))
    text = engine(script).transcribe(script.audio)
    assert spoken(text) == words(2 * seconds)
    assert text.count(".") == 1 and text.endswith(".")
    assert sum(ch.isupper() for ch in text) == 1
    assert max(n for n, _, _ in script.calls) <= MAX_WINDOW_SAMPLES


def test_a_name_right_after_a_join_does_not_start_a_new_sentence():
    # Every word is capitalized, so whichever one follows a join looks like the
    # start of a sentence. The two halves are one text; no full stop belongs there.
    names = [w.capitalize() for w in words(150)]
    script = Script(names)
    text = engine(script).transcribe(script.audio)
    assert text == " ".join(names) + "."


def test_pieces_without_a_shared_word_are_joined_plainly_and_lose_nothing(caplog):
    script = Script(words(100))
    trans = engine(script)
    heard = script.transcribe

    def disagrees(audio, *args, **kwargs):
        text, p = heard(audio, *args, **kwargs)
        # Whatever carries an overlap comes back as something else entirely.
        return ("Completely different.", p) if len(script.calls) == 2 else (text, p)

    script.transcribe = disagrees
    text = trans.transcribe(script.audio)
    assert spoken(text) == words(100)
    assert "word" not in caplog.text


def test_filler_setting_picks_the_models_own_clean_style():
    script = Script(words(4))
    engine(script, clean_provider=lambda: False).transcribe(script.audio)
    engine(script, clean_provider=lambda: True).transcribe(script.audio)
    engine(script).transcribe(script.audio)
    assert [clean for _, _, clean in script.calls] == [False, True, True]


def test_the_dictionary_is_never_offered_as_a_prompt():
    # The model has no such input, and an unused prompt must not make a
    # dictionary edit look like a changed setting in the middle of a recording.
    trans = engine(Script(words(1)), hotwords_provider=lambda: ["Rekounts"])
    assert trans.decode_options().hotwords is None


def test_silence_is_empty_and_offers_no_text_to_filter():
    script = Script(words(1))
    assert engine(script).transcribe(np.zeros(3 * RATE, dtype="float32")) == ""


def test_cancel_stops_between_pieces():
    script = Script(words(200))
    trans, cancel = engine(script), threading.Event()
    heard = script.transcribe

    def then_cancel(*args, **kwargs):
        cancel.set()
        return heard(*args, **kwargs)

    script.transcribe = then_cancel
    with pytest.raises(TranscriptionCancelled):
        trans.decode_segments(script.audio, trans.decode_options(), cancel)
    assert len(script.calls) == 1


def test_warm_up_survives_a_broken_model(caplog):
    trans = engine(None)
    trans.warm_up()
    assert "warm-up failed" in caplog.text


# ------------------------------------------------------ prepared while recording
class Recorder:
    def __init__(self, audio, step=RATE // 10):
        self.frames = [audio[i:i + step] for i in range(0, len(audio), step)]
        self.available = 0

    def read_frames(self, offset):
        return self.frames[offset:self.available], self.available


def record(script, seconds):
    """Dictate `seconds` of the script with pieces prepared along the way."""
    trans = engine(script)
    audio = script.audio[:int(seconds * RATE)]
    recorder = Recorder(audio)
    session = BackgroundTranscription(recorder, trans, poll_seconds=0.001,
                                      pause_finder=lambda a: pytest.fail("needs no pause"))
    decoded = threading.Event()
    original = trans.decode_segments

    def announce(*args, **kwargs):
        try:
            return original(*args, **kwargs)
        finally:
            decoded.set()

    trans.decode_segments = announce
    session.start()
    while recorder.available < len(recorder.frames):
        # Twenty seconds at a time, waiting for each piece like real time would.
        decoded.clear()
        recorder.available = min(len(recorder.frames), recorder.available + 200)
        if recorder.available % 200 == 0:
            assert decoded.wait(5)
    return session, audio


@pytest.mark.parametrize("seconds", [12, 20, 27, 47.3, 90])
def test_continuous_speech_is_prepared_without_waiting_for_a_pause(seconds):
    script = Script(words(200))
    session, audio = record(script, seconds)
    result = session.finish(audio)
    assert spoken(result) == words(int(np.ceil(seconds * 2)))
    assert result.count(".") == 1
    # At most the last twenty seconds, plus the overlap, were left for the end.
    assert len(audio) - session.completed_samples < 20 * RATE
    assert script.calls[-1][0] <= 20 * RATE + OVERLAP_SAMPLES


def test_speech_after_a_silent_first_piece_keeps_its_first_word():
    # Nothing was written yet, but the word at the boundary may have started.
    script = Script(words(60))
    script.audio[:19 * RATE] = 0
    session, audio = record(script, 30)
    assert spoken(session.finish(audio)) == words(60)[38:]


def test_a_pause_at_the_boundary_costs_no_second_decode():
    # Four silent seconds hold no words to repeat, so there is nothing to match
    # and nothing to decode twice while someone waits for their text.
    script = Script(words(60))
    script.audio[15 * RATE:20 * RATE] = 0
    session, audio = record(script, 30)
    assert spoken(session.finish(audio)) == words(30) + words(60)[40:]
    assert len(script.calls) == 2


def test_cancelled_recording_leaves_nothing_behind():
    script = Script(words(100))
    session, audio = record(script, 30)
    session.cancel()
    session.join()
    assert session.segments == [] and session.completed_samples == 0
    assert session.finish(audio) == ""


# ------------------------------------------------------------------ silence
def talk(*parts):
    """Noise at the given volumes, as (seconds, volume) pairs."""
    rng = np.random.default_rng(0)
    return np.concatenate([
        (rng.standard_normal(int(s * RATE)) * volume).astype("float32")
        for s, volume in parts])


def test_a_long_silence_is_shortened():
    audio = talk((3, .2), (4, .005), (3, .2))
    spans = [{"start": 0, "end": 3 * RATE}, {"start": 7 * RATE, "end": 10 * RATE}]
    heard = speech_only(audio, vad=lambda a, **k: spans)
    np.testing.assert_array_equal(
        heard, np.concatenate((audio[:3 * RATE], audio[7 * RATE:])))
    assert len(speech_only(audio, vad=lambda a, **k: [])) == 0


@pytest.mark.parametrize(("audio", "expected"), [
    (talk((3, .2), (4, .005), (3, .2)), True),
    (talk((3, .2), (4, 0)), True),
    (talk((8, .2)), False),                         # no pause at all
    (talk((3, .2), (.6, .005), (3, .2)), False),    # an ordinary short pause
    (talk((3, .2), (2, .08), (3, .2)), False),      # a quieter voice, not silence
    (talk((.5, .2)), False),
    (np.zeros(5 * RATE, "float32"), False),         # the model handles this one
    (np.zeros(0, "float32"), False),
])
def test_the_slow_detector_is_only_asked_when_there_may_be_a_silence(audio, expected):
    assert has_long_silence(audio) is expected


def test_a_segment_that_continues_never_gets_a_full_stop_before_it():
    trans = engine(None, filter_hallucinations=True)
    options = trans.decode_options()
    text = trans.finalize_segments(
        [Segment("so we met", 1e-9), Segment("Maria in Manila.", 1e-9, continues=True)],
        options)
    assert text == "so we met Maria in Manila."
    assert text.no_speech_prob == 1e-9
