# Fewer typos, no more waiting: what was wrong, what changed, what is left

*Written 2026-12-27 by the conductor session, with GPT Astra 6.3 reviewing the
code. Everything under "What changed" is built and tested on two branches.
Nothing has been released, and no model file has been uploaded.*

## The short version

- **Part of the typos were the app's own.** The cleanup step broke numbers, times,
  addresses and "..." that the speech model had written correctly. Replayed over
  367 real dictations, 70 contained at least one such mistake; now none do.
- **The rest is the speech model mishearing.** A newer model, Cohere Transcribe
  2.0 Nano, makes about a quarter fewer mistakes than today's Whisper `small` on
  Filipino-accented English, and runs entirely on the user's computer too.
- **The wait after a dictation no longer depends on how long you talked.** 0.4.4
  already prepares text while you speak, but only when you pause. With Nano no
  pause is needed.

## What was measured

### Accuracy

42 minutes, 209 clips, four Filipino speakers of English. Errors per 100 words,
after removing differences that are only style ("3D" / "three D", "gonna" /
"going to", contractions, fillers, stutters).

| Model | Wrong words | Against `small` |
| --- | --- | --- |
| Cohere Nano, verbatim style | 4.3 | −31% (95% interval −39 to −22) |
| Cohere Nano, clean style (what the app uses) | 4.6 | −26% |
| Parakeet TDT 0.6B v3 | 5.0 | −19% |
| Parakeet TDT 0.6B v2 | 5.4 | −13% |
| Whisper large-v3-turbo | 5.7 | −8% |
| Whisper medium | 6.2 | same |
| **Whisper small (0.4.4)** | **6.2** | |
| Distil-Whisper large-v3 | 6.3 | same |
| Whisper small with a dictionary hint | 6.6 | +6% |

Clips: the Filipino and Tagalog speakers of the
[Edinburgh International Accents of English Corpus](https://groups.inf.ed.ac.uk/edacc/)
and a public Nexdata sample of English as spoken in the Philippines. They were
used for measuring only and are not part of this repository.

**What this does not prove.** Four speakers are few, and none of them is you.
Nothing here measures Taglish: the model's own card says it is weaker on mixed
languages. `tools/asr_bench.py --models cohere-nano small` answers both questions
in ten minutes with your own recordings.

### Long dictations

Three talks of 5.5 minutes each, 2431 words, through the app's own background
preparation. "Best case" means every sentence was given to the model separately,
which no live recording can match.

| | Wrong words |
| --- | --- |
| Nano, best case | 5.6% |
| **Nano, prepared in pieces while talking** | **6.0%** |
| Whisper small, best case | 7.7% |

### Waiting after you stop

The whole app, fed at real speaking speed on a Ryzen 7 7800X3D, CPU only. The
speech has few pauses, which is the hard case for 0.4.4.

| Talking time | 0.4.4 with `small` | Nano |
| --- | --- | --- |
| 5 s | 1.48 s | 0.20 s |
| 15 s | 1.88 s | 0.57 s |
| 30 s | 4.24 s | 0.55 s |
| 60 s | 7.04 s | 1.25 s |
| 90 s | 6.61 s | 0.53 s |

A 30 minute dictation (fed faster than real time) left 0.4 s of waiting and used
no more memory at the end than after five minutes. The worst case is stopping
just as a piece is being prepared: about one second.

### When nobody speaks

Of 80 pauses cut out of the same recordings, `small` wrote something for none and
Nano for 4 (54 before the check that a second detector has to agree). In 3 of the
4 the detector does hear a voice.

The check must not cost a real answer. All 36 one-line dictations read by two
synthetic voices ("Thanks!", "Stop.", "Meet me at 3:30 p.m.") arrive with both
models. So do 42 real utterances of about a second, cut out of the recordings and
played softly beside a loud key click, in all six arrangements tried.

## What changed

### Branch `fix/typos-freeze-mic`

The cleanup fixes, a freeze when the hotkey was pressed as a recording ended, a
microphone that appears after the app has started, leftover sound after a cancel,
and a hotkey self-repair that ran hundreds of times a day. Details are in the
[changelog](../../CHANGELOG.md). This branch is useful on its own.

### Branch `feat/faster-accurate-engine`

- `nano_model.py` runs the model on ONNX Runtime, which the app already ships for
  voice detection. No new dependency, no network access.
- `nano_transcriber.py` cuts long audio into pieces that **overlap by four
  seconds** and joins the texts in the middle of the words they share. Without
  the overlap every cut left a false full stop, because the model believes each
  piece is a complete statement. When the evidence for a join is weak or
  ambiguous - too few shared words, or a phrase that was said twice - it decodes
  the new audio on its own instead of guessing, because a wrong join would
  silently swallow words.
- `incremental.py` prepares a piece every 20 seconds, pause or no pause.
- `models.py` knows which engine and which languages a model is for. Nano is used
  for English only; every other choice brings Whisper `small` in by itself.
- The default model is still `small`.

Costs: a 489 MB download, and about 0.8 GB of memory while running (0.5 GB with
`small`).

## Ideas that were tested and dropped

- **Dictionary words as a hint to the new model.** It has a slot for earlier
  context, but filling it made the model skip speech and did not help names.
- **Matching dictionary words by sound.** Taught names were nearly always caught
  already; the leaks are better fixed with one more dictionary line.
- **Bigger Whisper models.** `medium` was no better than `small` on these
  speakers and several times slower.
- **Correcting letter case from the dictionary.** How a word is capitalized turned
  out to say nothing reliable about which word was meant.

## What is left, in order

1. Merge PR #16 (Mac) and PR #17 (0.4.4), then `fix/typos-freeze-mic`, then
   `feat/faster-accurate-engine`.
2. **Before a release that contains Nano:** publish its files with
   `python scripts/publish_models.py cohere-nano`. Until the release
   `models-nano-v1` exists, choosing Nano falls back to the installed model.
3. Release for Windows, including the fixed-name copies `Rekounts-Setup.exe` and
   `Rekounts-windows.zip` that the website button links to.
4. On a real Mac: install, permissions, one long dictation, the same with Nano,
   and a microphone that is plugged in after the app has started. Looking for a
   late microphone again is switched off on macOS until that has been tried.
5. After a week of real use, decide whether Nano becomes the default for English.
