import json
from pathlib import Path

import pytest

from rekounts.config import Config, DEFAULTS


def test_defaults_when_file_missing(tmp_path):
    cfg = Config(path=tmp_path / "config.json")
    assert cfg.data == DEFAULTS
    assert cfg.get("model") == DEFAULTS["model"]


def test_save_then_load_roundtrip(tmp_path):
    p = tmp_path / "config.json"
    cfg = Config(path=p)
    cfg.set("model", "medium")
    cfg.save()
    reloaded = Config(path=p)
    assert reloaded.get("model") == "medium"


def test_disk_full_preserves_saved_settings(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    cfg = Config(path)
    cfg.set("history_enabled", False)
    cfg.save()
    previous = path.read_bytes()
    cfg.set("model", "medium")

    real_open = Path.open

    def disk_full(target, *args, **kwargs):
        f = real_open(target, *args, **kwargs)
        if f.writable():
            write = f.write

            def partial(text):
                write(text[:3])
                raise OSError("disk full")

            f.write = partial
        return f

    monkeypatch.setattr(Path, "open", disk_full)
    with pytest.raises(OSError, match="disk full"):
        cfg.save()
    assert path.read_bytes() == previous
    assert list(tmp_path.iterdir()) == [path]


def test_corrupt_file_recovers_to_defaults(tmp_path):
    p = tmp_path / "config.json"
    p.write_text("{not valid json", encoding="utf-8")
    cfg = Config(path=p)
    assert cfg.get("model") == DEFAULTS["model"]
    # corrupt file was rewritten as valid defaults
    assert json.loads(p.read_text(encoding="utf-8"))["model"] == DEFAULTS["model"]


def test_read_only_backfill_still_loads_user_settings(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text('{"history_enabled":false,"model":"medium"}')
    def read_only(self):
        raise PermissionError("read only")
    monkeypatch.setattr(Config, "save", read_only)
    cfg = Config(path)
    assert cfg.get("model") == "medium"
    assert not cfg.get("history_enabled")


def test_unknown_key_backfilled_from_defaults(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"model": "medium"}), encoding="utf-8")
    cfg = Config(path=p)
    assert cfg.get("model") == "medium"      # preserved
    assert cfg.get("ptt_hotkey") == DEFAULTS["ptt_hotkey"]  # backfilled


# --- unified-hotkey migration ---

def test_fresh_config_gets_default_hotkey(tmp_path):
    cfg = Config(path=tmp_path / "config.json")
    assert cfg.get("hotkey") == "ctrl+win"


def test_legacy_default_ptt_upgrades_to_new_default(tmp_path):
    # A config still on the OLD f8 default should adopt the new Ctrl+Win default.
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"ptt_hotkey": "f8"}), encoding="utf-8")
    cfg = Config(path=p)
    assert cfg.get("hotkey") == "ctrl+win"


def test_custom_legacy_ptt_is_preserved(tmp_path):
    # A user who customized their PTT key keeps it as the unified hotkey.
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"ptt_hotkey": "f9"}), encoding="utf-8")
    cfg = Config(path=p)
    assert cfg.get("hotkey") == "f9"


def test_explicit_hotkey_not_overwritten_by_migration(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"hotkey": "ctrl+alt+d", "ptt_hotkey": "f9"}),
                 encoding="utf-8")
    cfg = Config(path=p)
    assert cfg.get("hotkey") == "ctrl+alt+d"


def test_migration_is_persisted(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"ptt_hotkey": "f9"}), encoding="utf-8")
    Config(path=p)  # triggers migration + save
    reloaded = json.loads(p.read_text(encoding="utf-8"))
    assert reloaded["hotkey"] == "f9"


def test_bom_config_loads_without_data_loss(tmp_path):
    # Notepad and PowerShell's Out-File write a UTF-8 BOM; it must not be
    # treated as corruption (which used to silently reset every setting).
    p = tmp_path / "config.json"
    p.write_bytes(b"\xef\xbb\xbf" + json.dumps({"model": "medium"}).encode("utf-8"))
    cfg = Config(path=p)
    assert cfg.get("model") == "medium"
    assert not (tmp_path / "config.json.bak").exists()


def test_corrupt_config_is_backed_up_not_destroyed(tmp_path):
    p = tmp_path / "config.json"
    p.write_text("{not valid json", encoding="utf-8")
    cfg = Config(path=p)
    assert cfg.get("model") == DEFAULTS["model"]   # falls back to defaults
    bak = tmp_path / "config.json.bak"
    assert bak.exists()
    assert "not valid json" in bak.read_text(encoding="utf-8")


def test_truncated_config_does_not_silently_reenable_history(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"history_enabled": false, "model": "sma')
    cfg = Config(path)
    assert not cfg.get("history_enabled")
    assert "History" in cfg.warning
    assert not Config(path).get("history_enabled")


def test_failed_recovery_does_not_make_next_launch_look_like_first_run(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text('{"history_enabled": false,')
    with monkeypatch.context() as mp:
        def full(self):
            raise OSError("disk full")
        mp.setattr(Config, "save", full)
        Config(path)
    assert path.exists()
    assert not Config(path).get("history_enabled")


# --- insertion mode: a hidden knob, not a Settings row ---
# Settings no longer offers "Insert text by" — typing a dictation out as
# synthesized keystrokes destroys it in modern WinUI/XAML apps at any length
# (see tests/test_text_inserter.py). The key stays in the config file for the
# apps that genuinely ignore Ctrl+V, so both halves of that promise are pinned:
# everyone gets paste, and a hand-written "keystroke" is still obeyed.

def test_insertion_mode_defaults_to_paste(tmp_path):
    assert DEFAULTS["insertion_mode"] == "paste"
    cfg = Config(path=tmp_path / "config.json")
    assert cfg.get("insertion_mode") == "paste"


def test_a_hand_written_keystroke_mode_is_still_honoured(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"insertion_mode": "keystroke"}), encoding="utf-8")
    cfg = Config(path=p)
    assert cfg.get("insertion_mode") == "keystroke"
    # and it survives the backfill that adds every other default around it
    assert cfg.get("model") == DEFAULTS["model"]


def test_locked_settings_are_not_replaced_by_defaults(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text('{"history_enabled":false,"model":"medium"}')
    with monkeypatch.context() as mp:
        def locked(*a, **kw):
            raise PermissionError("busy")
        mp.setattr(Path, "read_text", locked)
        cfg = Config(path)
    assert not cfg.get("history_enabled")
    with pytest.raises(OSError):
        cfg.save()
    assert Config(path).get("model") == "medium"
