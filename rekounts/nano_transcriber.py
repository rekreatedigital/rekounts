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

A wrong join silently swallows words, a missing one costs at most a stray full
stop. So whenever the evidence is thin or fits two places, there is no join: the
new audio is decoded once more on its own.
"""
import logging
import re
from dataclasses import dataclass, replace
from difflib import SequenceMatcher

import numpy as np

from rekounts.audio_utils import normalize_gain
from rekounts.nano_model import MAX_WINDOW_SAMPLES, SAMPLE_RATE, NanoModel
from rekounts.transcriber import DecodeOptions, Transcriber, TranscriptionCancelled

log = logging.getLogger(__name__)

OVERLAP_SAMPLES = 4 * SAMPLE_RATE
# How much new speech to collect before preparing it during a recording. Longer
# pieces read slightly better, shorter ones leave less to do at the end; at 20 s
# the text is as good as uncut and the last piece takes about half a second.
PIECE_SAMPLES = 20 * SAMPLE_RATE
# More words than anyone says in the overlap, so the shared run is always inside.
_SEAM_WORDS = 28
# What makes a shared run of words proof that two texts overlap there. Over 109
# real seams it was never shorter than 3 words and sat at the very edges. Of 2725
# pairs of pieces that do NOT belong together, these limits accept one; accepting
# any 2 shared words took 294, and each of those would have swallowed words.
_MIN_SHARED = 3
_MAX_STRAY = 3
_PUNCTUATION = ".,!?:;"

# Silence longer than this is shortened to twice the padding. Measured on real
# speech: a 4 s gap changed about twice as many words as a half-second one.
_LONG_SILENCE_MS = 1000
_PADDING_MS = 400
# A second this much quieter than the speech around it may be a silence.
_QUIET_SHARE = 0.25

# Given nothing but room noise this model writes "Okay." or "Thank you." more
# often than not, and it sounds sure of itself. It gives itself away by the chance
# it saw for "nobody spoke": at least this much in 32 of 33 such cases. But 15 of
# 161 real short utterances, spoken softly or beside a loud key click, got there
# too, so the silence detector has to agree before a word is dropped.
_MAYBE_NOBODY = 5e-5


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
    level, stretch = _loudness(audio), _LONG_SILENCE_MS // 100
    if len(level) <= stretch:
        return False
    loudest_nearby = np.lib.stride_tricks.sliding_window_view(level, stretch).max(axis=1)
    return bool(loudest_nearby.min() < _QUIET_SHARE * np.percentile(level, 90))


def speech_only(audio, vad=None):
    """The audio with its long silences shortened; empty when nobody speaks."""
    if vad is None:
        from faster_whisper.vad import get_speech_timestamps as vad

    def heard(sound):
        return vad(sound, threshold=0.3, min_silence_duration_ms=_LONG_SILENCE_MS,
                   speech_pad_ms=_PADDING_MS)

    spans = heard(audio)
    parts, end = [], 0
    for span in [*spans, {"start": len(audio), "end": len(audio)}]:
        gap = audio[end:span["start"]]
        if _holds_a_sound(gap):
            # Beside something loud the detector misses softly spoken words.
            # Asked about the gap alone, turned up, it hears them - and still
            # tells them from a mouse click, which a volume check cannot. The
            # click must not decide how far it is turned up, though: the loudest
            # ten milliseconds do not count.
            tenth = -(SAMPLE_RATE // 100 + 1)
            peak = np.partition(np.abs(gap), tenth)[tenth]
            louder = normalize_gain(np.clip(gap, -peak, peak))
            parts += [gap[s["start"]:s["end"]] for s in heard(louder)]
        parts.append(audio[span["start"]:span["end"]])
        end = span["end"]
    return np.concatenate(parts)


def _nobody_speaks(audio):
    try:
        return not len(speech_only(audio))
    except Exception as e:
        log.warning("silence detection failed (%s); keeping the text", type(e).__name__)
        return False


def _loudness(audio):
    """The volume of every tenth of a second."""
    frame = SAMPLE_RATE // 10
    whole = audio[:len(audio) // frame * frame].reshape(-1, frame)
    return np.sqrt(np.mean(np.square(whole), axis=1))


def _holds_a_sound(gap):
    """Whether anything stands out from this gap's own background."""
    level = _loudness(gap)
    return len(level) > 1 and np.percentile(level, 10) < _QUIET_SHARE * level.max()


def _key(word):
    """What makes two spellings the same word: letters and digits, any case. A
    number keeps its separators ("1.5" is not "15"), and a lone dash or "..."
    equals nothing, not even another one."""
    if any(c.isdigit() for c in word):
        return word.rstrip(_PUNCTUATION).lower()
    return re.sub(r"\W", "", word).lower() or object()


def _find_seam(a, b):
    """Where the end of `a` and the start of `b` are the same moment, as (start
    in a, start in b, words shared). None unless exactly one place fits."""
    run = SequenceMatcher(None, a, b, autojunk=False).find_longest_match()
    shared = a[run.a:run.a + run.size]
    # Words between the run and the cut. A few are normal: the audio was cut off
    # there, so one of the passes misheard them.
    tail, head = a[run.a + run.size:], b[:run.b]
    stray = tail + head
    # Someone who talks slowly leaves a word or two in the overlap. That still
    # counts when nothing else is there: the last words of one text are exactly
    # the first words of the other.
    if not shared or (stray and (run.size < _MIN_SHARED
                                 or len(stray) > run.size + _MAX_STRAY)):
        return None
    # Stray words are dropped, so the other text must have words in their place,
    # and for more than a couple of them at least one that is the same.
    for dropped, instead in ((tail, b[run.b + run.size:]),
                             (head[::-1], a[:run.a][::-1])):
        if len(dropped) > len(instead) or (
                len(dropped) >= _MAX_STRAY
                and not set(dropped) & set(instead[:len(dropped)])):
            return None
    # Said twice? Then the run may have matched the wrong copy: one of its words
    # turns up again beside it, or it is one phrase over and over ("no no no").
    if set(shared) & set(stray) or any(
            run.size % n == 0 and shared[n:] == shared[:-n]
            for n in range(1, run.size // 2 + 1)):
        return None
    # The same when the cut-off word alone could be all that overlaps, as in
    # "one two three on" / "one two three ...".
    cut, first = a[-1], b[0]
    if stray and isinstance(cut, str) and isinstance(first, str) and (
            first.startswith(cut) or cut.endswith(first)):
        return None
    return run.a, run.b, run.size


def stitch(left, right):
    """Join two texts whose audio overlaps. Returns (left, right) with the
    repeated words taken out, or None when it is not certain where they meet."""
    before, after = left.split(), right.split()
    offset = max(0, len(before) - _SEAM_WORDS)
    seam = _find_seam([_key(w) for w in before[offset:]],
                      [_key(w) for w in after[:_SEAM_WORDS]])
    if seam is None:
        return None
    a, b, size = offset + seam[0], seam[1], seam[2]
    # The left text ends abruptly and the right one starts abruptly, so join near
    # the middle of the run, and best after a word both wrote identically.
    keep = min(range(1, size) or [0],
               key=lambda k: (k and before[a + k - 1] != after[b + k - 1],
                              abs(k - size / 2)))
    if keep:
        # Where they disagree ("brother." / "brother,"), the text that supplies
        # the next word also decides how the sentence goes on.
        last, same = before[a + keep - 1], after[b + keep - 1]
        stem = same.rstrip(_PUNCTUATION)
        if last.rstrip(_PUNCTUATION).lower() == stem.lower():
            before[a + keep - 1] = last.rstrip(_PUNCTUATION) + same[len(stem):]
    return " ".join(before[:a + keep]), " ".join(after[b + keep:])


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
        # corrects the finished text (see TextCleaner). No beam either, so
        # changing that setting must not discard what is already prepared.
        return DecodeOptions(
            self._current_language(), 1, None,
            clean=bool(self._from_provider(self.clean_provider, True, "clean")),
            filter_silence=self._filter_enabled())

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
            if (options.filter_silence and text and no_speech >= _MAYBE_NOBODY
                    and _nobody_speaks(speech)):
                log.info("nobody speaks here; dropping what was written for it")
                text = ""
            return text, no_speech

        with self._lock:
            if cancelled():
                raise TranscriptionCancelled()
            # The detector and its gain estimate run before log_mel can
            # neutralize a bad sample from the microphone.
            if not np.isfinite(audio).all():
                audio = np.nan_to_num(audio, posinf=0, neginf=0)
            segments = [previous] if previous is not None else []
            before, speech = self._without_silence(
                audio, lead, repeats=bool(segments and segments[-1].text))
            start = 0
            while start < len(speech):
                piece = speech[start:start + MAX_WINDOW_SAMPLES - len(before)]
                start += len(piece)
                text, no_speech = write(np.concatenate((before, piece)))
                last = segments[-1].text if segments else ""
                seam = None
                # A microphone that mutes itself delivers exact zeros; nothing
                # can have been said twice in those.
                if last and text and before.any():
                    seam = stitch(last, text)
                    if seam is None:
                        log.info("no certain join; decoding the new audio alone")
                        text, no_speech = write(piece)
                if seam is not None:
                    segments[-1] = replace(segments[-1], text=seam[0])
                    segments.append(Segment(seam[1], no_speech, continues=True))
                elif text or last:
                    # An empty piece is recorded too: the next overlap repeats
                    # IT, not the last words that were written before it.
                    segments.append(Segment(text, no_speech))
                before = piece[-OVERLAP_SAMPLES:]
        return segments

    @staticmethod
    def _without_silence(audio, lead, repeats):
        """(overlap, new audio) with the long silences taken out of both."""
        before, speech = audio[:lead], audio[lead:]
        if not has_long_silence(audio):
            return before, speech
        try:
            heard = speech_only(speech)
            if not len(heard):
                # Nobody speaks, or too softly for the detector. The model gets
                # to judge it, without the overlap: speech in there would make
                # it sure of whatever it writes for the silence after it.
                return before[:0] if repeats else before, speech
            if (repeats and len(before) and len(heard) < len(speech)
                    and np.abs(heard).max() < _QUIET_SHARE * np.abs(before).max()):
                # A soft answer after a long pause, right behind loud speech:
                # the model may write only the loud part. That would look like
                # a perfect join and lose the answer.
                return before[:0], heard
            # Nobody speaking in the overlap means nothing repeats. But if its
            # words were never written, all of it is still needed.
            return speech_only(before) if repeats else before, heard
        except Exception as e:
            # Shortening is a refinement. It must never cost the dictation.
            log.warning("silence detection failed (%s); decoding everything",
                        type(e).__name__)
            return before, speech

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
        return super().finalize_segments([s for s in whole if s.text], options)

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
