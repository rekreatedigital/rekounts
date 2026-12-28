"""Drive the real startup and reload callbacks without running the app."""
from types import CellType, CodeType, FunctionType, SimpleNamespace

import pytest

from rekounts import __main__ as main, models


@pytest.fixture
def switch(monkeypatch):
    cfg = dict(main.DEFAULTS, model="small", device="cpu")
    controller = SimpleNamespace()
    jobs, notices, loads = [], [], []
    installed = {"small"}

    def ensure(name, **kwargs):
        if name not in models.MANIFEST:
            raise models.ModelUnavailable(name)
        if name not in installed:
            raise RuntimeError("offline")
        return name

    class FakeEngine:
        language_provider = None

        def __init__(self, name, *args, **kwargs):
            loads.append(name)
            self.name = name

        def warm_up(self):
            pass

    monkeypatch.setattr(models, "ensure_model", ensure)
    monkeypatch.setattr(models, "is_installed", installed.__contains__)
    monkeypatch.setattr(main, "engine_class", lambda name: FakeEngine)
    pending = main.PendingApplies()
    bridge = SimpleNamespace(notify=SimpleNamespace(emit=notices.append))
    # Bind only the nested callbacks, sharing the same state across saves.
    cells = {key: CellType(value) for key, value in dict(
        cfg=cfg, controller=controller, pending=pending, bridge=bridge,
        current_model_sig=main.wanted_model(cfg), reload_gate=main.ModelReloadGate(),
        run_async=jobs.append, language_provider=lambda: cfg["language"],
        hotwords_provider=None, beam_size_provider=None, clean_provider=None,
        filter_provider=None).items()}

    def callback(name):
        code = next(c for c in main._run.__code__.co_consts
                    if isinstance(c, CodeType) and c.co_name == name)
        return FunctionType(code, vars(main), closure=tuple(cells[k] for k in code.co_freevars))

    build = callback("build_transcriber")
    build.__defaults__ = (None, None)
    cells["build_transcriber"] = CellType(build)
    controller.transcriber = build(*main.wanted_model(cfg), notify=notices.append)
    return SimpleNamespace(cfg=cfg, apply=callback("apply_model"), build=build,
                           jobs=jobs, installed=installed, controller=controller,
                           loads=loads, notices=notices, pending=pending)


def test_unknown_name_offline_can_still_use_an_installed_model(switch):
    switch.installed.clear()
    switch.installed.add("base")
    assert switch.build("retired", "cpu", notify=switch.notices.append).name == "base"


def test_failed_switch_does_not_report_success_or_block_retry(switch):
    switch.cfg["model"] = "cohere-nano"
    assert switch.apply()
    switch.jobs.pop()()
    assert switch.controller.transcriber.name == "small"
    assert "Model ready (cohere-nano)." not in switch.notices
    assert switch.loads == ["small"]
    switch.installed.add("cohere-nano")
    assert switch.apply()
    switch.jobs.pop()()
    assert switch.controller.transcriber.name == "cohere-nano"


def test_fallback_nano_must_yield_when_language_changes(switch):
    switch.installed.clear()
    switch.installed.add("cohere-nano")
    switch.cfg["model"] = "medium"
    switch.apply()
    switch.jobs.pop()()
    assert switch.controller.transcriber.name == "cohere-nano"
    switch.installed.add("medium")
    switch.cfg["language"] = "tl"
    assert switch.apply()
    switch.jobs.pop()()
    assert switch.controller.transcriber.name == "medium"


def test_superseded_reload_cannot_clear_a_new_pending_change(switch, monkeypatch):
    switch.installed.update(["base", "medium"])
    switch.cfg["model"] = "base"
    switch.apply()
    original = main.ModelReloadGate.commit

    def switch_after_swap(gate, generation, install):
        installed = original(gate, generation, install)
        if installed and switch.cfg["model"] == "base":
            switch.cfg["model"] = "medium"
            switch.apply()
        return installed

    monkeypatch.setattr(main.ModelReloadGate, "commit", switch_after_swap)
    switch.jobs.pop(0)()
    assert "medium" in switch.pending.message()
    switch.jobs.pop(0)()
    assert switch.controller.transcriber.name == "medium"


def test_rapid_return_to_running_model_needs_no_load(switch):
    switch.installed.add("cohere-nano")
    switch.cfg["model"] = "cohere-nano"
    switch.apply()
    switch.cfg["model"] = "small"
    switch.apply()
    assert not switch.pending.message()
    for job in reversed(switch.jobs):
        job()
    assert switch.loads == ["small"]


def test_superseded_download_does_not_load_or_retain_the_old_engine(switch, monkeypatch):
    import weakref
    old = weakref.ref(switch.controller.transcriber)
    switch.installed.update(["base", "medium"])
    ensure = models.ensure_model
    retained = []

    def during_download(name, **kwargs):
        if name == "medium":
            switch.cfg["model"] = "base"
            switch.apply()
            switch.jobs.pop()()
            retained.append(old() is not None)
        return ensure(name, **kwargs)

    monkeypatch.setattr(models, "ensure_model", during_download)
    switch.cfg["model"] = "medium"
    switch.apply()
    switch.jobs.pop()()
    assert retained == [False]
    assert switch.loads == ["small", "base"]


@pytest.mark.parametrize("language", ["tl", "auto"])
def test_nano_keeps_english_until_a_compatible_model_is_ready(switch, language):
    switch.installed.add("cohere-nano")
    switch.cfg["model"] = "cohere-nano"
    switch.apply()
    switch.jobs.pop()()
    nano = switch.controller.transcriber
    switch.cfg["language"] = language
    assert switch.apply()
    assert nano.language_provider() == "en"
    switch.installed.remove("small")
    switch.jobs.pop()()
    assert "English" in switch.pending.message()
    assert nano.language_provider() == "en"
    switch.installed.add("small")
    assert switch.apply()
    switch.jobs.pop()()
    assert switch.controller.transcriber.language_provider() == language
    assert not switch.pending.message()


def test_fallback_cannot_install_for_a_language_changed_during_warmup(switch, monkeypatch):
    switch.installed.clear()
    switch.installed.add("cohere-nano")
    switch.cfg["model"] = "medium"

    def change_language(self):
        switch.cfg["language"] = "tl"
        switch.apply()

    monkeypatch.setattr(type(switch.controller.transcriber), "warm_up", change_language)
    switch.apply()
    switch.jobs.pop()()
    assert switch.controller.transcriber.name == "small"
    assert switch.apply()


@pytest.mark.parametrize("stage", ["folder", "load"])
def test_damaged_nano_at_startup_uses_installed_whisper(switch, monkeypatch, stage):
    switch.installed.add("cohere-nano")
    if stage == "folder":
        ensure = models.ensure_model

        def broken(name, **kwargs):
            if name == "cohere-nano":
                raise FileExistsError("a file occupies the model directory")
            return ensure(name, **kwargs)

        monkeypatch.setattr(models, "ensure_model", broken)
    else:
        engine = main.engine_class

        def damaged(*args, **kwargs):
            raise ValueError("invalid model config")

        monkeypatch.setattr(main, "engine_class",
                            lambda n: damaged if n == "cohere-nano" else engine(n))
    assert switch.build("cohere-nano", "cpu").name == "small"
