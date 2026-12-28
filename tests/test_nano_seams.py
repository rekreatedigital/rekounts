"""Reproducible seam stress test. Run directly to print the rates per script."""
from collections import Counter
import random

from rekounts.nano_transcriber import stitch


def simulate(pattern, trials=1000):
    rng = random.Random(143)
    stats = Counter()
    for _ in range(trials):
        size = rng.randint(18, 50)
        end = rng.randint(10, size - 4)
        overlap = rng.randint(1, min(end, 12))
        start = end - overlap
        offset = rng.randrange(len(pattern) or 1)
        words = [f"word{i}x" for i in range(size)]
        if pattern:
            # A finite repetition surrounded by unique context.
            length = min(size, max(4, 2 * len(pattern)))
            lo = max(0, min(size - length, end - rng.randint(1, length)))
            words[lo:lo + length] = [pattern[(i + offset) % len(pattern)]
                                     for i in range(length)]
        cut_left, cut_right = rng.random() < .5, rng.random() < .5

        def hear(lo, hi, head=False, tail=False):
            # Each token retains its position in the script, even if misheard.
            tokens = [(i, word if rng.random() > .06 else "oops")
                      for i, word in enumerate(words[lo:hi], lo)]
            if head:
                tokens[0] = (lo, tokens[0][1][1:])
            if tail:
                tokens[-1] = (hi - 1, tokens[-1][1][:-1])
            return " ".join(w for _, w in tokens)

        left = hear(0, end, tail=cut_left)
        right = hear(start, size, head=cut_right)
        plain = hear(end - cut_left, size, head=cut_left)
        seam = stitch(left, right)
        if seam is None:
            # The engine re-decodes from end without overlap. Model the
            # boundary word being heard in both halves when cut mid-word.
            stats["fallback"] += 1
            first = size - len(plain.split())
            last = end
        else:
            last = len(seam[0].split())
            first = size - len(seam[1].split())
        stats["lost"] += max(0, first - last)
        stats["extra"] += max(0, last - first)
        stats["loss_seams"] += first > last
        stats["dup_seams"] += first < last
        stats["dup_joins"] += seam is not None and first < last
        stats["words"] += size
    return stats


PATTERNS = [(), ("no",), ("very",), ("one", "two", "three"),
            ("send", "the", "report", "to", "me", "today.")]


def test_repeated_words_do_not_decide_an_ambiguous_join():
    assert stitch("start no no no no", "no no no stop") is None
    assert stitch("very very very", "very very good") is None
    assert stitch("one two three one two three", "one two three done") is None
    assert stitch("send the report now", "send the report now send the report now done") \
        == ("send the", "report now send the report now done")


def test_a_sentence_started_again_at_the_cut_is_not_taken_for_the_first_time():
    # The five matching words are the FIRST "send the report to me". The overlap
    # is only the "send the" after it, so joining here would lose a sentence.
    assert stitch("okay then send the report to me send the",
                  "send the report to me today please") is None


def test_how_often_a_word_was_repeated_is_never_guessed():
    # Both edges fit, but so they would after "no no no" and "no no no no".
    assert stitch("start no no", "no no stop") is None


def test_a_repetition_that_stops_midway_still_shows_where_it_goes_on():
    assert stitch("let us go ahead go ahead go", "go ahead go ahead go home") \
        is not None


def test_repeated_words_stress():
    for pattern in PATTERNS:
        counts = simulate(pattern)
        # Occurrences, not spellings. Count even two fragments of one
        # boundary word as a duplicate on the plain-decode path.
        assert counts["lost"] < counts["words"] * .01, (pattern, counts)
        assert counts["extra"] < counts["words"] * .01, (pattern, counts)


if __name__ == "__main__":
    for pattern in PATTERNS:
        print(pattern, simulate(pattern))
