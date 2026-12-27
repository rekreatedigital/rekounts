"""The maintainer's publishing tool handles every engine's files, not only Whisper's."""
import importlib.util
from pathlib import Path

import pytest

from rekounts import models

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "publish_models", ROOT / "scripts" / "publish_models.py")
publish = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(publish)


@pytest.mark.parametrize("name", list(models.MANIFEST))
def test_it_publishes_exactly_the_files_the_app_will_ask_for(name):
    assert set(publish.model_files(name)) == set(models.model_urls(name))


def test_a_new_model_gets_the_files_of_its_engine():
    assert publish.model_files("brand-new") == models.ENGINE_FILES["whisper"]
    assert publish.model_files("brand-new", "nano") == models.ENGINE_FILES["nano"]


def test_the_printed_manifest_entry_is_ready_to_paste():
    described = {"config.json": {"size": 3, "sha256": "ab"},
                 "encoder-model.int8.onnx": {"size": 5, "sha256": "cd"}}
    entry = publish.manifest_snippet("brand-new", "org/repo", described, "nano")
    assert eval("{" + entry + "}") == {"brand-new": {
        "upstream": "org/repo", "engine": "nano", "files": described}}
    whisper = publish.manifest_snippet("w", "org/w", described)
    assert "engine" not in whisper


def test_uploads_are_named_the_way_the_app_downloads_them(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(publish, "run", lambda cmd, **kw: sent.extend(cmd))
    files = {}
    for filename in publish.model_files("cohere-nano"):
        files[filename] = tmp_path / filename
        files[filename].write_bytes(b"x")
    publish.upload("cohere-nano", files, "tag", dry_run=False)
    uploaded = {Path(a).name for a in sent if a.startswith(str(tmp_path))}
    assert uploaded == {url.rsplit("/", 1)[-1]
                        for url in models.model_urls("cohere-nano").values()}


def test_every_published_model_has_its_license_on_the_notice_page():
    page = (ROOT / "docs" / "model-license.md").read_text(encoding="utf-8")
    for name, spec in models.MANIFEST.items():
        assert f"`{name}`" in page and spec["upstream"] in page
    assert "END OF TERMS AND CONDITIONS" in page        # the whole Apache text
    assert "Copyright (c) 2025 Ilya Stupakov" in page


def test_refreshing_nano_hashes_keeps_the_release_and_language_restriction():
    import ast
    name = "cohere-nano"
    spec = models.MANIFEST[name]
    entry = publish.manifest_snippet(name, spec["upstream"], spec["files"], spec["engine"])
    assert ast.literal_eval("{" + entry + "}")[name] == spec
