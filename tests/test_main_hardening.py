"""Startup-hardening regressions for __main__ (wave-1 review findings 1-3).

These cover the pieces that used to live tangled inside _run(): the logging
crash guard, the notification buffer that stops early messages being dropped,
and the generation gate that stops a stale model reload winning a race. Each
helper is deliberately Qt-free so it can be tested without a QApplication.
"""
import faulthandler
import logging
import sys
import threading
import types

import pytest

from rekounts import __main__ as app_main
from rekounts import models
from rekounts.__main__ import (ModelReloadGate, NotificationBuffer,
                                  _apply_preroll, _attach_provider,
                                  _dictionary_providers, _make_sounds,
                                  _NullSounds, setup_logging)
from rekounts.hotkey_manager import HotkeyManager


def test_temporary_history_does_not_count_as_a_durable_recovery_copy(tmp_path, monkeypatch):
    from types import CellType, CodeType, FunctionType
    from unittest.mock import Mock
    from rekounts.history import History

    db = tmp_path / "history.db"
    db.mkdir()                                    # cannot be opened as a file
    monkeypatch.setattr("rekounts.history.default_history_path", lambda: db)
    history = History.for_app(True, Mock())
    try:
        cells = {"bridge": CellType(Mock()), "history": CellType(history)}
        code = next(c for c in app_main._run.__code__.co_consts
                    if isinstance(c, CodeType) and c.co_name == "record_result")
        record = FunctionType(code, vars(app_main), closure=tuple(cells[k] for k in code.co_freevars))
        assert record("word", "Word", 1.0, False) is False
        assert history.page()[0]["cleaned_text"] == "Word"
    finally:
        history.close()


def test_quitting_lets_the_last_dictation_arrive():
    # Quit right after letting go of the key: the text was on its way and gone.
    calls, state = [], types.SimpleNamespace(name="RECORDING")

    def process_events():
        calls.append("events")
        if len(calls) == 3:
            state.name = "IDLE"

    def stop():
        calls.append("stop")
        state.name = "PROCESSING"

    controller = types.SimpleNamespace(
        stop_recording=stop, sm=types.SimpleNamespace(state=state),
        inserter=types.SimpleNamespace(finish=lambda: calls.append("clipboard")))
    app_main._finish_last_dictation(controller, process_events)
    # The final round delivers words that were still queued for the note pad. And
    # what had been copied goes back on the clipboard before the app is gone.
    assert calls == ["stop", "events", "events", "events", "clipboard"]


def test_quitting_does_not_wait_forever():
    controller = types.SimpleNamespace(
        stop_recording=lambda: None,
        sm=types.SimpleNamespace(state=types.SimpleNamespace(name="PROCESSING")),
        inserter=types.SimpleNamespace(finish=lambda: None))
    app_main._finish_last_dictation(controller, lambda: None, limit=0.05)


@pytest.mark.parametrize("platform, at_once", [("darwin", True), ("win32", False)])
def test_a_mac_ends_the_app_without_taking_the_engine_apart(
        monkeypatch, preserve_root_logging, platform, at_once):
    # Quit while the speech engine was still loading: "Rekounts quit unexpectedly".
    left = []
    monkeypatch.setattr(app_main.sys, "platform", platform)
    monkeypatch.setattr(app_main.os, "_exit", lambda code: left.append(code))
    monkeypatch.setattr(app_main.logging, "shutdown", lambda: left.append("log"))
    with pytest.raises(SystemExit) as exc:      # the pretend _exit comes back
        app_main._leave(3)
    assert exc.value.code == 3
    assert left == (["log", 3] if at_once else [])


@pytest.fixture
def preserve_root_logging():
    """setup_logging() calls logging.basicConfig, which mutates global state."""
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


@pytest.fixture(autouse=True)
def preserve_crash_hooks():
    """main() installs process-global crash hooks; put them back.

    Autouse because the hooks go in near the top of main(), so every test in
    this module that reaches it leaves sys.excepthook and threading.excepthook
    pointing at handlers built here — and a later test's unhandled exception
    would then be routed by a handler this one owns.
    """
    hooks = sys.excepthook, threading.excepthook
    enabled = faulthandler.is_enabled()
    yield
    sys.excepthook, threading.excepthook = hooks
    if enabled:
        faulthandler.enable()          # back to pytest's stderr, not a tmp file


# --- finding 1: setup_logging outside the crash guard ---------------------
def test_setup_logging_degrades_instead_of_raising(monkeypatch, preserve_root_logging):
    # A read-only / unavailable %APPDATA% used to raise straight out of main()
    # BEFORE the try/except, so under pythonw (no console) the app just never
    # appeared, with no dialog and no log to explain why.
    def boom():
        raise OSError("APPDATA is read-only")

    monkeypatch.setattr(app_main, "default_config_path", boom)
    assert setup_logging() is False        # degraded, but did not raise


def test_log_level_defaults_to_info(monkeypatch):
    monkeypatch.delenv("REKOUNTS_LOG_LEVEL", raising=False)
    assert app_main._log_level() == logging.INFO


def test_log_level_honours_the_env_var(monkeypatch):
    monkeypatch.setenv("REKOUNTS_LOG_LEVEL", "debug")   # case-insensitive
    assert app_main._log_level() == logging.DEBUG


def test_unknown_log_level_falls_back_to_info(monkeypatch):
    monkeypatch.setenv("REKOUNTS_LOG_LEVEL", "chatty")
    assert app_main._log_level() == logging.INFO


def test_setup_logging_failure_still_reaches_the_fatal_dialog(monkeypatch):
    # Belt and braces: even if setup_logging itself dies, the guard now covers
    # it, so the user gets the dialog rather than a silent non-start.
    shown = []
    ran = []

    def boom():
        raise RuntimeError("logging is broken")

    monkeypatch.setattr(app_main, "setup_logging", boom)
    monkeypatch.setattr(app_main, "_run", lambda: ran.append(True))
    monkeypatch.setattr(app_main, "_show_fatal_dialog", lambda tb: shown.append(tb))

    with pytest.raises(SystemExit) as exc:
        app_main.main()

    assert exc.value.code == 1
    assert ran == [], "_run must not be reached when startup failed"
    assert shown and "logging is broken" in shown[0]


def test_fatal_dialog_still_shown_when_logging_call_also_fails(monkeypatch):
    # log.exception() is itself wrapped: a broken logging subsystem must not
    # swallow the one surface the user can actually see.
    shown = []

    class BrokenLog:
        def exception(self, *a, **k):
            raise RuntimeError("no handlers, no stderr")

    monkeypatch.setattr(app_main, "log", BrokenLog())
    monkeypatch.setattr(app_main, "setup_logging", lambda: True)
    monkeypatch.setattr(app_main, "_run", lambda: (_ for _ in ()).throw(ValueError("nope")))
    monkeypatch.setattr(app_main, "_show_fatal_dialog", lambda tb: shown.append(tb))

    with pytest.raises(SystemExit):
        app_main.main()
    assert shown and "nope" in shown[0]


def test_normal_exit_path_is_not_treated_as_a_crash(monkeypatch):
    # app.exec() ends via sys.exit(code); that must pass straight through.
    shown = []
    monkeypatch.setattr(app_main, "setup_logging", lambda: True)
    monkeypatch.setattr(app_main, "_run", lambda: (_ for _ in ()).throw(SystemExit(0)))
    monkeypatch.setattr(app_main, "_show_fatal_dialog", lambda tb: shown.append(tb))

    with pytest.raises(SystemExit) as exc:
        app_main.main()
    assert exc.value.code == 0
    assert shown == []


# --- finding 2: notifications emitted before the tray exists --------------
def test_notifications_before_a_sink_are_replayed_in_order():
    buf = NotificationBuffer()
    buf.deliver("first")
    buf.deliver("second")
    shown = []
    buf.attach(shown.append)
    assert shown == ["first", "second"]


def test_notifications_after_attach_go_straight_through():
    buf = NotificationBuffer()
    shown = []
    buf.attach(shown.append)
    buf.deliver("live")
    assert shown == ["live"]


def test_buffer_is_bounded_and_keeps_the_newest():
    buf = NotificationBuffer(limit=3)
    for i in range(6):
        buf.deliver(str(i))
    shown = []
    buf.attach(shown.append)
    assert shown == ["3", "4", "5"]
    assert buf.dropped == 3


def test_invalid_startup_hotkey_notice_survives_until_the_tray_exists():
    # The reported bug end to end: HotkeyManager reports the fallback during
    # startup, long before the tray is built. Qt drops a signal emitted with
    # nothing connected, so the user never learned their hotkey had changed.
    notices = NotificationBuffer()
    manager = HotkeyManager("f88", on_start=lambda: None, on_stop=lambda: None,
                            on_config_error=notices.deliver)
    assert manager.hotkey != "f88"          # it did fall back

    shown = []
    notices.attach(shown.append)            # tray comes up later
    assert shown and "f88" in shown[0]


# --- finding 3: model reload race -----------------------------------------
def test_only_the_newest_model_reload_installs():
    # Two quick Saves: #1 selects medium, #2 selects base. #2 loads first, then
    # the slower #1 finishes — and used to overwrite it, leaving the app on
    # medium while the config said base.
    gate = ModelReloadGate()
    installed = []

    first = gate.begin()      # Save #1 (medium)
    second = gate.begin()     # Save #2 (base)

    assert gate.commit(second, lambda: installed.append("base")) is True
    assert gate.commit(first, lambda: installed.append("medium")) is False
    assert installed == ["base"]


def test_reload_gate_reports_staleness_without_installing():
    gate = ModelReloadGate()
    stale = gate.begin()
    current = gate.begin()
    assert gate.is_current(stale) is False
    assert gate.is_current(current) is True


def test_single_reload_installs_normally():
    gate = ModelReloadGate()
    installed = []
    gen = gate.begin()
    assert gate.commit(gen, lambda: installed.append("base")) is True
    assert installed == ["base"]


def test_generations_are_unique_under_concurrent_begins():
    gate = ModelReloadGate()
    seen, lock = [], threading.Lock()

    def worker():
        gen = gate.begin()
        with lock:
            seen.append(gen)

    threads = [threading.Thread(target=worker) for _ in range(50)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(seen) == list(range(1, 51))   # no generation handed out twice


# --- sibling contract A: sounds -------------------------------------------
def test_missing_sounds_module_yields_a_silent_stand_in(monkeypatch):
    # This branch must run standalone, before feat/settings-redesign lands.
    import builtins
    real_import = builtins.__import__

    def no_sounds(name, *args, **kwargs):
        if name == "rekounts.sounds":
            raise ImportError("not merged yet")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_sounds)
    sounds = _make_sounds(lambda: True)
    assert isinstance(sounds, _NullSounds)
    sounds.start_cue()      # all three must be safe no-ops
    sounds.stop_cue()
    sounds.error_cue()


# --- sibling contract B: dictionary providers ------------------------------
class FakeHistory:
    def __init__(self, rows):
        self._rows = rows

    def dictionary_words(self):
        return self._rows


def test_hotwords_provider_reads_words_live():
    history = FakeHistory([{"word": "Kubernetes", "sounds_like": "cuber netties"},
                           {"word": "  ", "sounds_like": "x"},
                           {"word": "pytest", "sounds_like": ""}])
    hotwords, _ = _dictionary_providers(history)
    assert hotwords() == ["Kubernetes", "pytest"]

    # "live": a word added later shows up without rebuilding anything.
    history._rows.append({"word": "PySide", "sounds_like": ""})
    assert "PySide" in hotwords()


def test_replacements_derived_from_the_existing_dictionary_table():
    history = FakeHistory([{"word": "Kubernetes", "sounds_like": "cuber netties"},
                           {"word": "pytest", "sounds_like": ""}])
    _, replacements = _dictionary_providers(history)
    assert replacements() == [("cuber netties", "Kubernetes")]


def test_replacements_prefer_the_history_contract_method_when_present():
    class HistoryWithContract(FakeHistory):
        def dictionary_replacements(self):
            return [("cuber netties", "Kubernetes")]

    history = HistoryWithContract([{"word": "ignored", "sounds_like": "ignored"}])
    _, replacements = _dictionary_providers(history)
    assert replacements() == [("cuber netties", "Kubernetes")]


def test_dictionary_providers_never_raise_into_the_pipeline():
    class BrokenHistory:
        def dictionary_words(self):
            raise RuntimeError("db is locked")

    hotwords, replacements = _dictionary_providers(BrokenHistory())
    assert hotwords() == []
    assert replacements() == []


# --- sibling contract C: pre-roll live-apply ------------------------------
class _PrerollRecorder:
    def __init__(self, preroll_seconds=0.0):
        self.preroll_seconds = preroll_seconds
        self.armed = 0
        self.closed = 0

    def arm(self):
        self.armed += 1

    def close(self):
        self.closed += 1


def test_apply_preroll_arms_when_turned_on():
    rec = _PrerollRecorder(preroll_seconds=0.0)
    assert _apply_preroll(rec, True, 0.5, lambda: False) is True
    assert rec.preroll_seconds == 0.5
    assert rec.armed == 1 and rec.closed == 0


def test_apply_preroll_releases_the_stream_when_turned_off_and_idle():
    rec = _PrerollRecorder(preroll_seconds=0.5)
    assert _apply_preroll(rec, False, 0.5, lambda: False) is True
    assert rec.preroll_seconds == 0.0
    assert rec.closed == 1 and rec.armed == 0


def test_apply_preroll_off_mid_recording_defers_the_release():
    # A recording is in flight: leave the stream open now — that recording's
    # stop() releases the mic on the legacy path (preroll_seconds is now 0).
    rec = _PrerollRecorder(preroll_seconds=0.5)
    assert _apply_preroll(rec, False, 0.5, lambda: True) is True
    assert rec.preroll_seconds == 0.0
    assert rec.closed == 0


def test_apply_preroll_is_a_noop_when_unchanged():
    rec = _PrerollRecorder(preroll_seconds=0.5)
    assert _apply_preroll(rec, True, 0.5, lambda: False) is False
    assert rec.armed == 0 and rec.closed == 0


def test_apply_preroll_arm_failure_is_non_fatal():
    class DeadMic(_PrerollRecorder):
        def arm(self):
            raise OSError("mic busy")

    rec = DeadMic(preroll_seconds=0.0)
    assert _apply_preroll(rec, True, 0.5, lambda: False) is True   # must not raise
    assert rec.preroll_seconds == 0.5                              # value still applied


def test_attach_provider_only_sets_declared_attributes():
    class WithContract:
        def __init__(self):
            self.hotwords_provider = None

    class WithoutContract:
        pass

    target = WithContract()
    assert _attach_provider(target, "hotwords_provider", lambda: ["x"]) is True
    assert target.hotwords_provider() == ["x"]

    other = WithoutContract()
    assert _attach_provider(other, "hotwords_provider", lambda: ["x"]) is False
    assert not hasattr(other, "hotwords_provider")


# --- model download progress reporting ------------------------------------
def _tick(model="base", phase="download", done=0, total=1000):
    return models.Progress(model, phase, "model.bin", done, total)


def test_a_fetch_announces_itself_exactly_once():
    """One notification per fetch, not one per chunk — the sink is a tray
    balloon, so a message per megabyte would be unusable."""
    seen = []
    on_progress, _ = app_main.make_model_progress_reporter(seen.append)
    for done in range(0, 1001, 100):
        on_progress(_tick(done=done))
    assert len(seen) == 1
    assert "Downloading" in seen[0] and "base" in seen[0]


def test_a_cache_copy_is_described_as_copying_not_downloading():
    seen = []
    on_progress, _ = app_main.make_model_progress_reporter(seen.append)
    on_progress(_tick(phase="migrate", done=10))
    assert "Copying cached" in seen[0]


def test_a_startup_that_fetches_nothing_stays_silent():
    """The normal case — model already installed — must not notify at all."""
    seen = []
    _, did_fetch = app_main.make_model_progress_reporter(seen.append)
    assert did_fetch() is False
    assert seen == []


def test_did_fetch_reports_true_once_progress_arrived():
    on_progress, did_fetch = app_main.make_model_progress_reporter(lambda m: None)
    on_progress(_tick(done=1))
    assert did_fetch() is True


def test_switching_phase_announces_the_new_phase():
    """A migration that falls through to a download tells the user both times."""
    seen = []
    on_progress, _ = app_main.make_model_progress_reporter(seen.append)
    on_progress(_tick(phase="migrate", done=5))
    on_progress(_tick(phase="download", done=5))
    assert len(seen) == 2
    assert "Copying cached" in seen[0]
    assert "Downloading" in seen[1]


def test_progress_notifications_survive_having_no_tray_yet():
    """First-run download happens before Qt exists; those notices must be
    buffered and replayed, not dropped."""
    buffer = NotificationBuffer()
    on_progress, _ = app_main.make_model_progress_reporter(buffer.deliver)
    on_progress(_tick(done=1))

    delivered = []
    buffer.attach(delivered.append)
    assert len(delivered) == 1
    assert "Downloading" in delivered[0]


def test_a_failed_download_falls_back_to_an_installed_model():
    from rekounts.__main__ import pick_installed_fallback

    picked = pick_installed_fallback(
        "small", "base",
        is_installed=lambda n: n == "base", known=["base", "small", "medium"])
    assert picked == "base"


def test_no_installed_model_means_no_fallback():
    from rekounts.__main__ import pick_installed_fallback

    assert pick_installed_fallback(
        "small", "base",
        is_installed=lambda n: False, known=["base", "small"]) is None


def test_fallback_never_retries_the_model_that_just_failed():
    from rekounts.__main__ import pick_installed_fallback

    picked = pick_installed_fallback(
        "base", "base",
        is_installed=lambda n: True, known=["base", "medium"])
    assert picked == "medium"


def test_fallback_skips_a_model_that_does_not_know_the_language():
    # Tagalog needs Whisper. With only the English model on disk, running it
    # anyway would paste nonsense; the honest outcome is "nothing installed".
    from rekounts.__main__ import pick_installed_fallback

    def pick(language):
        return pick_installed_fallback("small", "small", language=language,
                                       is_installed=lambda n: n == "cohere-nano")

    assert pick("en") == "cohere-nano"
    assert pick("tl") is None
    assert pick("auto") is None


# --------------------------------------------------------------------------
# Two speech engines
# --------------------------------------------------------------------------
def test_the_model_to_load_depends_on_the_language_too():
    cfg = {"model": "cohere-nano", "language": "en", "device": "cpu"}
    assert app_main.wanted_model(cfg) == ("cohere-nano", "cpu")
    # Changing the language alone has to bring Whisper in...
    cfg["language"] = "tl"
    assert app_main.wanted_model(cfg) == (models.ANY_LANGUAGE_MODEL, "cpu")
    # ...but between two languages Whisper knows, nothing needs reloading.
    cfg["language"] = "auto"
    assert app_main.wanted_model(cfg) == (models.ANY_LANGUAGE_MODEL, "cpu")


def test_each_model_is_run_by_its_own_engine():
    from rekounts.nano_transcriber import NanoTranscriber
    from rekounts.transcriber import Transcriber, engine_class

    assert engine_class("cohere-nano") is NanoTranscriber
    assert engine_class("small") is Transcriber
    assert engine_class("D:/my/own/model") is Transcriber


def test_both_engines_can_load_after_qt():
    """Picking the other engine in Settings loads it while Qt is running. On
    Windows onnxruntime cannot load any more once Qt's runtime is in, so both
    engines' libraries go first."""
    import importlib.util
    import inspect
    import subprocess

    startup = inspect.getsource(app_main._run)
    assert startup.index("load_native_libraries()") < startup.index("PySide6")
    if importlib.util.find_spec("faster_whisper") is None:
        pytest.skip("requirements-test.txt omits the native speech stack")

    done = subprocess.run(
        [sys.executable, "-c",
         "from rekounts.__main__ import load_native_libraries\n"
         "load_native_libraries()\n"
         "from PySide6 import QtWidgets\n"
         "import ctranslate2, onnxruntime, faster_whisper.vad\n"],
        capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]

# --------------------------------------------------------------------------
# Inserter construction reads the documented config keys
# --------------------------------------------------------------------------
def test_inserter_honours_the_long_text_via_paste_config_key():
    from rekounts.config import DEFAULTS

    assert DEFAULTS["long_text_via_paste"] is True
    built = app_main._build_inserter({"insertion_mode": "keystroke",
                                      "long_text_via_paste": False})
    assert built.long_text_via_paste is False
    assert built.mode == "keystroke"


def test_inserter_honours_the_configured_insertion_mode():
    built = app_main._build_inserter({"insertion_mode": "paste",
                                      "long_text_via_paste": True})
    assert built.mode == "paste"
    assert built.long_text_via_paste is True


# --------------------------------------------------------------------------
# The diagnostics sentence must match what the app really does
#
# A feedback report now says "pastes anyway" or "types literally" instead of
# quoting a raw config value. That is only worth anything if it is TRUE. This
# builds the real inserter from each config, runs a real insert() against a
# fake backend, and checks the sentence against the observed outcome — so the
# description cannot drift away from the policy the way this codebase's
# undelivered-dictation wording once did.
# --------------------------------------------------------------------------
def test_the_diagnostics_sentence_matches_the_real_delivery():
    from rekounts.text_inserter import InsertResult, describe_delivery
    from tests.test_text_inserter import FakeBackend

    cases = [
        ({"insertion_mode": "paste", "long_text_via_paste": True},
         InsertResult.PASTED),
        ({"insertion_mode": "paste", "long_text_via_paste": False},
         InsertResult.PASTED),
        ({"insertion_mode": "keystroke", "long_text_via_paste": True},
         InsertResult.PASTED),
        ({"insertion_mode": "keystroke", "long_text_via_paste": False},
         InsertResult.TYPED),
    ]
    for cfg, expected in cases:
        built = app_main._build_inserter(cfg)
        built.backend = FakeBackend()
        built.restore_delay = 0
        built.modifier_timeout = 0.05
        outcome = built.insert("a short sentence, the length that broke")
        assert outcome == expected, cfg

        sentence = describe_delivery(cfg["insertion_mode"],
                                     cfg["long_text_via_paste"])
        says_typed = "types literally" in sentence
        assert says_typed is (outcome == InsertResult.TYPED), (cfg, sentence)


def test_the_speech_runtime_may_not_report_how_it_is_used(monkeypatch):
    # Microsoft's official Windows builds have usage events switched ON: five
    # short dictations handed 1,863 of them to Windows' own diagnostics.
    # Rekounts promises no telemetry.
    calls = []
    runtime = types.ModuleType("onnxruntime")
    runtime.disable_telemetry_events = lambda: calls.append("off")
    whisper = types.ModuleType("faster_whisper")
    whisper.vad = object()
    monkeypatch.setitem(sys.modules, "onnxruntime", runtime)
    monkeypatch.setitem(sys.modules, "faster_whisper", whisper)
    app_main.load_native_libraries()
    assert calls == ["off"]


def test_a_speech_library_that_does_not_load_is_not_a_dead_app(monkeypatch, caplog):
    # Before there is a window nobody would see why. The model load that follows
    # reports the same problem in the startup error dialog, or falls back.
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    app_main.load_native_libraries()
    assert "does not load" in caplog.text
