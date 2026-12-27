"""Cohere Transcribe 2.0 Nano, run on the ONNX Runtime the app already ships.

Whisper is a general model from 2022. This one is built only for transcription,
and on 42 minutes of Filipino-accented English it made about a quarter fewer
mistakes than Whisper small while being several times faster on the same CPU
(docs/plans/2026-12-27-typos-and-speed.md has the numbers and how they were
measured). It knows 14 languages, so Whisper stays for the rest.

No new dependency: faster-whisper already brings NumPy and onnxruntime. The
audio features and the greedy decoding loop below are ported from onnx-asr
(https://github.com/istupakov/onnx-asr), MIT License, Copyright (c) 2025 Ilya
Stupakov; the full notice is in docs/model-license.md. Nothing in this file can
reach the network: it opens three local files that rekounts.models has already
verified by SHA256.
"""

import codecs
import json
import os
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16000
_N_FFT = 512
_WINDOW = 400                    # 25 ms
_HOP = 160                       # 10 ms
_PREEMPHASIS = 0.97
_LOG_GUARD = 2.0 ** -24

ENCODER_FILE = "encoder-model.int8.onnx"
DECODER_FILE = "decoder-model.int8.onnx"
VOCAB_FILE = "vocab.txt"
CONFIG_FILE = "config.json"

# Past about 35 seconds the model may skip speech (its own model card says so),
# so nothing longer is ever handed to it in one piece.
MAX_WINDOW_SAMPLES = 30 * SAMPLE_RATE

# Fast talkers reach about 5 tokens a second. A decoder that produces far more
# than anyone can say is looping, and stopping it beats waiting for 512 tokens.
_TOKENS_PER_SECOND = 12
_SPARE_TOKENS = 24


def mel_filterbank(bands=128, n_fft=_N_FFT, sample_rate=SAMPLE_RATE):
    """The (frequency bin x mel band) matrix NeMo-style models are trained with:
    the Slaney mel scale, each triangle normalized to equal area."""
    linear = 200.0 / 3              # Hz per mel below 1 kHz
    knee = 1000.0 / linear          # above it the scale is logarithmic
    step = np.log(6.4) / 27.0

    def to_mel(hz):
        return hz / linear if hz < 1000.0 else knee + np.log(hz / 1000.0) / step

    mels = np.linspace(0.0, to_mel(sample_rate / 2), bands + 2)
    edges = np.where(mels < knee, linear * mels,
                     1000.0 * np.exp(step * (mels - knee)))
    bins = np.linspace(0.0, sample_rate / 2, 1 + n_fft // 2)
    widths = np.diff(edges)
    ramps = edges[:, None] - bins[None, :]
    rising = -ramps[:-2] / widths[:-1, None]
    falling = ramps[2:] / widths[1:, None]
    weights = np.maximum(0.0, np.minimum(rising, falling))
    weights *= (2.0 / (edges[2:] - edges[:-2]))[:, None]
    return weights.T.astype(np.float32)


def log_mel(audio, filterbank, window):
    """Normalized log-mel features, shape (1, bands, frames), and their length."""
    # One bad sample from a driver would turn every feature into NaN.
    audio = np.nan_to_num(np.asarray(audio, dtype=np.float32), posinf=0, neginf=0)
    frames = len(audio) // _HOP
    # Pre-emphasis, then silence on both sides so frame 0 is centred on sample 0.
    emphasized = audio.copy()
    emphasized[1:] -= np.float32(_PREEMPHASIS) * audio[:-1]
    padded = np.pad(emphasized, _N_FFT // 2)
    strided = np.lib.stride_tricks.sliding_window_view(padded, _N_FFT)[::_HOP]
    power = np.abs(np.fft.rfft(strided * window, _N_FFT)).astype(np.float32) ** 2
    mel = np.log(power @ filterbank + np.float32(_LOG_GUARD))
    # Statistics come from the real frames only; the extra one stays zero.
    spoken = mel[:frames]
    mean = spoken.mean(axis=0, dtype=np.float32)
    spread = np.sqrt(((spoken - mean) ** 2).sum(axis=0, dtype=np.float32)
                     / np.float32(max(1, frames - 1)))
    features = np.zeros_like(mel)
    features[:frames] = (spoken - mean) / (spread + np.float32(1e-5))
    return features.T[None], np.array([frames], dtype=np.int64)


def _physical_threads(limit=4):
    """How many threads to decode with. More than four barely helps (0.93 s
    against 1.18 s for 30 s of speech), and dictation shares the computer with
    whatever is being dictated into."""
    return max(1, min(limit, (os.cpu_count() or 2) // 2))


class NanoModel:
    """The model itself: up to 30 seconds of 16 kHz audio in, text out."""

    def __init__(self, model_dir, threads=None):
        import onnxruntime as ort

        self._ort = ort
        model_dir = Path(model_dir)
        config = json.loads((model_dir / CONFIG_FILE).read_text(encoding="utf-8"))
        self.language_slots = dict(config["language_slots"])
        self._max_tokens = int(config["max_sequence_length"])
        self._filterbank = mel_filterbank(int(config["features_size"]))
        margin = (_N_FFT - _WINDOW) // 2
        self._window = np.pad(np.hanning(_WINDOW), margin)

        tokens = {}
        self._pieces = {}
        with open(model_dir / VOCAB_FILE, encoding="utf-8") as fh:
            for line in fh:
                piece, _, number = line.rstrip("\n").rpartition(" ")
                piece = piece.replace("\u2581", " ")     # SentencePiece's space
                tokens[piece] = int(number)
                if piece.startswith("<0x") and len(piece) == 6:
                    self._pieces[int(number)] = bytes.fromhex(piece[3:5])
                elif not piece.startswith("<|") and piece not in ("<unk>", "<pad>"):
                    self._pieces[int(number)] = piece.encode()
        self._end = tokens["<|endoftext|>"]
        self._any_language = tokens["<|unklang|>"]
        self._prompt = [tokens[t] for t in (
            " ", "<|startofcontext|>", "<|startoftranscript|>", "<|pnc|>")]
        self._verbatim, self._clean = tokens["<|verbatim|>"], tokens["<|clean|>"]

        options = ort.SessionOptions()
        options.intra_op_num_threads = threads or _physical_threads()
        options.inter_op_num_threads = 1
        options.log_severity_level = 3
        # The default arena keeps the scratch space of the longest clip ever
        # decoded: 1.4 GB held by a tray app that is idle nearly all day. Without
        # it the same model rests at 0.7 GB and 30 s of speech costs 0.2 s more.
        options.enable_cpu_mem_arena = False
        providers = ["CPUExecutionProvider"]
        self._encoder = ort.InferenceSession(
            str(model_dir / ENCODER_FILE), options, providers=providers)
        self._decoder = ort.InferenceSession(
            str(model_dir / DECODER_FILE), options, providers=providers)
        cache = next(i for i in self._decoder.get_inputs()
                     if i.name == "decoder_mems").shape
        self._empty_cache = np.empty((cache[0], 1, 0, cache[3]), dtype=np.float32)

    def supports(self, language):
        return language in self.language_slots

    def _prompt_ids(self, language, clean):
        """An unknown language means "work it out", never an error: a dictation
        must not be lost to a setting."""
        return [*self._prompt, self._clean if clean else self._verbatim,
                self.language_slots.get(language, self._any_language)]

    def transcribe(self, audio, language=None, *, clean=False, cancelled=None):
        """Text for one window, and how sure the model is that nobody spoke.

        On silence this model usually ends the text before it begins, so the
        probability of ending right there is its no-speech evidence. It stays
        tiny even when the model invents a word for a noise: compare it with
        _MAYBE_NOBODY in nano_transcriber, not with Whisper's 0.6.

        `clean` leaves out hesitations, half-words and restarts. `cancelled` is
        polled between tokens; when it turns true the result is returned as it
        stands and the caller is expected to drop it.
        """
        if len(audio) < 2 * _HOP:
            return "", None
        value = self._ort.OrtValue.ortvalue_from_numpy
        features, length = log_mel(audio, self._filterbank, self._window)
        embeddings, mask = self._encoder.run_with_ort_values(
            ["encoder_embeddings", "encoder_mask"],
            {"audio_signal": value(features), "length": value(length)})
        ids = np.array([self._prompt_ids(language, clean)], dtype=np.int64)
        cache = value(self._empty_cache)
        budget = min(self._max_tokens - ids.shape[1],
                     _SPARE_TOKENS + _TOKENS_PER_SECOND * len(audio) // SAMPLE_RATE)
        pieces, no_speech = [], None
        for _ in range(budget):
            logits, cache = self._decoder.run_with_ort_values(
                ["logits", "decoder_hidden_states"],
                {"input_ids": value(ids), "encoder_embeddings": embeddings,
                 "encoder_mask": mask, "decoder_mems": cache})
            scores = logits.numpy()[0, -1]
            if no_speech is None:
                no_speech = _probability(scores, self._end)
            token = int(scores.argmax())
            if token == self._end or (cancelled is not None and cancelled()):
                break
            if token in self._pieces:
                pieces.append(self._pieces[token])
            ids = np.array([[token]], dtype=np.int64)
        return _decode(pieces).strip(), no_speech


def _probability(scores, index):
    """Softmax of one entry. Correct for raw scores and for log-probabilities."""
    top = scores.max()
    return float(np.exp(scores[index] - top) / np.exp(scores - top).sum())


def _decode(pieces):
    """Join token bytes; characters can be split across tokens."""
    return codecs.decode(b"".join(pieces), "utf-8", errors="replace")
