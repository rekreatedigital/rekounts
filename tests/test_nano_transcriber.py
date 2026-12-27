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
        spoken = [round((v - 0.6) * 2000) for v in dict.fromkeys(audio.tolist()) if v > 0]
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


@pytest.mark.parametrize("bad_sample", [np.nan, np.inf, -np.inf])
def test_one_invalid_sample_does_not_poison_the_whole_window(bad_sample):
    from rekounts.nano_model import log_mel, mel_filterbank

    audio = np.linspace(-0.4, 0.4, RATE, dtype="float32")
    audio[5000] = bad_sample
    features, _ = log_mel(audio, mel_filterbank(), np.hanning(512))
    assert np.isfinite(features).all()
    assert np.any(features)
    assert not np.isfinite(audio[5000])  # recorder owns this buffer


@pytest.mark.parametrize(("left", "right"), [
    ("start one two three apples pears peaches", "one two three oranges and figs"),
    ("say it again now", "fetch all the boxes say it again now please"),
    ("send the report on Friday", "send the report"),
])
def test_shared_words_do_not_justify_discarding_an_unrelated_list(left, right):
    assert stitch(left, right) is None


@pytest.mark.parametrize(("left", "right"), [
    ("first —", "... second"),
    ("first — — ... lost", "… ! ? next"),
    ("start — wait ... end", "- wait ! stop"),
])
def test_punctuation_is_not_evidence_of_overlap(left, right):
    assert stitch(left, right) is None


@pytest.mark.parametrize(("left", "right"), [
    ("price 1.5", "15 total"),
    ("balance -3", "3 more"),
    ("at 1:20", "120 seconds"),
    ("order 1,200", "1.200 units"),
])
def test_distinct_numbers_cannot_anchor_a_join(left, right):
    assert stitch(left, right) is None


def test_numeric_punctuation_at_sentence_end_still_matches():
    assert stitch("room FC3.", "fc3 again") == ("room", "fc3 again")


@pytest.mark.parametrize("position", ["start", "middle", "end"])
def test_detector_missed_a_quiet_phrase_in_a_pause(position):
    # Beside loud speech the detector marks only that. Asked about the pause
    # alone it hears the soft phrase too, once somebody turns it up.
    gap = talk((2, .0001), (1.4, .002), (2, .0001))
    left = talk((2, .1)) if position != "start" else np.array([], dtype="float32")
    right = talk((2, .1)) if position != "end" else np.array([], dtype="float32")
    spans = []
    if len(left):
        spans.append({"start": 0, "end": len(left)})
    if len(right):
        spans.append({"start": len(left) + len(gap), "end": len(left) + len(gap) + len(right)})
    audio = np.concatenate((left, gap, right))
    phrase = {"start": 2 * RATE, "end": int(3.4 * RATE)}

    def vad(sound, **_):
        if len(sound) == len(audio):
            return spans
        assert len(sound) == len(gap) and np.abs(sound).max() > .05
        return [phrase]

    kept = speech_only(audio, vad=vad)
    np.testing.assert_array_equal(kept, np.concatenate(
        (left, gap[phrase["start"]:phrase["end"]], right)))


def test_a_mouse_click_in_a_pause_does_not_bring_the_silence_back():
    gap = talk((2, .0001), (.1, .002), (2, .0001))
    speech = talk((2, .1))
    audio = np.concatenate((speech, gap, speech))
    spans = [{"start": 0, "end": len(speech)},
             {"start": len(speech) + len(gap), "end": len(audio)}]
    kept = speech_only(audio, vad=lambda a, **_: spans if len(a) == len(audio) else [])
    np.testing.assert_array_equal(kept, np.concatenate((speech, speech)))


@pytest.mark.parametrize("click", [0, -1])
@pytest.mark.parametrize("alone", [True, False])
def test_a_click_cannot_hide_a_soft_phrase_beside_it(click, alone):
    # The click is a thousand times louder than the voice. If it decided how far
    # the sound is turned up, the voice would stay too soft for the detector.
    # `alone` is the everyday case: a hotkey that clicks, and a short answer.
    soft = talk((.6, .00001), (1, .001), (.6, .00001))
    soft[click] = 1
    loud = talk((2, .1))[:0 if alone else None]
    audio = np.concatenate((loud, soft, loud))

    def detect(sound, **_):
        if len(sound) > len(soft):
            return [{"start": 0, "end": len(loud)},
                    {"start": len(loud) + len(soft), "end": len(sound)}]
        if np.std(sound[RATE:int(1.5 * RATE)]) < .02:
            return []
        return [{"start": 0, "end": len(sound)}]

    np.testing.assert_array_equal(speech_only(audio, vad=detect), audio)


def test_ignoring_a_click_does_not_ignore_a_short_answer_in_a_long_pause():
    # A share of a 20 second pause would be longer than the whole answer.
    loud = talk((2, .1))
    gap = talk((10, 0), (.15, .001), (9.85, 0))
    gap[0] = 1
    answer = {"start": 10 * RATE, "end": 10 * RATE + 2400}

    def detect(sound, **_):
        if len(sound) > len(gap):
            return [{"start": 0, "end": len(loud)},
                    {"start": len(loud) + len(gap), "end": len(sound)}]
        return [answer] if np.std(sound[answer["start"]:answer["end"]]) > .01 else []

    kept = speech_only(np.concatenate((loud, gap, loud)), vad=detect)
    assert len(kept) == 2 * len(loud) + 2400


def test_an_even_pause_is_not_checked_twice():
    speech = talk((2, .1))
    audio = np.concatenate((speech, talk((4, .0001)), speech))
    looks = []

    def vad(sound, **_):
        looks.append(len(sound))
        return [{"start": 0, "end": len(speech)},
                {"start": len(audio) - len(speech), "end": len(audio)}]

    speech_only(audio, vad=vad)
    assert looks == [len(audio)]


@pytest.mark.parametrize("previous", [None, Segment("")])
@pytest.mark.parametrize("missed", [False, True])
def test_no_previous_text_keeps_speech_starting_in_the_lead(monkeypatch, previous, missed):
    script = Script(words(12))
    lead = OVERLAP_SAMPLES
    script.audio[:lead - WORD] = 0
    if missed:
        monkeypatch.setattr(nano_transcriber, "speech_only", lambda a: a[:0])
    trans = engine(script)
    opts = trans.decode_options()
    segments = trans.decode_segments(script.audio, opts, previous=previous, lead=lead)
    assert spoken(trans.finalize_segments(segments, opts)) == words(12)[7:]
    assert len(script.calls) == 1


def test_recover_a_word_from_the_lead_after_an_empty_middle_piece():
    script = Script(words(120))
    original = script.transcribe

    def missing(*args, **kwargs):
        result = original(*args, **kwargs)
        return ("", .99) if len(script.calls) == 2 else result

    script.transcribe = missing
    result = engine(script).transcribe(script.audio)
    assert spoken(result) == words(60) + words(120)[104:]


@pytest.mark.parametrize("seconds", [0, 7, 23])
def test_finish_uses_only_the_final_shorter_recording(seconds):
    script = Script(words(80))
    session, audio = record(script, 40)
    assert spoken(session.finish(audio[:seconds * RATE])) == words(seconds * 2)
    assert session.completed_samples == 0


def test_recorder_rewind_invalidates_prepared_text_even_after_regrowth():
    script = Script(words(100))
    # First return 20 seconds, then rewind to zero before the new 30 s clip.
    rewound = threading.Event()

    def read_frames(offset):
        if not offset and not rewound.is_set():
            return [script.audio[:20 * RATE]], 1
        rewound.set()
        return [], 0

    recorder = Recorder(script.audio)
    recorder.read_frames = read_frames
    session = BackgroundTranscription(recorder, engine(script), poll_seconds=.001)
    session.start()
    assert rewound.wait(3)
    session._thread.join(timeout=2)
    assert spoken(session.finish(script.audio[20 * RATE:])) == words(100)[40:]


def test_unused_whisper_beam_change_does_not_redo_a_long_nano_recording():
    script = Script(words(120))
    session, audio = record(script, 47)
    session.transcriber.beam_size_provider = lambda: 1
    assert spoken(session.finish(audio)) == words(94)
    assert session.completed_samples == 40 * RATE
    assert script.calls[-1][0] == 11 * RATE


@pytest.mark.parametrize("change", ["language", "clean", "failure"])
def test_nano_replays_the_entire_clip_when_preparation_is_invalid(change):
    script = Script(words(120))
    original = script.transcribe

    def fail_second_piece(*args, **kwargs):
        if len(script.calls) == 1:
            script.calls.append(None)
            raise RuntimeError("inference failed")
        return original(*args, **kwargs)

    if change == "failure":
        script.transcribe = fail_second_piece
    session, audio = record(script, 47)
    session.stop()
    session.join()
    if change == "clean":
        session.transcriber.clean_provider = lambda: False
    if change == "language":
        session.transcriber.language_provider = lambda: "es"
    assert spoken(session.finish(audio)) == words(94)
    assert session.completed_samples == 0
    assert script.calls[2:] == [(s * RATE, "es" if change == "language" else "en",
                                 change != "clean") for s in (30, 21)]


def test_detector_error_does_not_cost_the_recording_or_log_its_contents(monkeypatch, caplog):
    script = Script(words(60))
    script.audio[6 * RATE:9 * RATE] = 0

    def unavailable(audio):
        raise RuntimeError("sensitive debug details")

    monkeypatch.setattr(nano_transcriber, "speech_only", unavailable)
    assert spoken(engine(script).transcribe(script.audio)) == words(12) + words(60)[18:]
    assert "sensitive debug details" not in caplog.text


@pytest.mark.parametrize("samples", [26 * RATE + 1, 30 * RATE, 56 * RATE])
def test_use_the_first_window_before_introducing_a_seam(samples):
    script = Script(words(112))
    result = engine(script).transcribe(script.audio[:samples])
    assert spoken(result) == words(int(np.ceil(samples / WORD)))
    assert len(script.calls) == (1 if samples <= MAX_WINDOW_SAMPLES else 2)
    assert all(n <= MAX_WINDOW_SAMPLES for n, _, _ in script.calls)


def test_no_word_can_be_shared_across_digital_silence():
    # Very sparse audio bypasses VAD because its 90th percentile is zero.
    script = Script(["again"] * 80)
    script.audio[:] = 0
    script.audio[25 * RATE:25 * RATE + WORD] = .6005
    script.audio[31 * RATE:31 * RATE + WORD] = .601
    assert not has_long_silence(script.audio)
    assert engine(script).transcribe(script.audio) == "Again. Again."


@pytest.mark.parametrize(("left", "right", "joined"), [
    ("I spoke to my brother. Then", "Brother, then I left.",
     "I spoke to my brother, then I left."),
    ("I asked my sister, she", "Sister. She replied.",
     "I asked my sister. She replied."),
])
def test_short_seam_keeps_punctuation_with_the_following_capital(left, right, joined):
    assert " ".join(stitch(left, right)) == joined


@pytest.mark.parametrize(("left", "right"), [
    ("start one two three on", "one two three done"),
    ("start one two three", "hree one two three done"),
    ("please send the report sen", "send the report again"),
])
def test_cut_off_repeat_at_the_boundary_is_ambiguous(left, right):
    assert stitch(left, right) is None


@pytest.mark.parametrize("shift", [1, 5 * RATE])
def test_head_trim_can_shift_a_prepared_prefix_even_if_it_still_fits(shift):
    script = Script(words(60))
    session, audio = record(script, 30)
    trimmed = audio[shift:]
    assert spoken(session.finish(trimmed)) == words(60)[shift // WORD:]
    assert session.completed_samples == 0


def test_clean_cut_inside_a_repeated_sentence_preserves_its_tail():
    # Public clip 24 played three times, cut after the seventh "ahead".
    # Decoding just the remaining audio gives "Edgar, Edgar" instead.
    phrase = "Oh, go ahead, go ahead, go ahead. "
    left = "Start. " + phrase * 2 + "Oh, go ahead."
    right = phrase * 3 + "Done."
    seam = stitch(left, right)
    assert seam is not None
    assert " ".join(seam).count("ahead") == 9


def test_one_broken_sample_does_not_throw_the_prepared_text_away():
    script = Script(words(60))
    script.audio[18 * RATE] = np.nan
    session, audio = record(script, 30)
    assert spoken(session.finish(audio)) == words(60)
    assert session.completed_samples == 20 * RATE


# --------------------------------------------------- words for what nobody said
class EmptyRoom(Script):
    """Like the real model, it writes a word for silence. `doubt` is the chance
    it gave to "nobody spoke" while doing so."""

    def __init__(self, doubt):
        super().__init__(words(8))
        self.doubt = doubt

    def transcribe(self, audio, language=None, **options):
        text, _ = super().transcribe(audio, language, **options)
        return text or "Okay.", self.doubt


def test_a_word_invented_for_an_empty_room_is_dropped():
    assert engine(EmptyRoom(.0001)).transcribe(np.zeros(3 * RATE, dtype="float32")) == ""


def test_the_detector_alone_cannot_take_a_word_away(monkeypatch):
    # A voice too soft for the detector: the model was sure, so its word stays,
    # and a dictation like any other never waits for the detector.
    def never(audio, vad=None):
        raise AssertionError("the detector was asked")
    monkeypatch.setattr(nano_transcriber, "speech_only", never)
    monkeypatch.setattr(nano_transcriber, "_nobody_speaks", never)
    room = np.zeros(3 * RATE, dtype="float32")
    assert engine(EmptyRoom(1e-5)).transcribe(room) == "Okay."


def test_the_models_doubt_alone_cannot_take_a_word_away():
    script = EmptyRoom(.0001)
    assert engine(script).transcribe(script.audio[:2 * WORD]) == "Word1 word2."


def test_a_failing_detector_never_costs_a_word(monkeypatch):
    def broken(audio, vad=None):
        raise RuntimeError("no detector")
    monkeypatch.setattr(nano_transcriber, "speech_only", broken)
    script = EmptyRoom(.0001)
    assert engine(script).transcribe(script.audio[:2 * WORD]) == "Word1 word2."


def test_silence_after_speech_is_judged_without_the_speech_before_it():
    # With four seconds of speech in front the model would be sure of itself.
    script = EmptyRoom(.0001)
    trans = engine(script)
    audio = np.concatenate((script.audio, np.zeros(6 * RATE, dtype="float32")))
    options = trans.decode_options()
    segments = trans.decode_segments(
        audio, options, previous=Segment("Word1 to word8."), lead=OVERLAP_SAMPLES)
    assert [n for n, _, _ in script.calls] == [6 * RATE]
    assert trans.finalize_segments(segments, options) == "Word1 to word8."


def test_phantom_filter_off_preserves_nano_output():
    trans = engine(EmptyRoom(.0001), filter_provider=lambda: False)
    assert trans.transcribe(np.zeros(RATE, dtype="float32")) == "Okay."


def test_turning_off_the_filter_recovers_already_prepared_nano_output():
    script = EmptyRoom(.0001)
    script.audio = np.zeros(20 * RATE, dtype="float32")
    session, audio = record(script, 20)
    session.stop()
    session.join()
    session.transcriber.filter_provider = lambda: False
    assert session.finish(audio) == "Okay."


@pytest.mark.parametrize("bad", [np.nan, np.inf, -np.inf])
def test_detector_gets_finite_audio_even_when_one_mic_sample_is_bad(monkeypatch, bad):
    audio = np.zeros(RATE, dtype="float32")
    audio[0], audio[1000] = -1, bad
    monkeypatch.setattr(nano_transcriber, "speech_only",
                        lambda a: a if np.isfinite(a).all() else a[:0])
    assert engine(EmptyRoom(.0001)).transcribe(audio) == "Okay."
    assert not np.isfinite(audio[1000])


def test_a_loud_overlap_cannot_hide_a_soft_answer_after_a_long_pause():
    class LoudestWins:
        def transcribe(self, audio, *args, **kwargs):
            return ("Time it." if audio.max() > .1 else "Yes."), 1e-8

    trans = engine(LoudestWins())
    audio = talk((4, .2), (10, 0), (.4, .001), (9.6, 0))
    options = trans.decode_options()
    segments = trans.decode_segments(
        audio, options, previous=Segment("Time it."), lead=OVERLAP_SAMPLES)
    assert trans.finalize_segments(segments, options) == "Time it. Yes."


def test_an_answer_as_loud_as_before_keeps_its_overlap():
    # Only the overlap tells the model what a word cut in half used to be.
    heard = []

    class Records:
        def transcribe(self, audio, *args, **kwargs):
            heard.append(len(audio))
            return "Time it. Yes.", 1e-8

    trans = engine(Records())
    audio = talk((4, .2), (10, 0), (.4, .1), (9.6, 0))
    trans.decode_segments(audio, trans.decode_options(),
                          previous=Segment("Time it."), lead=OVERLAP_SAMPLES)
    assert heard[0] > OVERLAP_SAMPLES
