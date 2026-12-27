"""Dictation on the Nano model: the same contract as Transcriber, faster model.

Everything around the model is shared with the Whisper engine: live settings,
the lock, the phantom filter. What differs is that this model takes half a
minute at a time, so a longer recording is decoded in pieces.

Pieces overlap. Cut a sentence in two and the model closes the first half with a
full stop and opens the second with a capital: "You have to. It's more of a
game." So every piece starts a few seconds before the previous one ended, and
the two texts are joined in the middle of the words they agree on. Each half of
the seam was then written by a pass that heard what came before and after it,
and a piece can end anywhere - no pause needed, not even between two words.
"""
import logging
import re
from dataclasses import dataclass, replace
from difflib import SequenceMatcher

import numpy as np

from rekounts.nano_model import MAX_WINDOW_SAMPLES, SAMPLE_RATE, NanoModel
from rekounts.transcriber import DecodeOptions, Transcriber, TranscriptionCancelled

log = logging.getLogger(__name__)

OVERLAP_SAMPLES = 4 * SAMPLE_RATE
# How much new speech to collect before preparing it during a recording. Longer
# pieces read slightly better, shorter ones leave less to do at the end; at 20 s
# the text is as good as uncut and the last piece takes well under a second.
PIECE_SAMPLES = 20 * SAMPLE_RATE
# More words than anyone says in the overlap, so the shared run is always inside.
_SEAM_WORDS = 28
# What makes a shared run of words proof that two texts overlap there. Over 109
# real seams it was never shorter than 3 words and sat at the very edges. Of 2725
# pairs of pieces that do NOT belong together, these limits accept one; accepting
# any 2 shared words took 294, and each of those would have swallowed words.
_MIN_SHARED = 3
_MAX_STRAY = 3

# Silence longer than this is shortened to twice the padding. Measured on real
# speech: a 4 s gap changed about twice as many words as a half-second one.
_LONG_SILENCE_MS = 1000
_PADDING_MS = 400
# A second this much quieter than the speech around it may be a silence.
_QUIET_SHARE = 0.25


@dataclass(frozen=True)
class Segment:
    text: str
    no_speech_prob: float | None = None
    # The text carries straight on from the segment before it: no full stop
    # belongs between them, whatever the next word starts with.
    continues: bool = False


def has_long_silence(audio):
    """A cheap look at the volume, to decide whether the real detector is worth
    asking: it takes as long as a quarter of the transcription, and most
    dictations have no long silence to find."""
    frame = SAMPLE_RATE // 10
    count, stretch = len(audio) // frame, _LONG_SILENCE_MS // 100
    if count <= stretch:
        return False
    level = np.sqrt(np.mean(np.square(
        audio[:count * frame].reshape(count, frame)), axis=1))
    loudest_nearby = np.lib.stride_tricks.sliding_window_view(level, stretch).max(axis=1)
    return bool(loudest_nearby.min() < _QUIET_SHARE * np.percentile(level, 90))


def speech_only(audio, vad=None):
    """The audio with its long silences shortened; empty when nobody speaks."""
    if vad is None:
        from faster_whisper.vad import get_speech_timestamps as vad
    spans = vad(audio, threshold=0.3, min_silence_duration_ms=_LONG_SILENCE_MS,
                speech_pad_ms=_PADDING_MS)
    return np.concatenate([audio[:0], *(audio[s["start"]:s["end"]] for s in spans)])


def stitch(left, right):
    """Join two texts whose audio overlaps. Returns (left, right) with the
    repeated words taken out, or None when they share no run of words."""
    before, after = left.split(), right.split()
    offset = max(0, len(before) - _SEAM_WORDS)

    def key(words):
        return [re.sub(r"\W", "", w).lower() for w in words]

    run = SequenceMatcher(None, key(before[offset:]), key(after[:_SEAM_WORDS]),
                          autojunk=False).find_longest_match()
    # Words outside the run at the seam: misheard because the audio was cut there.
    stray = len(before) - offset - run.a - run.size + run.b
    # Someone who talks slowly leaves a word or two in the overlap. That still
    # counts when nothing else is there: the last words of one text are exactly
    # the first words of the other.
    if not run.size or (stray and (run.size < _MIN_SHARED
                                   or stray > run.size + _MAX_STRAY)):
        return None
    # The left text ends abruptly and the right one starts abruptly, so join near
    # the middle of the run. Best after a word both wrote identically: if they
    # disagree on "brother." or "brother,", the next word's capital is wrong.
    left_run = before[offset + run.a:offset + run.a + run.size]
    right_run = after[run.b:run.b + run.size]
    keep = min(range(1, run.size) or [0],
               key=lambda k: (k and left_run[k - 1] != right_run[k - 1],
                              abs(k - run.size / 2)))
    return (" ".join(before[:offset + run.a + keep]),
            " ".join(after[run.b + keep:]))


class NanoTranscriber(Transcriber):
    # Callable -> bool: the "Remove filler words" setting. This model can leave
    # hesitations out while it writes, which reads better than cutting them out
    # of the finished sentence.
    clean_provider = None
    overlap_samples = OVERLAP_SAMPLES
    piece_samples = PIECE_SAMPLES

    def _load(self, model_name, device):
        self.model = NanoModel(model_name)
        self.device = "cpu"

    def decode_options(self):
        # No glossary: this model has no such input. The dictionary still
        # corrects the finished text (see TextCleaner).
        return DecodeOptions(
            self._current_language(), self._current_beam_size(), None,
            clean=bool(self._from_provider(self.clean_provider, True, "clean")))

    def decode_segments(self, audio, options, cancel=None, *, previous=None,
                        lead=0):
        """Decode `audio`, in overlapping pieces when it is long.

        The first `lead` samples repeat the end of `previous`, a segment decoded
        earlier. It is returned first, shortened to where the new text takes over.
        """
        cancelled = cancel.is_set if cancel is not None else (lambda: False)

        def write(speech):
            text, no_speech = self.model.transcribe(
                speech, options.language, clean=options.clean, cancelled=cancelled)
            if cancelled():
                raise TranscriptionCancelled()
            return text, no_speech

        with self._lock:
            if cancelled():
                raise TranscriptionCancelled()
            segments = [previous] if previous is not None else []
            before, speech = audio[:lead], audio[lead:]
            if has_long_silence(audio):
                # Nobody speaking in the overlap means nothing repeats.
                before = speech_only(before)
                # Nobody speaking at all? The model is the better judge of a very
                # quiet voice, and it writes nothing for plain noise.
                heard = speech_only(speech)
                speech = heard if len(heard) else speech
            step = MAX_WINDOW_SAMPLES - OVERLAP_SAMPLES
            for start in range(0, len(speech), step):
                piece = speech[start:start + step]
                text, no_speech = write(np.concatenate((before, piece)))
                if segments and len(before) and text:
                    seam = stitch(segments[-1].text, text)
                    if seam is not None:
                        segments[-1] = replace(segments[-1], text=seam[0])
                        segments.append(Segment(seam[1], no_speech, continues=True))
                        text = ""
                    else:
                        # Nothing in common, so nothing says which words are
                        # repeated. Decode the new audio on its own.
                        log.info("pieces share no words; joining them plainly")
                        text, no_speech = write(piece)
                if text:
                    segments.append(Segment(text, no_speech))
                before = piece[-OVERLAP_SAMPLES:]
        return segments

    def finalize_segments(self, segments, options):
        """Put the pieces of one unbroken text back together, then finish it the
        way every engine does."""
        whole = []
        for segment in segments:
            if segment.continues and whole:
                probs = [p for p in (whole[-1].no_speech_prob, segment.no_speech_prob)
                         if p is not None]
                whole[-1] = Segment(f"{whole[-1].text} {segment.text}".strip(),
                                    min(probs, default=None), whole[-1].continues)
            else:
                whole.append(segment)
        return super().finalize_segments(whole, options)

    def warm_up(self) -> None:
        """Silence through the detector and both halves of the model, so the
        first real dictation is as fast as the rest."""
        try:
            with self._lock:
                second = np.zeros(SAMPLE_RATE, dtype="float32")
                speech_only(second)
                self.model.transcribe(second)
        except Exception as e:
            log.warning("warm-up failed (non-fatal): %s", e)
